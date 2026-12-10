import logging
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Avg, F, Max, Min, OuterRef, QuerySet, Subquery, Sum

from crypto.client import get_json
from crypto.models import (
    Balance,
    CoinPrice,
    Portfolio,
    Snapshot,
    WatchlistItem,
    normalize_symbol,
)
from crypto.serializers import CoinPriceSerializer, MarketStatsSerializer
from crypto.sources import ProviderError, get_provider

logger = logging.getLogger(__name__)

# Сколько живёт кеш аналитики. Beat собирает снимок раз в час, кеш живёт
# чуть дольше — 70 минут, чтобы не протухнуть до следующего прогрева.
ANALYTICS_CACHE_TTL = 70 * 60


class WatchlistError(Exception):
    """Базовая ошибка watchlist."""


class SymbolNotFound(WatchlistError):
    """Биржа ответила, что такого символа нет."""


class AlreadyInWatchlist(WatchlistError):
    """Монета уже есть в списке пользователя."""


class ExchangeUnavailable(WatchlistError):
    """Биржа не ответила — существование символа неизвестно."""


class WatchlistItemNotFound(WatchlistError):
    """Элемента нет или он принадлежит другому пользователю."""


class PortfolioError(ValueError):
    """Базовая ошибка портфеля."""


class InsufficientFunds(PortfolioError):
    """Не хватает денег."""


class InsufficientCoins(PortfolioError):
    """Недостаточно монет"""


def list_watchlist(user: User) -> QuerySet[WatchlistItem]:
    return WatchlistItem.objects.filter(user=user)


def add_to_watchlist(user: User, symbol: str) -> WatchlistItem:
    symbol = normalize_symbol(symbol)

    if WatchlistItem.objects.filter(user=user, symbol=symbol).exists():
        raise AlreadyInWatchlist(symbol)

    try:
        exists = get_provider().symbol_exists(symbol)
    except ProviderError as error:
        logger.warning("Биржа не ответила при проверке символа %s: %s", symbol, error)
        raise ExchangeUnavailable(symbol) from error

    if not exists:
        raise SymbolNotFound(symbol)

    try:
        with transaction.atomic():
            return WatchlistItem.objects.create(user=user, symbol=symbol)
    except IntegrityError:
        raise AlreadyInWatchlist(symbol)


def remove_from_watchlist(user: User, item_id: int | str) -> None:
    deleted, _ = WatchlistItem.objects.filter(user=user, pk=item_id).delete()
    if not deleted:
        raise WatchlistItemNotFound(item_id)


def _latest_snapshot() -> QuerySet[Snapshot, Any]:
    """Последний снимок как подзапрос — отдельным обращением к базе не выполняется."""
    return Snapshot.objects.order_by("-created_at", "-id").values("pk")[:1]


def market_stats() -> dict[str, Decimal | None]:
    """Мин/макс/средняя цена и суммарная капитализация по последнему снимку."""
    return CoinPrice.objects.filter(snapshot__in=_latest_snapshot()).aggregate(
        min_price=Min("price"),
        max_price=Max("price"),
        avg_price=Avg("price"),
        total_market_cap=Sum("market_cap"),
    )


def top_movers(limit: int = 10) -> QuerySet[CoinPrice]:
    """Топ по росту цены за 24 часа; монеты без данных об изменении не участвуют."""
    return CoinPrice.objects.filter(
        snapshot__in=_latest_snapshot(), price_change_24h__isnull=False
    ).order_by("-price_change_24h")[:limit]


def volume_leaders(limit: int = 10) -> QuerySet[CoinPrice]:
    """Топ по объёму торгов за сутки в последнем снимке."""
    return CoinPrice.objects.filter(snapshot__in=_latest_snapshot()).order_by(
        "-total_volume"
    )[:limit]


def collect_snapshot(source_name: str | None = None) -> dict[str, int | str]:
    """Запрашивает цены у биржи и сохраняет снимок одной транзакцией.

    Специально НЕ содержит своей логики повторных попыток — вызывающий код
    (Celery-задача crypto.tasks.fetch_snapshot_task) сам решает, какие ошибки
    ретраить и с какой задержкой. Так бизнес-логика (что делать) остаётся
    отделена от политики обработки сбоев (что делать, если не получилось).
    """
    name = source_name or settings.EXCHANGE_PROVIDER
    source = get_provider(name)

    data = get_json(
        source.URL,
        params=source.params(),
        headers=source.headers(),
        timeout=30,
    )
    rows = source.normalize(data)

    with transaction.atomic():
        snapshot = Snapshot.objects.create(source=name)
        CoinPrice.objects.bulk_create(
            [CoinPrice(snapshot=snapshot, **row) for row in rows]
        )

    logger.info(
        "Снимок #%s сохранён: %s монет (источник=%s)", snapshot.pk, len(rows), name
    )

    return {"snapshot_id": snapshot.pk, "coins_count": len(rows), "source": name}


def build_analytics() -> dict[str, Any]:
    """Считает всю аналитику из БД в готовом для ответа API виде."""
    return {
        "market_stats": MarketStatsSerializer(market_stats()).data,
        "top_movers": CoinPriceSerializer(top_movers(), many=True).data,
        "volume_leaders": CoinPriceSerializer(volume_leaders(), many=True).data,
    }


def warm_analytics_cache() -> None:
    """Пересчитывает аналитику и кладёт её в кеш (прогрев после нового снимка)."""
    cache.set_many(build_analytics(), timeout=ANALYTICS_CACHE_TTL)


def get_analytics(key: str) -> Any:
    """Достаёт аналитику из кеша; при промахе считает из БД и заполняет все ключи."""
    data = cache.get(key)
    if data is None:
        analytics = build_analytics()
        cache.set_many(analytics, timeout=ANALYTICS_CACHE_TTL)
        data = analytics[key]
    return data


class PortfolioService:
    @staticmethod
    def positions(user: User) -> QuerySet[Portfolio]:
        latest_price = CoinPrice.objects.filter(
            snapshot__in=_latest_snapshot(), symbol__iexact=OuterRef("symbol")
        ).values("price")[:1]
        return (
            Portfolio.objects.filter(user=user)
            .annotate(current_price=Subquery(latest_price))
            .annotate(current_value=F("amount") * F("current_price"))
        )

    @staticmethod
    def summary(user: User) -> dict[str, Decimal]:
        totals = PortfolioService.positions(user).aggregate(
            total_value=Sum("current_value"),
            total_cost=Sum(F("amount") * F("buy_price")),
        )
        value = totals["total_value"] or Decimal("0")
        cost = totals["total_cost"] or Decimal("0")
        return {"total_value": value, "total_cost": cost, "profit": value - cost}

    @staticmethod
    def buy(user: User, symbol: str, amount: Decimal) -> Portfolio:
        symbol = normalize_symbol(symbol)
        coin = CoinPrice.objects.filter(
            snapshot__in=_latest_snapshot(), symbol__iexact=symbol
        ).first()
        if coin is None:
            raise PortfolioError(f"{symbol} монеты нет в последнем снимке.")
        total = (coin.price * amount).quantize(Decimal("0.01"))

        with transaction.atomic():
            try:
                balance = Balance.objects.select_for_update().get(user=user)
            except Balance.DoesNotExist:
                raise InsufficientFunds(f"{user} у пользователя нет баланса.")
            if balance.amount < total:
                raise InsufficientFunds(f"Нужно {total}, на счету {balance.amount}")
            balance.amount -= total
            balance.save(update_fields=["amount"])
            position, created = Portfolio.objects.get_or_create(
                user=user,
                symbol=symbol,
                defaults={"amount": amount, "buy_price": coin.price},
            )
            if not created:
                position.buy_price = (
                    position.amount * position.buy_price + amount * coin.price
                ) / (position.amount + amount)
                position.amount += amount
                position.save(update_fields=["amount", "buy_price"])
        return position

    @staticmethod
    def sell(user: User, symbol: str, amount: Decimal) -> Decimal:
        symbol = normalize_symbol(symbol)
        coin = CoinPrice.objects.filter(
            snapshot__in=_latest_snapshot(), symbol__iexact=symbol
        ).first()
        if coin is None:
            raise PortfolioError(f"{symbol} монеты нет в последнем снимке.")
        total = (coin.price * amount).quantize(Decimal("0.01"))
        with transaction.atomic():
            try:
                balance = Balance.objects.select_for_update().get(user=user)
            except Balance.DoesNotExist:
                raise InsufficientFunds(f"{user} у пользователя нет баланса.")
            position = Portfolio.objects.filter(user=user, symbol=symbol).first()
            if position is None:
                raise InsufficientCoins("Монеты нет в портфеле.")
            if position.amount < amount:
                raise InsufficientCoins(f"Есть - {position.amount}, продаём - {amount}")
            position.amount -= amount
            if position.amount == 0:
                position.delete()
            else:
                position.save(update_fields=["amount"])
            balance.amount += total
            balance.save(update_fields=["amount"])
        return total

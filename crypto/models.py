from django.conf import settings
from django.db import models
from django.db.models.functions import Upper

from crypto.sources import SOURCES


class Snapshot(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    source = models.CharField(max_length=30, choices=[(k, k) for k in SOURCES])

    class Meta:
        # Вторичный ключ по id: created_at может совпасть у снимков, созданных
        # в одну миллисекунду, а при равных ключах порядок строк не определён.
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(fields=["-created_at", "-id"], name="snapshot_created_id_idx"),
        ]

    def __str__(self):
        return f"Снимок #{self.pk} от {self.created_at:%d.%m.%Y %H:%M}"


class CoinPrice(models.Model):
    snapshot = models.ForeignKey(
        Snapshot, on_delete=models.CASCADE, related_name="prices"
    )
    name = models.CharField(max_length=100)
    symbol = models.CharField(max_length=20)
    price = models.DecimalField(decimal_places=12, max_digits=24)
    price_change_24h = models.FloatField(null=True, blank=True)
    market_cap = models.DecimalField(max_digits=20, decimal_places=2)
    total_volume = models.DecimalField(max_digits=20, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["snapshot", "symbol"], name="unique_symbol_snapshot"
            )
        ]

        indexes = [
            models.Index(
                Upper("symbol"),
                models.F("id").desc(),
                name="coinprice_upper_symbol_id_idx",
            )
        ]

    def __str__(self):
        return f"{self.symbol.upper()} — {self.price}"


def normalize_symbol(symbol):
    return symbol.strip().upper()


class WatchlistItem(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="watchlist",
    )
    symbol = models.CharField(max_length=20)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["user", "symbol"],
                name="unique_user_symbol",
            ),
        ]

    def __str__(self):
        return f"{self.user} — {self.symbol}"

    def save(self, *args, **kwargs):
        self.symbol = normalize_symbol(self.symbol)
        return super().save(*args, **kwargs)


class Balance(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        related_name="balance",
        on_delete=models.CASCADE,
    )
    amount = models.DecimalField(decimal_places=2, max_digits=20, default=0)

    def __str__(self):
        return f"{self.user} — {self.amount}"


class Portfolio(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="portfolio",
        on_delete=models.CASCADE,
    )
    symbol = models.CharField(max_length=20)
    amount = models.DecimalField(decimal_places=12, max_digits=24)
    buy_price = models.DecimalField(decimal_places=12, max_digits=24)
    bought_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-bought_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["user", "symbol"],
                name="unique_symbol_user",
            ),
        ]

    def __str__(self):
        return f"{self.user} — {self.symbol}"

    def save(self, *args, **kwargs):
        self.symbol = normalize_symbol(self.symbol)
        return super().save(*args, **kwargs)

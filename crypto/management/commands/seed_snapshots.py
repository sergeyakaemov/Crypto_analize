import random
from datetime import timedelta

from django.core.management import BaseCommand
from django.db import transaction
from django.utils import timezone

from crypto.models import CoinPrice, Snapshot


class Command(BaseCommand):
    help = "Наполнить БД снимками с произвольной датой."

    def handle(self, *args, **options):
        with transaction.atomic():
            for hour in range(1, 501):
                past = timezone.now() - timedelta(hours=hour)
                snapshot = Snapshot.objects.create(source="coingecko")
                Snapshot.objects.filter(pk=snapshot.pk).update(created_at=past)

                prices = []
                for number in range(1, 101):
                    prices.append(
                        CoinPrice(
                            snapshot=snapshot,
                            name=f"Coin {number}",
                            symbol=f"coin{number}",
                            price=number * 10,
                            price_change_24h=random.uniform(-10, 10),
                            market_cap=number * 1000000,
                            total_volume=random.randint(1000, 1000000),
                        )
                    )
                CoinPrice.objects.bulk_create(prices)
        self.stdout.write(f"Всего снимков: {Snapshot.objects.count()}")
        self.stdout.write(f"Всего цен: {CoinPrice.objects.count()}")

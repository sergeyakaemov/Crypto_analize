from decimal import Decimal

from rest_framework import serializers

from .models import CoinPrice, Portfolio, Snapshot, WatchlistItem
from .sources import SOURCES


class CoinPriceSerializer(serializers.ModelSerializer):
    class Meta:
        model = CoinPrice
        fields = [
            "name",
            "symbol",
            "price",
            "price_change_24h",
            "market_cap",
            "total_volume",
        ]


class SnapshotSerializer(serializers.ModelSerializer):
    prices_count = serializers.IntegerField(read_only=True)
    total_market_cap = serializers.DecimalField(
        max_digits=30, decimal_places=2, read_only=True
    )

    class Meta:
        model = Snapshot
        fields = ["id", "created_at", "source", "prices_count", "total_market_cap"]


class SnapshotDetailSerializer(SnapshotSerializer):
    prices = CoinPriceSerializer(many=True, read_only=True)

    class Meta(SnapshotSerializer.Meta):
        fields = SnapshotSerializer.Meta.fields + ["prices"]


class CoinHistorySerializer(CoinPriceSerializer):
    snapshot_source = serializers.CharField(source="snapshot.source", read_only=True)
    snapshot_created_at = serializers.DateTimeField(
        source="snapshot.created_at", read_only=True
    )

    class Meta(CoinPriceSerializer.Meta):
        fields = CoinPriceSerializer.Meta.fields + [
            "snapshot_source",
            "snapshot_created_at",
        ]


class WatchlistItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = WatchlistItem
        fields = ["id", "symbol", "created_at"]
        read_only_fields = ["id", "created_at"]


class PortfolioSerializer(serializers.ModelSerializer):
    class Meta:
        model = Portfolio
        fields = ["id", "symbol", "amount", "buy_price", "bought_at"]


class PortfolioPositionSerializer(serializers.ModelSerializer):
    current_price = serializers.DecimalField(
        max_digits=24, decimal_places=12, read_only=True
    )
    current_value = serializers.DecimalField(
        max_digits=30, decimal_places=2, read_only=True
    )

    class Meta:
        model = Portfolio
        fields = [
            "id",
            "symbol",
            "amount",
            "buy_price",
            "bought_at",
            "current_price",
            "current_value",
        ]


class PortfolioSummarySerializer(serializers.Serializer):
    total_value = serializers.DecimalField(
        max_digits=30, decimal_places=2, read_only=True
    )
    total_cost = serializers.DecimalField(
        max_digits=30, decimal_places=2, read_only=True
    )
    profit = serializers.DecimalField(max_digits=30, decimal_places=2, read_only=True)


class TradeSerializer(serializers.Serializer):
    symbol = serializers.CharField(max_length=20)
    amount = serializers.DecimalField(max_digits=24, decimal_places=12)

    def validate_amount(self, value: Decimal) -> Decimal:
        if value <= 0:
            raise serializers.ValidationError("Количество монет должно быть больше 0")
        return value


class SnapshotCollectSerializer(serializers.Serializer):
    source = serializers.ChoiceField(choices=list(SOURCES), required=False)  # type: ignore[assignment]


class MarketStatsSerializer(serializers.Serializer):
    min_price = serializers.DecimalField(
        max_digits=24, decimal_places=12, read_only=True
    )
    max_price = serializers.DecimalField(
        max_digits=24, decimal_places=12, read_only=True
    )
    avg_price = serializers.DecimalField(
        max_digits=24, decimal_places=12, read_only=True
    )
    total_market_cap = serializers.DecimalField(
        max_digits=30, decimal_places=2, read_only=True
    )

import threading
from decimal import Decimal

import pytest
from django.db import connection

from crypto.models import Balance, Portfolio
from crypto.services import InsufficientFunds, PortfolioService

pytestmark = pytest.mark.django_db


def test_buy_without_enough_money_changes_nothing(user, make_snapshot):
    balance = Balance.objects.create(user=user, amount=Decimal(50))
    make_snapshot(price=[100], symbol=["btc"])

    with pytest.raises(InsufficientFunds):
        PortfolioService.buy(user=user, symbol="btc", amount=Decimal(1))

    balance.refresh_from_db()
    assert balance.amount == Decimal(50)
    assert not Portfolio.objects.exists()


def test_buy_success(user, make_snapshot):
    balance = Balance.objects.create(user=user, amount=Decimal(1000))
    make_snapshot(price=[100], symbol=["btc"])

    position = PortfolioService.buy(user=user, symbol="btc", amount=Decimal(2))

    balance.refresh_from_db()
    assert balance.amount == Decimal(800)
    assert position.amount == 2
    assert position.buy_price == Decimal(100)


def test_sell_success(user, make_snapshot):
    balance = Balance.objects.create(user=user, amount=Decimal(0))
    make_snapshot(price=[100], symbol=["btc"])
    position = Portfolio.objects.create(
        user=user, symbol="btc", amount=Decimal("3"), buy_price=Decimal(50)
    )

    total = PortfolioService.sell(user=user, symbol="btc", amount=Decimal(1))

    balance.refresh_from_db()
    position.refresh_from_db()

    assert total == Decimal("100")
    assert balance.amount == Decimal(100)
    assert position.amount == Decimal(2)


@pytest.mark.django_db(transaction=True)
def test_concurrent_buy_does_not_spend_twice(user, make_snapshot):
    Balance.objects.create(user=user, amount=Decimal(100))
    make_snapshot(price=[100], symbol=["btc"])
    errors = []
    barrier = threading.Barrier(2)

    def buy():
        barrier.wait()
        try:
            PortfolioService.buy(user=user, symbol="btc", amount=Decimal(1))
        except InsufficientFunds as error:
            errors.append(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=buy), threading.Thread(target=buy)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(errors) == 1
    assert Balance.objects.get(user=user).amount == Decimal(0)
    assert Portfolio.objects.get(user=user).amount == Decimal(1)

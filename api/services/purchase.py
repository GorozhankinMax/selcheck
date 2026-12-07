"""Purchase quote. Foreign fees round to fen, ruble amounts to kopecks."""
from decimal import Decimal
from .common import fail, integer, money, rounded, split


def quote(p):
    if not p.get("items"):
        fail("Добавьте позиции")
    rate = Decimal(str(p["cny_rate"]))
    if not rate.is_finite() or not 0 < rate <= 1000000 or rate.as_tuple().exponent < -6:
        fail("Курс должен быть положительным, до 6 знаков после запятой")
    cargo = money(p["cargo_percent"])
    transfer = money(p["transfer_percent"])
    if max(cargo, transfer) > 10000:
        fail("Комиссия должна быть от 0 до 100%")
    weights = [money(i["unit_cost"]) * integer(i["quantity"], 1) for i in p["items"]]
    total = sum(weights)
    if not 0 < total <= 100000000000:
        fail("Укажите положительную стоимость товаров, не более 1 млрд юаней")
    fee = rounded(Decimal(total) * cargo / 10000)
    converted = rounded(Decimal(total + fee) * rate)
    transfer_fee = rounded(Decimal(converted) * transfer / 10000)
    expected = converted + transfer_fee
    actual_currency = p.get("actual_payment_currency", "RUB")
    if actual_currency not in ("RUB", "CNY"):
        fail("Выберите валюту фактической оплаты")
    actual_cny = money(p["actual_paid_cny"]) if actual_currency == "CNY" and p.get("actual_paid_cny") not in (None, "") else None
    actual = (rounded(Decimal(actual_cny) * rate) if actual_cny is not None else None) if actual_currency == "CNY" else (
        money(p["actual_paid"]) if p.get("actual_paid") not in (None, "") else None)
    if actual == 0:
        fail("Фактическая оплата должна быть больше нуля")
    return dict(currency="CNY", cny_rate=str(rate), cargo_percent=str(Decimal(cargo) / 100),
                transfer_percent=str(Decimal(transfer) / 100), goods_cny_minor=total,
                cargo_cny_minor=fee, converted_minor=converted, transfer_minor=transfer_fee,
                expected_minor=expected, actual_minor=actual, actual_currency=actual_currency, actual_cny_minor=actual_cny,
                difference_minor=None if actual is None else actual - expected,
                allocations=None if actual is None else split(actual, weights))


def payment(p):
    result = quote(p)
    if result["actual_minor"] is None:
        fail("Укажите фактически оплаченную сумму")
    return result

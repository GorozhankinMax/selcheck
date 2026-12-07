from api.services.economics import cash_view


def test_purchase_correction_is_one_expense_not_income_and_two_expenses():
    rows=[dict(id=1,shipment_id=3,date="2026-12-06T09:38:00Z",label="Закупка 3",amount_minor=-10731600),
          dict(id=2,shipment_id=3,date="2026-12-06T09:38:00Z",label="Сторно закупки при исправлении 3",amount_minor=10731600),
          dict(id=3,shipment_id=3,date="2026-12-06T09:38:00Z",label="Исправленная закупка 3",amount_minor=-10475300),
          dict(id=4,shipment_id=3,date="2026-12-06T09:38:00Z",label="Доставка 3",amount_minor=-10000)]
    view=cash_view(rows)
    assert len(view)==2
    assert sum(x["amount_minor"] for x in view)==sum(x["amount_minor"] for x in rows)
    assert not any(x["amount_minor"]>0 for x in view)
    assert next(x for x in view if x["id"]==3)["amount_minor"]==-10475300
    assert rows[0]["amount_minor"]==-10731600


def test_purchase_date_correction_moves_expense_without_stale_old_payment():
    rows=[dict(id=1,shipment_id=3,date="2026-11-30T21:00:00Z",label="Закупка 3",amount_minor=-10000),
          dict(id=2,shipment_id=3,date="2026-12-01T00:00:00+03:00",label="Сторно закупки при исправлении 3",amount_minor=10000),
          dict(id=3,shipment_id=3,date="2026-12-02T09:00:00Z",label="Исправленная закупка 3",amount_minor=-9000)]
    assert cash_view(rows[:2])==[]
    assert len(cash_view(rows))==1 and cash_view(rows)[0]["amount_minor"]==-9000

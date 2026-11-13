from api.adapters import yandex_reports as reports


def row(**changes):
    return {"transactionId":None,"transactionDate":"09.11.2026 14:02",
            "partnerId":10,"orderId":123,"shopSku":"bag","transactionSum":"-14.66",
            "transactionType":"Удержание","transactionSource":"Оплата услуг Маркета",
            **changes}


def test_missing_ids_preserve_multiplicity_and_ignore_payout_metadata():
    original = reports.identify([row(),row()])
    assert len({r['transactionId'] for r in original}) == 2
    updated = reports.identify([row(paymentStatus="Выплачен",bankOrderId=99)]*2)
    assert [r['transactionId'] for r in original] == [r['transactionId'] for r in updated]
    assert sum(reports.charge(r)['minor'] for r in original) == -2932


def test_snapshot_correction_changes_identity_and_date_is_normalized():
    assert reports.identify([row()])[0]['transactionId'] != reports.identify([row(transactionSum='-15')])[0]['transactionId']
    assert reports.transaction_day(row()) == '2026-11-09'


def test_signed_points_and_service_breakdown():
    raw = [row(transactionSum='1425',transactionType='Начисление',transactionSource='Платёж покупателя'),
           row(transactionSum='1565',transactionType='Начисление',transactionSource='Баллы за скидку Маркета'),
           row(transactionSum='-1450.44',transactionType='Списание',transactionSource='Скидка за участие в совместных акциях'),row()]
    result = reports.summary([reports.charge(r) for r in reports.identify(raw)])
    assert result == {'money':142500,'points':11456,'services':-1466,'net':152490,
                      'points_accrued':156500,'points_spent':-145044}


def test_payment_order_is_not_multiplied_or_added_to_sales():
    rows=[row(bankOrderId=12,bankOrderDate='06.11.2026',bankSum='10435.67',paymentStatus='Переведён по графику выплат'),
          row(orderId=456,bankOrderId=12,bankOrderDate='06.11.2026',bankSum='10435.67',paymentStatus='Удержан из платежей покупателей')]
    payments=reports.settlements(rows*3)
    assert len(payments)==1 and payments[0]['minor']==1043567
    assert payments[0]['orders']==['123','456']
    assert not payments[0]['conflict']
    rows.append({**rows[0],'bankSum':'100'})
    assert reports.settlements(rows)[0]['conflict']


def test_monthly_points_general_expenses_are_separate_from_order_rows():
    rows=[row(transactionSum='1322',transactionType='Начисление',transactionSource='Баллы за скидку Маркета'),
          row(orderId=None,transactionSum='-792',transactionType='Списание',
              transactionSource='Скидка за участие в совместных акциях',offerOrServiceName='Буст продаж, оплата за показы')]
    result=reports.points_summary(rows)
    assert result['general_minor']==-79200
    assert len(result['general'])==1
    assert result['summary']['net']==53000

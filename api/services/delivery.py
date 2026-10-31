from decimal import Decimal
from .common import money, split, fail


def weight(i):
    volume = Decimal(i.length_mm * i.width_mm * i.height_mm) / 1000000000
    kg = Decimal(i.weight_g) / 1000
    if volume <= 0 or kg <= 0:
        fail("Р”Р»СЏ СЂР°СЃРїСЂРµРґРµР»РµРЅРёСЏ РґРѕСЃС‚Р°РІРєРё Р·Р°РїРѕР»РЅРёС‚Рµ РІРµСЃ Рё РІСЃРµ СЂР°Р·РјРµСЂС‹ С‚РѕРІР°СЂРѕРІ РІ РїРѕСЃС‚Р°РІРєРµ")
    density = kg / volume
    if density < 100:
        return volume * 320 * i.quantity
    bands = [(400,"1.8"),(350,"1.9"),(300,"2"),(250,"2.1"),(200,"2.2"),(190,"2.3"),(180,"2.4"),(170,"2.5"),(160,"2.6"),(150,"2.7"),(140,"2.8"),(130,"2.9"),(120,"3"),(110,"3.1"),(100,"3.2")]
    rate = next(Decimal(rate) for lower, rate in bands if density >= lower)
    return kg * rate * i.quantity


def calculate(items, p):
    total = money(p["total_usd"])
    insurance = money(p["insurance_usd"])
    packaging = money(p["packaging_usd"])
    paid = money(p["delivery"])
    if total <= 0 or insurance + packaging > total:
        fail("РћР±С‰РёР№ СЃС‡РµС‚ РґРѕР»Р¶РµРЅ Р±С‹С‚СЊ Р±РѕР»СЊС€Рµ РЅСѓР»СЏ Рё РЅРµ РјРµРЅСЊС€Рµ СЃС‚СЂР°С…РѕРІРєРё СЃ СѓРїР°РєРѕРІРєРѕР№")
    parts = split(paid, [total - insurance - packaging, insurance, packaging])
    freight = split(parts[0], [weight(i) for i in items]) if parts[0] else [0]*len(items)
    if insurance and any(i.unit_cny_minor is None for i in items):
        fail("Р”Р»СЏ СЃС‚СЂР°С…РѕРІРєРё СЃРЅР°С‡Р°Р»Р° РІРЅРµСЃРёС‚Рµ Р·Р°РєСѓРїРѕС‡РЅС‹Рµ С†РµРЅС‹ РІ СЋР°РЅСЏС…")
    insured = split(parts[1], [(i.unit_cny_minor or 0)*i.quantity for i in items]) if parts[1] else [0]*len(items)
    packed = split(parts[2], [i.quantity for i in items]) if parts[2] else [0]*len(items)
    return {"total_usd": str(Decimal(total)/100), "insurance_usd": str(Decimal(insurance)/100), "packaging_usd": str(Decimal(packaging)/100), "parts_minor": parts,
            "items": [{"id": i.id, "freight_minor": f, "insurance_minor": s, "packaging_minor": b} for i,f,s,b in zip(items,freight,insured,packed)]}


def extras(items, entries):
    if not isinstance(entries, list) or len(entries) > 100:
        fail("Допустимо до 100 дополнительных расходов")
    totals = [0]*len(items)
    saved = []
    for entry in entries:
        name = str(entry.get("name", "")).strip()
        if not name or len(name) > 200:
            fail("Укажите название расхода до 200 символов")
        amount = money(entry["amount"])
        rule = entry["rule"]
        if rule == "quantity":
            weights = [i.quantity for i in items]
        elif rule == "weight":
            weights = [i.weight_g*i.quantity for i in items]
            if any(x <= 0 for x in weights):
                fail("Заполните вес всех товаров")
        elif rule == "volume":
            weights = [i.length_mm*i.width_mm*i.height_mm*i.quantity for i in items]
            if any(x <= 0 for x in weights):
                fail("Заполните размеры всех товаров")
        elif rule == "purchase":
            weights = [i.purchase_minor for i in items]
        elif rule == "product":
            weights = [1 if i.product_id == entry.get("product_id") else 0 for i in items]
        else:
            fail("Неизвестное правило распределения расхода")
        shares = split(amount, weights)
        totals = [a+b for a,b in zip(totals, shares)]
        saved.append(dict(name=name, amount=str(Decimal(amount)/100), rule=rule,
                          product_id=entry.get("product_id") if rule == "product" else None,
                          allocations=[dict(id=i.id, amount_minor=a) for i,a in zip(items,shares)]))
    return saved, totals

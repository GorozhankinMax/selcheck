from decimal import Decimal
from .common import money, split, fail


def weight(i):
    volume = Decimal(i.length_mm * i.width_mm * i.height_mm) / 1000000000
    kg = Decimal(i.weight_g) / 1000
    if volume <= 0 or kg <= 0:
        fail("Для распределения доставки заполните вес и все размеры товаров в поставке")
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
        fail("Общий счет должен быть больше нуля и не меньше страховки с упаковкой")
    parts = split(paid, [total - insurance - packaging, insurance, packaging])
    freight = split(parts[0], [weight(i) for i in items]) if parts[0] else [0]*len(items)
    if insurance and any(i.unit_cny_minor is None for i in items):
        fail("Для страховки сначала внесите закупочные цены в юанях")
    insured = split(parts[1], [(i.unit_cny_minor or 0)*i.quantity for i in items]) if parts[1] else [0]*len(items)
    packed = split(parts[2], [i.quantity for i in items]) if parts[2] else [0]*len(items)
    return {"total_usd": str(Decimal(total)/100), "insurance_usd": str(Decimal(insurance)/100), "packaging_usd": str(Decimal(packaging)/100), "parts_minor": parts,
            "items": [{"id": i.id, "freight_minor": f, "insurance_minor": s, "packaging_minor": b} for i,f,s,b in zip(items,freight,insured,packed)]}

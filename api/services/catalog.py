from api.db.models import *
from .common import *


def product(db, user, p):
    item = get(db, Product, p["id"]) if p.get("id") else Product()
    before = serialize(item) if item.id else None
    name = p.get("name", "").strip()
    sku = p.get("sku", "").strip()
    if not name or not sku:
        fail("Укажите название и артикул")
    item.name = name
    item.sku = sku
    for k in [
        "weight_g",
        "length_mm",
        "width_mm",
        "height_mm",
        "target_days",
        "lead_days",
    ]:
        setattr(
            item,
            k,
            integer(
                p.get(
                    k,
                    getattr(item, k, None)
                    or (30 if k == "target_days" else 22 if k == "lead_days" else 0),
                )
            ),
        )
    item.active = bool(p.get("active", True))
    db.add(item)
    db.flush()
    audit(
        db,
        user,
        "products",
        item.id,
        "Изменен товар" if before else "Создан товар",
        before,
        serialize(item),
    )
    if before:
        from . import shipments
        affected = set()
        dimensions = ["weight_g", "length_mm", "width_mm", "height_mm"]
        for line in rows(db, ShipmentItem, product_id=item.id):
            if any(getattr(line, k) != getattr(item, k) for k in dimensions):
                affected.add(line.shipment_id)
                for k in dimensions:
                    setattr(line, k, getattr(item, k))
        for sid in sorted(affected):
            shipment = get(db, Shipment, sid)
            if shipment.delivery_minor is not None:
                terms = shipment.delivery_terms or {}
                shipments.costs(db, user, {"id": sid,
                    "delivery": str(Decimal(shipment.delivery_minor) / 100),
                    "direct": str(Decimal(shipment.direct_minor) / 100),
                    **{k: terms[k] for k in ["total_usd", "insurance_usd", "packaging_usd"] if k in terms}})
    return {"id": item.id}


def settings(db, user, p):
    if user.role != "admin":
        fail("Нужны права администратора")
    rate = integer(p["tax_bps"])
    if rate > 10000:
        fail("Ставка от 0 до 100%")
    if p.get("tax_basis") not in ["order", "actual"]:
        fail("Выберите расчетную налоговую базу")
    for key in ["tax_bps", "tax_basis", "timezone"]:
        if key in p:
            if key == "timezone":
                from zoneinfo import ZoneInfo

                ZoneInfo(p[key])
            old = db.get(Setting, key)
            before = old.value if old else None
            if old:
                old.value = p[key]
            else:
                db.add(Setting(key=key, value=p[key]))
            audit(db, user, "settings", 0, key, {"value": before}, {"value": p[key]})
    return {"ok": True}


def user_update(db, user, p):
    if user.role != "admin":
        fail("Нужны права администратора")
    target = get(db, User, p["id"]) if p.get("id") else User()
    before = serialize(target) if target.id else None
    if target.id == user.id and (not p.get("active", True) or p["role"] != "admin"):
        fail("Нельзя лишить себя административного доступа")
    if p["role"] not in ["admin", "user"]:
        fail("Неизвестная роль")
    target.telegram_id = integer(p["telegram_id"], 1)
    target.name = p["name"].strip()
    target.role = p["role"]
    target.active = bool(p.get("active", True))
    if not target.name:
        fail("Укажите имя")
    db.add(target)
    db.flush()
    audit(
        db, user, "users", target.id, "Изменен пользователь", before, serialize(target)
    )
    return {"id": target.id}

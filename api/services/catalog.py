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
    if "yandex_links" in p:
        from .yandex_accounting import links
        links(db, user, item, p["yandex_links"])
    if "ozon_links" in p:
        import os
        client_id = os.getenv("OZON_CLIENT_ID", "").strip()
        requested = p["ozon_links"]
        if not isinstance(requested, list) or len(requested) > 100:
            fail("Некорректный список связей Ozon")
        ids = [integer(x, 1) for x in requested]
        if len(set(ids)) != len(ids):
            fail("Товар Ozon выбран повторно")
        old = rows(db, OzonLink, product_id=item.id, client_id=client_id)
        if set(ids) != {x.external_id for x in old}:
            control = db.get(OzonRecord, (client_id, "control", "start"))
            if control and str(item.id) in control.data["opening"]:
                fail("Для товара с запущенным учетом связи Ozon зафиксированы")
            if user.role != "admin":
                fail("Связи Ozon изменяет администратор")
            from api.adapters.ozon import catalog_preview
            external = {x["product_id"]: x for x in catalog_preview()["items"]} if ids else {}
            for external_id in ids:
                if external_id not in external and external_id not in {x.external_id for x in old}:
                    fail("Товар не найден в загруженном каталоге Ozon")
                links = rows(db, OzonLink, client_id=client_id, external_id=external_id)
                if links and links[0].product_id != item.id:
                    fail("Этот товар Ozon уже связан с другим товаром SelCheck")
            for link in old:
                if link.external_id not in ids:
                    db.delete(link)
            for external_id in ids:
                if external_id not in {x.external_id for x in old}:
                    db.add(OzonLink(product_id=item.id,client_id=client_id,external_id=external_id,offer_id=external[external_id]["offer_id"]))
            audit(db,user,"products",item.id,"Изменены связи Ozon",{"ids":[x.external_id for x in old]}, {"ids":ids,"client_id":client_id})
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


def ozon_opening(db, user, p):
    import os
    client = os.getenv("OZON_CLIENT_ID", "").strip()
    product_id = integer(p["product_id"], 1)
    active = db.get(OzonRecord, (client, "control", "start"))
    if active and str(product_id) in active.data["opening"]:
        fail("Стартовые остатки уже зафиксированы")
    if not client or not rows(db, OzonLink, client_id=client, product_id=product_id):
        fail("Для товара нужна связь с текущим кабинетом Ozon")
    key = f"ozon_opening_{client}_{product_id}"
    value = {k: integer(p[k]) for k in ("fbs", "fbo")}
    value["as_of"] = stamp(p["as_of"]).isoformat()
    current = db.get(Setting, key)
    before = current.value if current else None
    if current:
        current.value = value
    else:
        db.add(Setting(key=key, value=value))
    audit(db, user, "settings", 0, key, before, value)
    return value


def settings(db, user, p):
    if user.role != "admin":
        fail("Нужны права администратора")
    rate = integer(p["tax_bps"])
    if rate > 10000:
        fail("Ставка от 0 до 100%")
    if p.get("tax_basis") not in ["order", "actual"]:
        fail("Выберите расчетную налоговую базу")
    if "safety_days" in p:
        p["safety_days"] = integer(p["safety_days"])
        if p["safety_days"] > 365:
            fail("Страховой запас от 0 до 365 дней")
    if "planning_alerts" in p and not isinstance(p["planning_alerts"], bool):
        fail("Некорректная настройка уведомлений")
    for key in ["tax_bps", "tax_basis", "timezone", "safety_days", "planning_alerts"]:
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

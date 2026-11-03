"""Ozon cutover and durable allocation of posting units. Caller holds the writer lock."""
import os
import hashlib
import json
from collections import defaultdict
from decimal import Decimal
from zoneinfo import ZoneInfo
from sqlalchemy import select
from api.db.models import Account, Allocation, Batch, Order, OrderItem, OzonLink, OzonRecord, Setting
from . import inventory, orders
from .common import fail, get, integer, money, rows, split, stamp


def client_id():
    return os.getenv("OZON_CLIENT_ID", "").strip()


def record(db, client, kind, ref):
    return db.get(OzonRecord, (client, kind, str(ref)))


def save(db, client, kind, ref, data):
    row = record(db, client, kind, ref)
    if row is None:
        db.add(OzonRecord(client=client, kind=kind, ref=str(ref), data=data))
    else:
        row.data = data


def start(db, user, payload):
    client = client_id()
    if not client or not os.getenv("OZON_API_KEY"):
        fail("Не настроен ключ Ozon")
    active = record(db, client, "control", "start")
    if active and not payload.get("product_id"):
        fail("Учет уже запущен")
    links = rows(db, OzonLink, client_id=client)
    if active:
        pid = integer(payload["product_id"], 1)
        if str(pid) in active.data["opening"]:
            fail("Товар уже участвует в учете")
        links = [link for link in links if link.product_id == pid]
    if not links:
        fail("Свяжите товары с Ozon")
    opening = {}
    for pid in {link.product_id for link in links}:
        draft = db.get(Setting, f"ozon_opening_{client}_{pid}")
        if not draft or stamp(draft.value["as_of"]) > stamp():
            fail("Сохраните остатки на дату сверки для каждого связанного товара")
        opening[str(pid)] = draft.value
        save(db, client, "stock", pid, {k: draft.value[k] for k in ("fbs", "fbo")})
    old = active.data if active else {}
    save(db, client, "control", "start", {"actor": user.id, "opening": {**old.get("opening", {}), **opening},
         "offers": {**old.get("offers", {}), **{link.offer_id: link.product_id for link in links}}})
    return {"ok": True}


def adjust_old(db, client, pid, scheme, change):
    row = record(db, client, "stock", pid)
    qty = row.data[scheme] + change
    if qty < 0:
        fail("Недостаточно старого остатка")
    row.data = {**row.data, scheme: qty}


LOC = {"fbs": "OWN_WAREHOUSE", "fbo": "MARKETPLACE_WAREHOUSE"}


def tracked_unit(db, user, account, client, post, pid, sku, index, price):
    loc = LOC[post["scheme"]]
    external = f"{client}/{post['number']}/{sku}/{index}"
    if loc == "OWN_WAREHOUSE" and post["status"] in ("awaiting_packaging", "awaiting_deliver"):
        return orders.create(db, user, {"account_id":account.id, "external_order_id":external,
            "date":post["date"], "external_status":post["status"], "items":[{"product_id":pid,
            "quantity":1, "price":str(Decimal(price)/100)}]}, source="ozon")["id"]
    if loc == "OWN_WAREHOUSE" and inventory.stock(db, pid)["available"] < 1:
        fail("Недостаточно принятого товара на своем складе")
    batches = db.scalars(select(Batch).filter_by(product_id=pid).order_by(Batch.received_at, Batch.id))
    batch = next((b for b in batches if stamp(b.received_at) <= stamp(post["date"]) and
                  inventory.balance(db, pid, loc, b.id) > 0), None)
    if not batch:
        fail("Нет принятой партии на складе отправления")
    order = Order(account_id=account.id, external_order_id=external,
                  external_status=post["status"], external_created_at=stamp(post["date"]),
                  ordered_at=stamp(post["date"]), shipped_at=stamp(post["date"]),
                  original_minor=price, sync_source="ozon", internal_status="DELIVERY")
    db.add(order)
    db.flush()
    item = OrderItem(order_id=order.id, product_id=pid, quantity=1, price_minor=price)
    db.add(item)
    db.flush()
    db.add(Allocation(order_item_id=item.id, batch_id=batch.id, quantity=1))
    inventory.move(db, user, pid, loc, -1, "OZON_POSTING", batch.id, order.id)
    inventory.move(db, user, pid, "CUSTOMER_DELIVERY", 1, "OZON_POSTING", batch.id, order.id)
    return order.id


def apply_post(db, user, client, config, post):
    account = rows(db, Account, marketplace="ozon")[0]
    state = post["status"]
    number = post["number"]
    existing = record(db, client, "posting", number)
    lines = dict(existing.data["lines"]) if existing else {}
    if state == "cancelled" and post.get("after_ship") is None and existing and existing.data["status"] in ("awaiting_packaging", "awaiting_deliver"):
        fail("Ozon не указал, была ли отмена до отгрузки")
    items = {str(i["sku"]): i for i in post["items"]}
    if len(items) != len(post["items"]) or lines and set(items) != set(lines):
        fail("Изменился состав отправления")
    if (existing and existing.data["status"] == state and
        all(lines[s]["qty"] == int(i["quantity"]) and lines[s]["pid"] == config["offers"].get(i["offer_id"])
            for s, i in items.items())):
        return
    for sku, item in items.items():
        qty = integer(item["quantity"], 1)
        pid = config["offers"].get(item["offer_id"])
        scheme = post["scheme"]
        if sku in lines and (lines[sku]["pid"] is not None or pid is None):
            line = lines[sku]
            if qty != line["qty"] or pid != line["pid"]:
                fail("Изменилось количество или товар отправления")
        else:
            before = pid and stamp(post["date"]) < stamp(config["opening"][str(pid)]["as_of"])
            old = qty if before else 0
            ids = []
            if pid and not before:
                old = min(qty, record(db, client, "stock", pid).data[scheme])
                if state == "cancelled" and post.get("after_ship") is None:
                    # Without an earlier observation shipment and origin are ambiguous.
                    fail("Впервые получена отмена. Требуется сверка происхождения")
                if item.get("currency_code") not in ("RUB", "RUR"):
                    fail("Неизвестная валюта цены товара")
                for idx in range(qty - old):
                    price = money(Decimal(str(item["price"])).normalize())
                    ids.append(tracked_unit(db, user, account, client, post, pid, sku, idx, price))
                adjust_old(db, client, pid, scheme, -old)
            line = {"pid": pid, "qty": qty, "old": old, "ids": ids, "returned_old": 0,
                    "before": bool(before), "released": False}
            lines[sku] = line
        # A cancellation of a reservation can release stock immediately. A cancellation
        # after dispatch waits for physical receipt from the returns feed.
        release = state == "cancelled" and post.get("after_ship") is False
        if release and not line["released"] and pid and not line["before"]:
            adjust_old(db, client, pid, scheme, line["old"])
            line = lines[sku] = {**line, "released": True}
        for oid in line["ids"]:
            order = get(db, Order, oid)
            order.external_status = state
            if order.internal_status == "RESERVED" and state == "cancelled" and release:
                orders.cancel(db, user, {"id":oid})
            elif order.internal_status == "RESERVED" and state not in ("awaiting_packaging","awaiting_deliver"):
                orders.ship_one(db, user, order)
            if state == "delivered" and order.internal_status == "DELIVERY":
                orders.buy(db, user, {"id": oid, "actual": str(Decimal(order.original_minor)/100),
                                      "date": post.get("delivered_at") or post["date"]})
            if state == "cancelled" and order.internal_status == "DELIVERY":
                if release:
                    orders.return_order(db, user, {"id": oid, "destination": LOC[scheme]})
                else:
                    orders.cancel(db, user, {"id": oid})
    save(db, client, "posting", number, {"lines": lines, "status": state, "scheme": post["scheme"]})


def apply_return(db, user, client, config, ret):
    pid = config["offers"].get(ret["offer"])
    if not pid or record(db, client, "returned", ret["id"]):
        return
    if stamp(ret["date"]) < stamp(config["opening"][str(pid)]["as_of"]):
        return
    dest = ret["destination"]
    if dest not in LOC and dest != "defect":
        fail("Не подтверждено место приема и пригодность товара")
    post = record(db, client, "posting", ret["number"])
    line = post.data["lines"].get(ret["sku"]) if post else None
    if not line or line["pid"] != pid:
        fail("Не найдено исходное отправление возврата")
    if line["released"]:
        fail("Отмененный резерв уже восстановлен. Проверьте физический возврат")
    available = [i for i in line["ids"] if get(db, Order, i).internal_status != "RETURNED"]
    old = line["old"] - line["returned_old"]
    qty = ret["qty"]
    if qty > old + len(available):
        fail("Количество возврата превышает отправленное")
    if old and available and qty < old + len(available) and ret.get("old_qty") is None:
        fail("Нужно определить долю старых товаров в частичном возврате")
    old = min(old, qty) if ret.get("old_qty") is None else integer(ret["old_qty"])
    if old > min(qty, line["old"] - line["returned_old"]) or qty-old > len(available):
        fail("Указанная доля старых товаров превышает остаток отправления")
    if dest in LOC:
        adjust_old(db, client, pid, dest, old)
    for oid in available[:qty-old]:
        orders.return_order(db, user, {"id": oid, "destination": LOC.get(dest, "DEFECTIVE")})
    return_day = stamp(ret["date"]).astimezone(ZoneInfo("Europe/Moscow")).date().isoformat()
    lines = {**post.data["lines"], ret["sku"]: {**line, "returned_old": line["returned_old"] + old,
             "first_return": min(return_day, line.get("first_return", return_day))}}
    post.data = {**post.data, "lines": lines}
    save(db, client, "returned", ret["id"], {"number":ret["number"], "qty":qty})


def resolve_return(db, user, p):
    client = client_id()
    progress = record(db, client, "control", "progress")
    ref = str(p["ref"])
    if not progress or not any(i["ref"] == ref and i.get("return") for i in progress.data["issues"]):
        fail("Возврат отсутствует в очереди сверки")
    if p["destination"] not in ("fbs", "fbo", "defect"):
        fail("Выберите место приема возврата")
    old = None if p.get("old_qty") in (None, "") else integer(p["old_qty"])
    if not p.get("date") or stamp(p["date"]) > stamp():
        fail("Укажите фактическую дату приема")
    save(db, client, "decision", ref, {"destination": p["destination"], "old_qty":old,
                                      "date":stamp(p["date"]).isoformat(), "actor":user.id})
    return {"ok":True}


def resolve_cancel(db, user, p):
    client = client_id()
    ref = str(p["ref"])
    progress = record(db, client, "control", "progress")
    if not progress or not any(i["ref"] == ref and i.get("cancel") for i in progress.data["issues"]):
        fail("Отмены нет в списке для сверки")
    if not isinstance(p.get("after_ship"), bool):
        fail("Уточните, был ли товар передан в доставку")
    save(db, client, "cancel_choice", ref, {"after_ship":p["after_ship"], "actor":user.id})
    return {"ok":True}


def distribute(db, client, charges, day=""):
    """Return actual net accrual per tracked order, excluded and unassigned totals."""
    tracked = defaultdict(int)
    excluded = 0
    review = []
    counts = defaultdict(int)
    for fee in charges:
        signature = hashlib.sha256(json.dumps([day, fee], sort_keys=True).encode()).hexdigest()
        counts[signature] += 1
        ref = signature + "-" + str(counts[signature])
        fee = {**fee, "ref": ref}
        choice = record(db, client, "fee_choice", ref)
        if choice:
            if choice.data["outside"]:
                excluded += fee["minor"]
            else:
                for oid, amount in choice.data["allocated"].items():
                    tracked[int(oid)] += amount
                excluded += fee["minor"] - sum(choice.data["allocated"].values())
            continue
        post = record(db, client, "posting", fee["number"]) if fee["number"] else None
        lines = post.data["lines"] if post and fee["kind"] == "POSTING" else {}
        selected = [lines.get(s) for s in fee["skus"]] if fee["skus"] else list(lines.values())
        if fee["currency"] != "RUB" or not selected or not all(selected):
            review.append(fee)
            continue
        ids = [i for line in selected for i in line["ids"]]
        count = sum(line["qty"] for line in selected)
        if not ids:
            excluded += fee["minor"]
            continue
        if len(selected) > 1 or (selected[0]["old"] and
                                 (fee.get("quantity") != count or selected[0].get("first_return", "9999") <= day)):
            # Cannot assign one aggregate across different products at different prices.
            review.append(fee)
            continue
        weights = [1]*len(ids) + [count-len(ids)]
        sign = -1 if fee["minor"] < 0 else 1
        portions = split(abs(fee["minor"]), weights)
        for oid, amount in zip(ids, portions):
            tracked[oid] += sign * amount
        excluded += sign * portions[-1]
    return tracked, excluded, review


def resolve_fee(db, user, p):
    client = client_id()
    progress = record(db, client, "control", "progress")
    fee = next((r for r in progress.data["pending"] if r["ref"] == p["ref"]), None) if progress else None
    if not fee or fee["currency"] != "RUB":
        fail("Нет рублевой строки для распределения")
    amount = money(p["amount"])
    if amount > abs(fee["minor"]):
        fail("Доля превышает сумму операции")
    allocated = {}
    if amount:
        order = get(db, Order, integer(p["order_id"], 1))
        if order.sync_source != "ozon" or not order.external_order_id.startswith(client + "/"):
            fail("Выберите учетную продажу текущего кабинета Ozon")
        allocated[str(order.id)] = amount if fee["minor"] >= 0 else -amount
    save(db, client, "fee_choice", fee["ref"], {"allocated":allocated,"outside":not amount,"actor":user.id})
    return {"ok":True}

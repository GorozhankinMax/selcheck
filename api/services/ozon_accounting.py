"""Ozon cutover and durable allocation of posting units. Caller holds the writer lock."""
import os
import hashlib
import json
import re
from collections import defaultdict
from decimal import Decimal
from zoneinfo import ZoneInfo
from sqlalchemy import select
from api.db.models import Account, Allocation, Batch, Movement, Order, OrderItem, OzonLink, OzonRecord, YandexRecord, Setting
from . import inventory, orders, old_stock
from .common import fail, get, integer, money, rows, stamp


def client_id():
    return os.getenv("OZON_CLIENT_ID", "").strip()


def record(db, client, kind, ref):
    cls = YandexRecord if client.startswith(("yandex/", "yandex-business/")) else OzonRecord
    return db.get(cls, (client, kind, str(ref)))


def save(db, client, kind, ref, data):
    row = record(db, client, kind, ref)
    if row is None:
        cls = YandexRecord if client.startswith(("yandex/", "yandex-business/")) else OzonRecord
        db.add(cls(client=client, kind=kind, ref=str(ref), data=data))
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
    from api.adapters.ozon_stock import available_fbo
    snapshot = available_fbo([link.offer_id for link in links])
    cutover = stamp().isoformat()
    opening = {}
    for pid in {link.product_id for link in links}:
        draft = db.get(Setting, f"ozon_opening_{client}_{pid}")
        if not draft or stamp(draft.value["as_of"]) > stamp():
            fail("Сохраните остатки на дату сверки для каждого связанного товара")
        value = {**draft.value, "as_of": cutover,
                 "fbo": sum(snapshot[link.offer_id] for link in links if link.product_id == pid),
                 "fbo_source": "ozon_api", "fbo_snapshot_at": cutover}
        pool = old_stock.initialize(db, pid, value["fbs"], cutover)
        value = {**value, "fbs": pool["quantity"], "as_of": pool["as_of"], "fbo_as_of": cutover}
        opening[str(pid)] = value
        save(db, client, "stock", pid, {k: value[k] for k in ("fbs", "fbo")})
    old = active.data if active else {}
    save(db, client, "control", "start", {"actor": user.id, "opening": {**old.get("opening", {}), **opening},
         "offers": {**old.get("offers", {}), **{link.offer_id: link.product_id for link in links}}})
    return {"ok": True}


def adjust_old(db, client, pid, scheme, change):
    if scheme == "fbs" and old_stock.adjust(db, pid, change):
        return
    row = record(db, client, "stock", pid)
    qty = row.data[scheme] + change
    if qty < 0:
        fail("Недостаточно старого остатка")
    row.data = {**row.data, scheme: qty}


LOC = {"fbs": "OWN_WAREHOUSE", "fbo": "MARKETPLACE_WAREHOUSE"}


def tracked_unit(db, user, account, client, post, pid, sku, index, price, source="ozon"):
    loc = LOC[post["scheme"]]
    external = f"{client}/{post['number']}/{sku}/{index}"
    if post["status"] == "cancelled" and post.get("after_ship") is False:
        # A cancellation before dispatch never consumed a physical unit, even
        # when first observed after the warehouse has sold out.
        order = Order(account_id=account.id, external_order_id=external, sync_source=source,
            external_status=post["status"], external_created_at=stamp(post["date"]),
            ordered_at=stamp(post["date"]), cancelled_at=stamp(),
            original_minor=price, internal_status="CANCELLED")
        db.add(order)
        db.flush()
        db.add(OrderItem(order_id=order.id,product_id=pid,quantity=1,price_minor=price))
        return order.id
    if loc == "OWN_WAREHOUSE" and post["status"] in ("awaiting_packaging", "awaiting_deliver"):
        return orders.create(db, user, {"account_id":account.id, "external_order_id":external,
            "date":post["date"], "external_status":post["status"], "items":[{"product_id":pid,
            "quantity":1, "price":str(Decimal(price)/100)}]}, source=source)["id"]
    if loc == "OWN_WAREHOUSE" and inventory.stock(db, pid)["available"] < 1:
        fail("Недостаточно принятого товара на своем складе")
    batches = db.scalars(select(Batch).filter_by(product_id=pid).order_by(Batch.received_at, Batch.id))
    def owned_balance(batch):
        if loc != "MARKETPLACE_WAREHOUSE":
            return inventory.balance(db, pid, loc, batch.id)
        # The legacy inventory location is shared by marketplaces. Never let
        # one account consume another account's returned stock.
        return sum(m.quantity for m in db.scalars(select(Movement).join(Order, Movement.order_id == Order.id)
            .where(Movement.product_id == pid, Movement.batch_id == batch.id,
                   Movement.location == loc, Order.account_id == account.id, Order.sync_source == source)))
    batch = next((b for b in batches if stamp(b.received_at) <= stamp(post["date"]) and
                  owned_balance(b) > 0), None)
    if not batch:
        fail("Нет принятой партии на складе отправления")
    order = Order(account_id=account.id, external_order_id=external,
                  external_status=post["status"], external_created_at=stamp(post["date"]),
                  ordered_at=stamp(post["date"]), shipped_at=stamp(post["date"]),
                  original_minor=price, sync_source=source, internal_status="DELIVERY")
    db.add(order)
    db.flush()
    item = OrderItem(order_id=order.id, product_id=pid, quantity=1, price_minor=price)
    db.add(item)
    db.flush()
    db.add(Allocation(order_item_id=item.id, batch_id=batch.id, quantity=1))
    inventory.move(db, user, pid, loc, -1, source.upper()+"_POSTING", batch.id, order.id)
    inventory.move(db, user, pid, "CUSTOMER_DELIVERY", 1, source.upper()+"_POSTING", batch.id, order.id)
    return order.id


def apply_post(db, user, client, config, post):
    source = config.get("source", "ozon")
    account = get(db, Account, config["account_id"]) if config.get("account_id") else rows(db, Account, marketplace=source)[0]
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
            before = pid and stamp(post["date"]) < stamp(config["opening"][str(pid)].get("fbo_as_of" if scheme == "fbo" else "as_of", config["opening"][str(pid)]["as_of"]))
            old = qty if before else 0
            ids = []
            if pid and not before:
                old = min(qty, old_stock.available(db, record(db, client, "stock", pid), pid, scheme))
                if state == "cancelled" and post.get("after_ship") is None:
                    # Without an earlier observation shipment and origin are ambiguous.
                    fail("Впервые получена отмена. Требуется сверка происхождения")
                if item.get("currency_code") not in ("RUB", "RUR"):
                    fail("Неизвестная валюта цены товара")
                for idx in range(qty - old):
                    price = money(Decimal(str(item["price"])).normalize())
                    ids.append(tracked_unit(db, user, account, client, post, pid, sku, idx, price, source))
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
    save(db, client, "posting", number, {"lines": lines, "status": state, "scheme": post["scheme"], "date": post["date"]})


def apply_return(db, user, client, config, ret):
    pid = config["offers"].get(ret["offer"])
    if not pid or record(db, client, "returned", ret["id"]):
        return
    opening = config["opening"][str(pid)]
    cutoff = opening.get("fbo_as_of", opening["as_of"]) if ret["destination"] == "fbo" else opening["as_of"]
    if stamp(ret["date"]) < stamp(cutoff):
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
    # Cutover policy: sold units are old first, returned units are new first.
    # This is an accounting convention, not physical instance identification.
    old = max(0, qty - len(available)) if ret.get("old_qty") is None else integer(ret["old_qty"])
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


def fee_target(fee, lines):
    """One order id, 'outside', or None when the row needs review."""
    # A charge can refer to a posting even when Ozon classifies it as a
    # separate service (for example acquiring). Callers match the complete
    # posting number first; its items determine whether assignment is unique.
    if fee["currency"] != "RUB":
        return None
    selected = [lines.get(s) for s in fee["skus"]] if fee["skus"] else list(lines.values())
    if not selected or not all(selected):
        return None
    ids = [i for line in selected for i in line["ids"]]
    if not ids:
        return "outside"
    if len(selected) == 1 and selected[0]["qty"] == 1 and len(ids) == 1:
        return ids[0]
    return None


def general_charge(fee):
    return (fee.get("kind") == "NON_ITEM" and fee.get("currency") == "RUB"
            and not fee.get("skus")
            and not re.fullmatch(r"[0-9]+-[0-9]+-[0-9]+", str(fee.get("number") or "")))


def incomplete_orders(db, client, pending):
    ids = set()
    for fee in pending:
        post = record(db, client, "posting", fee.get("number") or "")
        if post:
            for line in post.data["lines"].values():
                for oid in line["ids"]:
                    # A shared service awaiting attribution does not invalidate
                    # the separate, SKU-specific costs of a closed refusal.
                    order = db.get(Order, oid)
                    if (order and order.internal_status in ("CANCELLED", "RETURNED")
                            and fee.get("kind") in ("ITEM", "NON_ITEM")
                            and fee["minor"] < 0 and not fee.get("skus")):
                        continue
                    ids.add(oid)
    return ids


def distribute(db, client, charges, day="", unique_postings=None, sale_evidence=None):
    """Return actual net accrual per tracked order, excluded and unassigned totals."""
    tracked = defaultdict(int)
    excluded = 0
    review = []
    counts = defaultdict(int)
    for fee in charges:
        # Tax metadata must not invalidate existing fee-allocation decisions.
        identity = {k:v for k,v in fee.items() if k not in ("tax_components", "item_breakdown")}
        signature = hashlib.sha256(json.dumps([day, identity], sort_keys=True).encode()).hexdigest()
        counts[signature] += 1
        ref = signature + "-" + str(counts[signature])
        fee = {**fee, "ref": ref}
        choice = record(db, client, "fee_choice", ref)
        if choice:
            if choice.data["outside"]:
                excluded += fee["minor"]
            elif len(choice.data["allocated"]) == 1 and list(choice.data["allocated"].values()) == [fee["minor"]]:
                assigned = int(next(iter(choice.data["allocated"])))
                tracked[assigned] += fee["minor"]
                if sale_evidence is not None:
                    sale_evidence[assigned] |= bool(fee.get("tax_components") or fee["minor"] > 0)
            else:
                review.append(fee)
            continue
        post = record(db, client, "posting", fee["number"]) if fee["number"] else None
        if not post and fee.get("kind") == "ITEM" and unique_postings and fee["number"] in unique_postings:
            post = record(db, client, "posting", unique_postings[fee["number"]])
        parts = fee.get("item_breakdown")
        if parts and post and sum(parts.values()) == fee["minor"]:
            targets = [(fee_target({**fee,"skus":[sku]},post.data["lines"]), amount)
                       for sku, amount in parts.items()]
            if any(target is None for target, _ in targets):
                review.append(fee)
                continue
            for target, amount in targets:
                if target == "outside":
                    excluded += amount
                else:
                    tracked[target] += amount
                    if sale_evidence is not None:
                        sale_evidence.setdefault(target, False)
            continue
        target = fee_target(fee, post.data["lines"] if post else {})
        if target is None:
            review.append(fee)
        elif target == "outside":
            excluded += fee["minor"]
        else:
            tracked[target] += fee["minor"]
            if sale_evidence is not None:
                sale_evidence[target] |= bool(fee.get("tax_components") or
                                              (fee.get("kind") == "POSTING" and fee["minor"] > 0))
    for oid in incomplete_orders(db, client, review):
        tracked.pop(oid, None)
    return tracked, excluded, review


def marketplace_buyouts(db, client, sale_evidence, incomplete, issues):
    """Only supplement missing sales. Never turn a buyout into a cash receipt."""
    groups = defaultdict(list)
    for month in rows(db, OzonRecord, client=client, kind="buyout_month"):
        for item in month.data["items"]:
            groups[item["number"], item["sku"]].append(item)
    extra = {}
    for (number, sku), items in groups.items():
        post = record(db, client, "posting", number)
        line = post.data["lines"].get(sku) if post else None
        if line and not line["ids"]:
            continue
        # A partial report cannot identify which physical unit was sold.
        prices = {i["minor"] // i["qty"] for i in items}
        if (not line or sum(i["qty"] for i in items) != line["qty"] or len(prices) != 1):
            issues.append({"ref":number, "message":f"Проверьте выкуп Ozon для SKU {sku}: нет однозначного соответствия"})
            continue
        for oid in line["ids"]:
            if oid in incomplete or sale_evidence.get(oid):
                continue
            order = db.get(Order, oid)
            if order and order.internal_status == "BOUGHT":
                extra[str(oid)] = next(iter(prices))
    return extra


def resolve_fee(db, user, p):
    client = client_id()
    progress = record(db, client, "control", "progress")
    fee = next((r for r in progress.data["pending"] if r["ref"] == p["ref"]), None) if progress else None
    if not fee or fee["currency"] != "RUB":
        fail("Нет рублевой строки для распределения")
    if "amount" in p:
        fail("Обновите приложение и выберите назначение всей строки")
    if "order_id" not in p:
        fail("Выберите назначение начисления")
    allocated = {}
    if p["order_id"] != "outside":
        order = get(db, Order, integer(p["order_id"], 1))
        if order.sync_source != "ozon" or not order.external_order_id.startswith(client + "/"):
            fail("Выберите учетную продажу текущего кабинета Ozon")
        allocated[str(order.id)] = fee["minor"]
    save(db, client, "fee_choice", fee["ref"], {"allocated":allocated,"outside":not allocated,"actor":user.id})
    return {"ok":True}

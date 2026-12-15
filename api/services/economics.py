from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
from api.db.models import *
from .common import *
from .inventory import stock, balance


def config(db):
    return {s.key: s.value for s in rows(db, Setting)}


def in_period(date, start, end):
    return start <= stamp(date) < end


def calculate(db):
    cfg = config(db)
    from .tax_estimate import bases
    marketplace_tax_bases = bases(db)
    rate = Decimal(str(cfg.get("tax_bps", 600))) / 10000
    orders = rows(db, Order)
    accounts = {x.id: x for x in rows(db, Account)}
    batches = {x.id: x for x in rows(db, Batch)}
    items = defaultdict(list)
    alloc = defaultdict(list)
    fees = defaultdict(int)
    for i in rows(db, OrderItem):
        items[i.order_id].append(i)
    for a in rows(db, Allocation):
        alloc[a.order_item_id].append(a)
    for f in rows(db, FinancialTransaction):
        fees[f.order_id] += f.amount_minor
    # Ozon daily reports already include all posting-level withholdings.
    # Bridge gross sales to the signed net exactly once, including late refunds.
    ozon_net = {}
    expenses_only = {int(oid) for r in rows(db, OzonRecord, kind="control", ref="expenses_only") for oid in r.data}
    for snapshot in rows(db, OzonRecord, kind="control", ref="net"):
        ozon_net.update({int(oid): amount for oid, amount in snapshot.data.items()})
    for snapshot in rows(db, YandexRecord, kind="control", ref="net"):
        ozon_net.update({int(oid): amount for oid, amount in snapshot.data.items()})
    for o in orders:
        if o.sync_source in ("ozon", "yandex"):
            gross = (o.actual_minor or 0) if o.internal_status == "BOUGHT" and o.id not in expenses_only else 0
            # No confirmed accrual means no contribution from proceeds yet.
            net = ozon_net.get(o.id,0)
            # A positive accrual before buyout (or before a return's refund)
            # is not profit without the completed sale and its cost/tax.
            fees[o.id] = gross - (min(net,0) if o.internal_status != "BOUGHT" else net) if o.id in ozon_net else 0
    # Allocate each batch budget across successful sales, losses and remaining units.
    # Stable IDs break equal-remainder ties; returned sales release their cost share.
    bought_ids = {o.id for o in orders if o.internal_status == "BOUGHT"}
    item_orders = {i.id: i.order_id for group in items.values() for i in group}
    loss_movements = [m for m in rows(db, Movement) if (
        m.location == "OWN_WAREHOUSE" and m.reason in
        ["DEFECT", "LOSS", "PERSONAL", "OTHER", "INVENTORY_LOSS", "SHORTAGE"]
    ) or (m.location == "LOSS_LEDGER" and m.reason == "RETURN_DEFECT")]
    buckets = defaultdict(list)
    for group in alloc.values():
        for a in group:
            if item_orders[a.order_item_id] in bought_ids:
                buckets[a.batch_id].append((("sale", a.id), a.quantity))
    for m in loss_movements:
        buckets[m.batch_id].append((("loss", m.id), abs(m.quantity)))
    costs = {}
    for bid, parts in buckets.items():
        parts.sort(key=lambda part: part[0])
        batch = batches[bid]
        remaining = batch.quantity - sum(q for _, q in parts)
        if remaining < 0:
            fail("Списания превышают количество партии")
        weights = [q for _, q in parts] + [remaining]
        for (key, _), amount in zip(parts, split(batch.total_cost_minor, weights)):
            costs[key] = amount
    entries = []
    for o in orders:
        oi = items[o.id]
        weights = [i.price_minor * i.quantity or i.quantity for i in oi]
        bought = o.internal_status == "BOUGHT"
        accrual_pending = o.sync_source in ("ozon", "yandex") and (o.id not in ozon_net or (bought and o.id in expenses_only))
        revenue = split(o.actual_minor or 0, weights) if bought and not accrual_pending else [0] * len(oi)
        charges = split(abs(fees[o.id]), weights) if fees[o.id] else [0] * len(oi)
        pending = max(ozon_net.get(o.id,0),0) if o.sync_source in ("ozon","yandex") and not bought else 0
        pending_parts = split(pending,weights) if pending else [0]*len(oi)
        tax_base = (
            o.tax_base_minor
            if o.tax_base_minor is not None
            else (
                o.original_minor
                if cfg.get("tax_basis", "order") == "order"
                else o.actual_minor or 0
            )
        )
        tax_missing = False
        if o.sync_source in ("ozon", "yandex") and o.tax_base_minor is None:
            tax_missing = bought and o.id not in marketplace_tax_bases
            tax_base = max(marketplace_tax_bases.get(o.id, 0), 0)
        taxes = (
            split(rounded(Decimal(tax_base) * rate), weights)
            if bought and accounts[o.account_id].marketplace in ("ozon", "yandex")
            else [0] * len(oi)
        )
        for ix, i in enumerate(oi):
            # FIFO cost is known at buyout even when the financial report is late.
            allocation_costs = {a.id: costs.get(("sale", a.id), 0) for a in alloc[i.id]}
            cost = sum(allocation_costs.values())
            entries.append(
                {
                    "order_id": o.id,
                    "item_id": i.id,
                    "product_id": i.product_id,
                    "account_id": o.account_id,
                    "marketplace": accounts[o.account_id].marketplace,
                    "status": o.internal_status,
                    "external": o.external_order_id,
                    "order_number": (o.external_order_id.rsplit("/",3)[-3]
                        if o.sync_source in ("ozon","yandex") and o.external_order_id and o.external_order_id.count("/")>=3
                        else o.external_order_id),
                    "pending_accrual": pending_parts[ix],
                    "financial_state": ("awaiting_buyout" if o.sync_source in ("ozon","yandex") and o.internal_status in ("RESERVED","DELIVERY")
                        else "return_finance_pending" if pending_parts[ix] else "awaiting_report" if accrual_pending else "ready"),
                    "accrual_pending": accrual_pending,
                    "date": o.ordered_at,
                    "bought_at": o.bought_at,
                    "ordered_units": i.quantity,
                    "bought_units": i.quantity if bought else 0,
                    "ordered": i.price_minor * i.quantity,
                    "revenue": revenue[ix],
                    "cost": rounded(cost),
                    "fees": charges[ix] * (1 if fees[o.id] >= 0 else -1),
                    "tax": taxes[ix],
                    "tax_missing": tax_missing,
                    "expenses": 0,
                    "promotion": 0,
                    "preliminary": accrual_pending or not o.finance_final
                    or any(batches[a.batch_id].preliminary for a in alloc[i.id]),
                    "allocations": alloc[i.id],
                    "allocation_costs": allocation_costs,
                }
            )
    # Allocations are computed from source facts, never stored stale. Remainders use largest remainder.
    unapplied = []
    for e in rows(db, Expense, voided=False):
        if e.category == "Налог":
            continue  # actual tax cash is separate from estimated economic tax
        pids = {x.product_id for x in rows(db, ExpenseProduct, expense_id=e.id)}
        if (
            not pids
            and not e.marketplace
            and not e.shipment_id
            and e.category != "Продвижение Авито"
        ):
            unapplied.append(e)
            continue
        start = (
            stamp(e.date).astimezone(ZoneInfo(cfg.get("timezone", "Europe/Moscow"))).replace(
                day=1, hour=0, minute=0, second=0, microsecond=0
            )
            if not e.period_start
            else stamp(e.period_start)
        )
        end = (
            stamp(e.period_end)
            if e.period_end
            else (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        )
        valid = [
            x
            for x in entries
            if x["bought_units"]
            and in_period(x["date"], start, end)
            and (not pids or x["product_id"] in pids)
            and (not e.marketplace or x["marketplace"] == e.marketplace)
            and (
                not e.shipment_id
                or any(
                    batches[a.batch_id].shipment_item_id
                    and get(
                        db, ShipmentItem, batches[a.batch_id].shipment_item_id
                    ).shipment_id
                    == e.shipment_id
                    for a in x["allocations"]
                )
            )
        ]
        if not valid:
            unapplied.append(e)
            continue
        portions = (
            split(
                e.amount_minor,
                [
                    x["bought_units"] if e.rule == "quantity" else x["revenue"]
                    for x in valid
                ],
            )
            if any(x["revenue"] for x in valid) or e.rule == "quantity"
            else split(e.amount_minor, [x["bought_units"] for x in valid])
        )
        for x, portion in zip(valid, portions):
            x["expenses"] += portion
            if e.category == "Продвижение Авито":
                x["promotion"] += portion
    for x in entries:
        # Business profit is shown before tax. Tax is a separate reference amount;
        # Avito is excluded from its calculation entirely.
        x["profit"] = x["revenue"] - x["cost"] - x["fees"] - x["expenses"]
    losses = [
        {"product_id": m.product_id, "batch_id": m.batch_id,
         "date": m.created_at, "amount": costs[("loss", m.id)]}
        for m in loss_movements
    ]
    return entries, unapplied, losses, batches


def totals(entries):
    keys = [
        "ordered_units",
        "bought_units",
        "ordered",
        "revenue",
        "cost",
        "fees",
        "tax",
        "expenses",
        "promotion",
        "profit",
    ]
    out = {k: sum(x[k] for x in entries) for k in keys}
    out["margin"] = (
        str(Decimal(out["profit"]) * 100 / out["revenue"]) if out["revenue"] else "0"
    )
    out["preliminary"] = any(x["preliminary"] for x in entries if x["bought_units"])
    bought = [x for x in entries if x["bought_units"]]
    exceptions = [x for x in entries if x.get("status") in ("CANCELLED", "RETURNED")]
    other = [x for x in entries if not x["bought_units"] and x.get("status") not in ("CANCELLED", "RETURNED")]
    out["bought_profit"] = sum(x["profit"] for x in bought)
    out["pending_units"] = sum(x["bought_units"] for x in bought if x.get("accrual_pending"))
    out["unreported_exceptions"] = sum(x["ordered_units"] for x in exceptions if x.get("accrual_pending"))
    out["preliminary"] |= bool(out["unreported_exceptions"])
    out["exception_profit"] = sum(x["profit"] for x in exceptions)
    out["other_profit"] = sum(x["profit"] for x in other)
    out["exception_units"] = sum(x["ordered_units"] for x in exceptions)
    out["bought_fees"] = sum(x["fees"] for x in bought)
    out["exception_fees"] = sum(x["fees"] for x in exceptions)
    out["pending_accrual"] = sum(x.get("pending_accrual",0) for x in entries)
    out["preliminary"] = out["preliminary"] or bool(out["pending_accrual"])
    out["orders"] = [{k:x.get(k) for k in ("order_id","external","order_number","marketplace","pending_accrual","financial_state","status","ordered_units","bought_units",
        "revenue","cost","fees","tax","expenses","profit","accrual_pending")} for x in entries]
    return out


def yandex_general_expenses(db, start, end):
    from api.adapters.yandex_reports import transaction_day
    cutoffs = {}
    for state in rows(db, YandexRecord, kind="control", ref="start"):
        business = str(state.data["business"])
        dates = [stamp(v["as_of"]) for v in state.data["opening"].values()]
        if dates:
            cutoffs[business] = max(cutoffs.get(business, max(dates)), max(dates))
    statements = {}
    for cls in (OzonRecord, YandexRecord):
        for row in rows(db, cls, kind="points"):
            statements[(row.client, row.ref)] = row
    amount = 0
    for (client, _), statement in statements.items():
        cutoff = cutoffs.get(client.removeprefix("yandex-business/"))
        if cutoff is None:
            continue
        for operation in statement.data.get("general", []):
            day = transaction_day({"transactionDate": operation["date"]})
            date = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo("Europe/Moscow"))
            # Date-only statements cannot safely include a partially old start day.
            if date >= cutoff and in_period(date, start, end):
                amount -= operation["minor"]
    return amount


def cash_view(cash):
    """Net purchase corrections at the same effective date; keep the journal intact."""
    groups, result = {}, []
    prefixes = ("Закупка ", "Сторно закупки при исправлении ", "Исправленная закупка ")
    for row in cash:
        if not row.get("shipment_id") or not row["label"].startswith(prefixes):
            result.append(row)
            continue
        key = (row["shipment_id"], stamp(row["date"]).astimezone(timezone.utc))
        groups.setdefault(key, []).append(row)
    for rows_ in groups.values():
        amount = sum(r["amount_minor"] for r in rows_)
        if not amount:
            continue
        latest = max(rows_, key=lambda r:r["id"])
        label = latest["label"]
        if len(rows_) > 1:
            purchase = next((r for r in reversed(sorted(rows_, key=lambda r:r["id"])) if r["label"].startswith(("Закупка ", "Исправленная закупка "))), latest)
            label = purchase["label"].replace("Исправленная закупка ", "Закупка ", 1) + " · сумма уточнена"
        result.append({**latest,"amount_minor":amount,"label":label})
    return result


def report(db, start, end, calculated=None):
    entries, unapplied, losses, batches = calculated or calculate(db)
    selected = [x for x in entries if in_period(x["date"], start, end)]
    total = totals(selected)
    total["sync_errors"] = [s.marketplace for s in rows(db, Integration, process="finance") if s.status == "ERROR"]
    total["preliminary"] |= bool(total["sync_errors"])
    total["tax_by_marketplace"] = {
        mp: sum(x["tax"] for x in selected if x["marketplace"] == mp)
        for mp in ("ozon", "yandex")
    }
    total["tax_missing_orders"] = len({x["order_id"] for x in selected if x.get("tax_missing")})
    total["general_expenses"] = sum(
        e.amount_minor for e in unapplied if in_period(e.date, start, end)
    )
    # Monthly business statements are not order income. Only their unassigned
    # operations enter the business total, once per business/month.
    total["yandex_general_expenses"] = yandex_general_expenses(db, start, end)
    total["ozon_general_expenses"] = -sum(
        item["minor"] for row in rows(db, OzonRecord, kind="control", ref="general")
        for item in row.data.get("items", [])
        if in_period(datetime.fromisoformat(item["date"]).replace(tzinfo=ZoneInfo("Europe/Moscow")), start, end)
    )
    total["general_expenses"] += total["yandex_general_expenses"] + total["ozon_general_expenses"]
    total["losses"] = sum(
        x["amount"] for x in losses if in_period(x["date"], start, end)
    )
    total["net_profit"] = total["profit"] - total["general_expenses"] - total["losses"]
    groups = {}
    for dimension in ["product_id", "marketplace", "account_id"]:
        groups[dimension] = {
            str(key): totals([x for x in selected if x[dimension] == key])
            for key in set(x[dimension] for x in selected)
        }
    groups["product_marketplace"] = {
        str(pid): {
            mp: totals(
                [
                    x
                    for x in selected
                    if x["product_id"] == pid and x["marketplace"] == mp
                ]
            )
            for mp in ["ozon", "yandex", "avito"]
        }
        for pid in set(x["product_id"] for x in selected)
    }
    cash = cash_view([serialize(x) for x in rows(db, Cash) if in_period(x.date, start, end)])
    cfg = config(db)
    tz = ZoneInfo(cfg.get("timezone", "Europe/Moscow"))
    today = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = today + timedelta(days=1)
    ordered_today = [x for x in entries if in_period(x["date"], today, tomorrow)]
    bought_today = [
        x
        for x in entries
        if x["bought_units"] and in_period(x["bought_at"], today, tomorrow)
    ]
    chart = []
    day = start.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    while day < end:
        part = [
            x for x in selected if in_period(x["date"], day, day + timedelta(days=1))
        ]
        chart.append(
            {
                "date": day.date().isoformat(),
                "ordered": sum(x["ordered"] for x in part),
                "bought": sum(x["revenue"] for x in part),
            }
        )
        day += timedelta(days=1)
    return {
        "total": total,
        "groups": groups,
        "cash": cash,
        "cash_totals": {
            "in": sum(x["amount_minor"] for x in cash if x["amount_minor"] > 0),
            "out": -sum(x["amount_minor"] for x in cash if x["amount_minor"] < 0),
            "flow": sum(x["amount_minor"] for x in cash),
        },
        "today": {
            "ordered": sum(x["ordered"] for x in ordered_today),
            "ordered_units": sum(x["ordered_units"] for x in ordered_today),
            "bought": sum(x["revenue"] for x in bought_today),
            "bought_units": sum(x["bought_units"] for x in bought_today),
        },
        "chart": chart,
        "period": {"from": start.isoformat(), "to": end.isoformat()},
    }


def procurement(db, product):
    s = stock(db, product.id)
    orders = {o.id: o for o in rows(db, Order)}
    now = stamp()
    rates = {}
    cancels = {}
    for days in [7, 30, 90]:
        relevant = [
            i
            for i in rows(db, OrderItem, product_id=product.id)
            if now - timedelta(days=days) <= stamp(orders[i.order_id].ordered_at) <= now
        ]
        count = sum(i.quantity for i in relevant)
        cancelled = sum(i.quantity for i in relevant if orders[i.order_id].cancelled_at)
        rates[str(days)] = str(Decimal(count) / days)
        cancels[str(days)] = str(Decimal(cancelled) / count if count else 0)
    speed = sum(
        Decimal(rates[str(d)]) * (1 - Decimal(cancels[str(d)])) * w
        for d, w in [(7, Decimal(".5")), (30, Decimal(".3")), (90, Decimal(".2"))]
    )
    leads = [
        (stamp(s.received_at) - stamp(s.ordered_at)).days
        for s in rows(db, Shipment, status="RECEIVED")
        if any(
            i.product_id == product.id for i in rows(db, ShipmentItem, shipment_id=s.id)
        )
    ]
    lead = rounded(Decimal(sum(leads)) / len(leads)) if leads else product.lead_days
    from decimal import ROUND_CEILING

    recommend = max(
        0,
        int(
            (
                speed * (lead + product.target_days)
                - s["available"]
                - s["CHINA_IN_TRANSIT"]
            ).to_integral_value(rounding=ROUND_CEILING)
        ),
    )
    coverage = str(Decimal(s["available"]) / speed) if speed else None
    return {
        "rates": rates,
        "cancellation_rates": cancels,
        "speed": str(speed),
        "lead_days": lead,
        "target_days": product.target_days,
        "coverage": coverage,
        "recommended": recommend,
        "priority": (
            "critical"
            if speed and Decimal(s["available"]) / speed < lead
            else "soon" if recommend else "normal"
        ),
        "formula": "Темп = 50% × 7 дней + 30% × 30 дней + 20% × 90 дней, каждый с поправкой на отмены. Закуп = округление вверх(темп × (срок + целевой запас) − доступно − в пути).",
    }


def shipment_economics(db, sid, calculated=None):
    items = rows(db, ShipmentItem, shipment_id=sid)
    ids = {i.id for i in items}
    entries, _, losses, batches = calculated or calculate(db)
    bs = {id: b for id, b in batches.items() if b.shipment_item_id in ids}
    out = {
        "invested": sum(
            i.purchase_minor + i.delivery_minor + i.direct_minor for i in items
        ),
        "units": sum(i.quantity for i in items),
        "bought_units": 0,
        "revenue": 0,
        "profit": 0,
        "remaining": 0,
        "preliminary": get(db, Shipment, sid).delivery_minor is None,
    }
    for x in entries:
        aa = x["allocations"]
        weights = [a.quantity for a in aa]
        if not aa:
            continue
        revenues = split(x["revenue"], weights)
        profits = split(abs(x["profit"]), weights)
        for a, r, p in zip(aa, revenues, profits):
            if a.batch_id in bs:
                out["preliminary"] |= bool(x["bought_units"] and x["accrual_pending"])
                out["bought_units"] += a.quantity if x["bought_units"] else 0
                out["revenue"] += r
                # True batch COGS, with non-COGS amounts split by quantity.
                noncost = (
                    split(x["revenue"] - x["fees"] - x["expenses"], weights)
                    if x["revenue"] >= x["fees"] + x["expenses"]
                    else [
                        -v
                        for v in split(
                            x["fees"] + x["expenses"] - x["revenue"], weights
                        )
                    ]
                )
                out["profit"] += noncost[aa.index(a)] - x["allocation_costs"][a.id]
    out["profit"] -= sum(x["amount"] for x in losses if x["batch_id"] in bs)
    out["remaining"] = sum(
        balance(db, b.product_id, "OWN_WAREHOUSE", b.id)
        + balance(db, b.product_id, "MARKETPLACE_WAREHOUSE", b.id)
        for b in bs.values()
    )
    out["roi"] = (
        str(Decimal(out["profit"]) * 100 / out["invested"]) if out["invested"] else None
    )
    return out

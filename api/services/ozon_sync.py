"""Periodic Ozon importer. Network reads finish before acquiring the accounting lock."""
import asyncio
import logging
import re
from collections import Counter, defaultdict
from datetime import timedelta, date
from threading import Lock
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from api.adapters import ozon_feed as feed
from api.db.models import OzonRecord, User, Integration, Order
from api.db.session import Session, lock
from .common import rows, get, stamp
from . import ozon_accounting as ledger

gate = Lock()


def confirm_mixed_quantities(charges, day, mixed):
    """Enrich only unambiguous one-to-one matches. Daily totals remain authoritative."""
    from decimal import Decimal
    from api.services.common import money
    targets = defaultdict(list)
    for fee in charges:
        if fee["kind"] == "POSTING" and len(fee["skus"]) == 1 and (fee["number"], fee["skus"][0]) in mixed:
            targets[fee["number"]].append(fee)
    for number, fees in targets.items():
        raw = feed.fetch("/v1/finance/accrual/postings", {"posting_numbers":[number]})
        details = defaultdict(list)
        for group in raw["posting_accruals"]:
            if group.get("posting_number") != number:
                continue
            for r in group["accruals"]:
                accrued = r.get("accrued") or {}
                if str(r.get("accrual_date"))[:10] != str(day) or accrued.get("amount") is None:
                    continue
                amount = Decimal(str(accrued["amount"]))
                signed = money(abs(amount).normalize()) * (-1 if amount < 0 else 1)
                key = (str(r.get("sku")), str(r.get("type_id")), accrued.get("currency"), signed)
                details[key].append(r.get("quantity"))
        def signature(f):
            return (f["skus"][0], str(f["type"]), f["currency"], f["minor"])
        counts = Counter(map(signature, fees))
        by_type = Counter(signature(f)[:3] for f in fees)
        for fee in fees:
            key = signature(fee)
            quantities = details[key]
            # A daily total can cover several actual item rows. Preserve the
            # reported amounts (and duplicates) only after exact reconciliation.
            if fee["type"] is not None and by_type[key[:3]] == 1:
                units = [(k[3], q) for k, values in details.items() if k[:3] == key[:3] for q in values]
                if len(units) > 1 and all(q == 1 for _, q in units) and sum(v for v, _ in units) == fee["minor"]:
                    fee["detail_amounts"] = [v for v, _ in units]
                    continue
            if fee["type"] is not None and counts[key] == 1 and len(quantities) == 1 and isinstance(quantities[0], int):
                fee["quantity"] = quantities[0]
    individual = []
    for fee in charges:
        amounts = fee.pop("detail_amounts", None)
        if amounts is None:
            individual.append(fee)
        else:
            individual.extend({**fee, "quantity":1, "minor":amount} for amount in amounts)
    charges[:] = individual


def gather(config, now, day, known):
    start = min(stamp(v["as_of"]) for v in config["opening"].values())
    postings = {p["number"]:p for p in feed.postings(start, now)}
    returns = list(feed.returns_since(start, now))
    try:
        charges = feed.daily(day)
    except Exception:
        charges = None
    originals = [(r["number"], r["scheme"]) for r in returns if r["offer"] in config["offers"]]
    originals.extend((r["number"], str(r["scheme"]).lower()) for r in (charges or []) if r["kind"] == "POSTING")
    for number, scheme in dict.fromkeys(originals):
        if not re.fullmatch(r"[0-9]+-[0-9]+-[0-9]+", str(number)) or number in postings or number in known:
            continue
        if scheme not in ("fbs", "fbo"):
            continue
        path = "/v3/posting/fbs/get" if scheme == "fbs" else "/v2/posting/fbo/get"
        try:
            raw = feed.fetch(path, {"posting_number": number})["result"]
        except Exception:
            # Missing originals remain on review; available orders still import.
            continue
        ordered = raw.get("created_at") or raw.get("in_process_at")
        if raw.get("posting_number") == number and ordered:
            postings[number] = {"number":number, "order_number":raw.get("order_number"),
                                      "date":ordered, "scheme":scheme,
                                      "status":raw["status"], "items":[feed.posting_item(i) for i in raw["products"]]}
    multiple = {(p["number"], str(i["sku"])) for p in postings.values() for i in p["items"]
                if i.get("offer_id") in config["offers"] and int(i["quantity"]) > 1}
    if charges is not None:
        try:
            confirm_mixed_quantities(charges, day, multiple)
        except Exception:
            charges = None
    events = [(stamp(p["date"]), 0, p["number"], p) for p in postings.values()]
    events.extend((stamp(r["date"]), 1, r["id"], r) for r in returns)
    return sorted(events, key=lambda x:x[:3]), charges


def refresh_buyouts(first, today, now, previous):
    """Fetch at most one due calendar month per tick, newest missing first."""
    state = dict(previous)
    if any(v.get("throttled") and stamp(v["next"]) > now for v in state.values()):
        return state, None
    month = today.replace(day=1)
    due = []
    while month >= first.replace(day=1):
        key = month.isoformat()
        retry = state.get(key, {}).get("next")
        if not retry or stamp(retry) <= now:
            due.append((month, key))
        month = (month - timedelta(days=1)).replace(day=1)
    if not due:
        return state, None
    month, key = min(due, key=lambda pair: state.get(pair[1], {}).get("next", ""))
    end = min(today, (month + timedelta(days=32)).replace(day=1) - timedelta(days=1))
    try:
        items = feed.buyouts(max(first, month), end)
    except Exception as exc:
        delay = 300
        throttled = isinstance(exc, HTTPException) and exc.status_code == 429
        if throttled:
            retry = (exc.headers or {}).get("Retry-After", "")
            if str(retry).isdigit():
                delay = max(delay, int(retry))
        state[key] = {"next":(now + timedelta(seconds=delay)).isoformat(),
                      "error":True, "throttled":throttled}
        logging.getLogger(__name__).warning("Ozon buyout report %s failed (%s)", key, type(exc).__name__)
        return state, None
    interval = timedelta(hours=6) if (today - end).days < 31 else timedelta(days=7)
    state[key] = {"next":(now + interval).isoformat()}
    return state, (key, {"through":str(end), "items":items})


def sync():
    client = ledger.client_id()
    if not client or not gate.acquire(blocking=False):
        return
    try:
        with Session() as db:
            control = ledger.record(db, client, "control", "start")
            if not control:
                return
            config = control.data
            known = {p.ref for p in rows(db, OzonRecord, client=client, kind="posting")}
            state = ledger.record(db, client, "control", "progress")
            progress = state.data if state else {}
            bought_numbers = {o.external_order_id.split("/")[1] for o in rows(db, Order, sync_source="ozon", internal_status="BOUGHT")
                              if o.external_order_id and o.external_order_id.startswith(client + "/")}
            tax_backfill = sorted(s.ref for s in rows(db, OzonRecord, client=client, kind="day")
                if s.data.get("tax_schema_version") != 1 and any(
                    f.get("number") in bought_numbers and f.get("kind") == "POSTING" for f in s.data.get("charges", [])))
        now = stamp()
        tz = ZoneInfo("Europe/Moscow")
        first = min(stamp(v["as_of"]).astimezone(tz).date() for v in config["opening"].values())
        today = now.astimezone(tz).date()
        # Catch up one day per tick, then re-read today and rotate through older
        # days so that Ozon's corrections replace the original full-day snapshot.
        day = min(date.fromisoformat(progress.get("next", str(first))), today)
        if tax_backfill:
            day = min(date.fromisoformat(tax_backfill[0]), today)
        events, charges = gather(config, now, day, known)
        buyout_state, report = refresh_buyouts(first, today, now, progress.get("buyouts", {}))
        with Session.begin() as db:
            lock(db)
            current = ledger.record(db, client, "control", "progress")
            if (current.data if current else {}) != progress or ledger.record(db, client, "control", "start").data != config:
                return
            user = get(db, User, config["actor"])
            issues = []
            blocked = set()
            decisions = {d.ref:d.data for d in rows(db, OzonRecord,client=client,kind="decision")}
            for _,kind,ref,event in events:
                if kind:
                    ledger.save(db,client,"event_return",ref,event)
            events = [(stamp(decisions[ref]["date"]), kind, ref, {**event, **decisions[ref], "final":True})
                      if kind and ref in decisions else (t,kind,ref,event) for t,kind,ref,event in events]
            events.sort(key=lambda x:(x[0] or now, x[1], x[2]))
            for _, kind, ref, event in events:
                if kind == 0:
                    ledger.save(db, client, "event_post", ref, event)
                pids = ({config["offers"].get(i["offer_id"]) for i in event["items"]}
                        if kind == 0 else {config["offers"].get(event["offer"])}) - {None}
                if not pids and kind:
                    continue
                if kind and event.get("final") is False:
                    # Ozon can publish warehouse receipt late. Hold later FBO
                    # allocations for this model until the actual date is known.
                    if event.get("pickup_status") != "MovingToSeller":
                        for pid in pids:
                            blocked.add((pid, "fbo"))
                    issues.append({"ref":ref,"number":event["number"], "return":True,
                                   "message":"Возврат в пути. Ожидаем подтверждения приема от Ozon"})
                    continue
                dest = event.get("destination")
                if not kind and event["status"] == "cancelled" and event.get("after_ship") is None:
                    decision = ledger.record(db, client, "cancel_choice", ref)
                    if decision:
                        event = {**event, **decision.data}
                lane = event["scheme"] if kind == 0 else dest
                # Confirmed receipts restore their own original allocations.
                # A different unresolved order cannot invalidate that receipt.
                if not kind and any((pid, lane) in blocked for pid in pids):
                    issues.append({"ref":ref, "message":"Ожидает разбора более ранней операции"})
                    continue
                try:
                    with db.begin_nested():
                        if kind == 0:
                            ledger.apply_post(db, user, client, config, event)
                        else:
                            ledger.apply_return(db, user, client, config, event)
                except ValueError as error:
                    issues.append({"ref":ref, "return":bool(kind), "message":str(error),
                                   "cancel":not kind and event["status"] == "cancelled" and event.get("after_ship") is None,
                                   "status": event.get("label"), "number": event.get("number")})
                    for pid in pids:
                        # An unresolved Ozon return can affect resale from FBO.
                        # It has not replenished the seller's available stock,
                        # so FBS orders may consume the existing own stock.
                        for loc in ([lane] if lane else ["fbo"]):
                            blocked.add((pid, loc))
            if charges is not None:
                ledger.save(db, client, "day", day.isoformat(), {"charges": charges, "tax_schema_version":1})
            if report:
                ledger.save(db, client, "buyout_month", *report)
            # Reconcile complete day snapshots with persistent posting allocations.
            net = defaultdict(int)
            sale_evidence = defaultdict(bool)
            excluded = 0
            pending = []
            general = []
            by_order = defaultdict(set)
            for event in rows(db, OzonRecord, client=client, kind="event_post"):
                if event.data.get("order_number"):
                    by_order[event.data["order_number"]].add(event.ref)
            # Include previously seen splits even if the latest API page omitted them.
            for post in rows(db, OzonRecord, client=client, kind="posting"):
                parent = post.ref.rpartition("-")[0]
                if parent in by_order:
                    by_order[parent].add(post.ref)
            unique_postings = {number:next(iter(refs)) for number,refs in by_order.items() if len(refs)==1}
            for snapshot in rows(db, OzonRecord, client=client, kind="day"):
                fees = []
                cutoff = max(stamp(v["as_of"]) for v in config["opening"].values())
                day_start = stamp(snapshot.ref).replace(tzinfo=tz)
                for fee in snapshot.data["charges"]:
                    if ledger.general_charge(fee) and day_start >= cutoff:
                        general.append({**fee,"date":snapshot.ref})
                    else:
                        fees.append(fee)
                allocations, old, unresolved = ledger.distribute(db, client, fees, snapshot.ref, unique_postings, sale_evidence)
                for oid, amount in allocations.items():
                    net[str(oid)] += amount
                excluded += old
                pending.extend({**r, "date":snapshot.ref} for r in unresolved)
            incomplete = ledger.incomplete_orders(db, client, pending)
            extra = ledger.marketplace_buyouts(db, client, sale_evidence, incomplete, issues)
            for oid, amount in extra.items():
                net[oid] += amount
                sale_evidence[int(oid)] = True
            ledger.save(db, client, "control", "buyout_net", extra)
            for oid in incomplete:
                net.pop(str(oid), None)
            ledger.save(db, client, "control", "net", dict(net))
            ledger.save(db, client, "control", "expenses_only", {
                str(oid): True for oid, sale in sale_evidence.items()
                if not sale and net.get(str(oid), 0) < 0})
            ledger.save(db, client, "control", "general", {"items":general})
            next_day = day + timedelta(days=1)
            sweep = date.fromisoformat(progress.get("sweep", str(first)))
            if day == today:
                next_day = min(sweep, today)
                sweep = first if sweep >= today-timedelta(days=1) else sweep+timedelta(days=1)
            elif progress.get("live"):
                next_day = today
            if charges is None:
                next_day = day
                sweep = date.fromisoformat(progress.get("sweep", str(first)))
            finance_error = "Финансовый отчет Ozon недоступен. Заказы обработаны, начисления будут загружены повторно." if charges is None else None
            if any(value.get("error") for value in buyout_state.values()):
                finance_error = ((finance_error or "") + " Отчет о выкупах Ozon недоступен. Повторим автоматически.").strip()
            ledger.save(db, client, "control", "progress", {
                "buyouts":buyout_state,
                "next":str(next_day), "sweep":str(sweep), "live":progress.get("live") or day == today,
                "at":now.isoformat(), "issues":issues, "excluded":excluded, "pending":pending,
                "finance_error":finance_error,"general":general})
            for process in ("orders", "finance"):
                status = get(db, Integration, ("ozon", process))
                status.status = "ERROR" if process == "finance" and finance_error else "CONNECTED"
                if process == "orders" or not finance_error:
                    status.last_synced_at = now
                status.error = finance_error if process == "finance" else None
    except Exception as exc:
        logging.getLogger(__name__).warning("Ozon sync failed (%s)", type(exc).__name__)
        with Session.begin() as db:
            lock(db)
            state = get(db, Integration, ("ozon", "orders"))
            state.status = "ERROR"
            state.error = exc.detail if isinstance(exc, HTTPException) else "Ошибка синхронизации Ozon: " + type(exc).__name__
    finally:
        gate.release()


async def worker():
    while True:
        try:
            await asyncio.to_thread(sync)
        except Exception:
            logging.getLogger(__name__).exception("Ozon worker failed")
        await asyncio.sleep(300)

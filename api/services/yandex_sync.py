"""Restart-safe polling and independent report generation/download phases."""
import asyncio
import logging
from collections import defaultdict
from datetime import timedelta, date
from threading import Lock
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from api.adapters import yandex_feed as feed, yandex_reports as reports
from api.db.models import YandexRecord, User, Integration
from api.db.session import Session, lock
from . import ozon_accounting as ledger
from .common import rows, get, stamp, fail

gate = Lock()
TZ = ZoneInfo("Europe/Moscow")
points_gate = Lock()


def points_tick(business, month):
    if not points_gate.acquire(blocking=False):
        raise HTTPException(409,"Отчет баллов уже проверяется")
    try:
        client=f"yandex-business/{business}"
        with Session() as db:
            saved=ledger.record(db,client,"points_job",month)
            job=saved.data if saved else None
            previous = ledger.record(db,client,"points",month)
            if previous and previous.data.get("at") and stamp()-stamp(previous.data["at"]) < timedelta(hours=6):
                return {"waiting":False, **previous.data}
        if not job or stamp()-stamp(job["at"]) > timedelta(hours=6):
            job={"id":reports.generate_points(business,month),"at":stamp().isoformat()}
            with Session.begin() as db:
                lock(db)
                ledger.save(db,client,"points_job",month,job)
            return {"waiting":True}
        try:
            raw=reports.collect(job["id"],"netting_bonuses")
        except reports.FailedReport:
            with Session.begin() as db:
                lock(db)
                failed = ledger.record(db,client,"points_job",month)
                if failed and failed.data == job:
                    db.delete(failed)
            raise
        if raw is None:
            return {"waiting":True}
        result={"month":month,"at":stamp().isoformat(),**reports.points_summary(raw)}
        with Session.begin() as db:
            lock(db)
            ledger.save(db,client,"points",month,result)
        return {"waiting":False,**result}
    finally:
        points_gate.release()


def gather(config, since, until, known, financial_numbers=()):
    # Window by update date catches late changes to older orders too.
    raw = list(feed.postings(config["campaign"], {"updateFrom":since,"updateTo":until}))
    returns = list(feed.returns(config["campaign"],since,until))
    found = {str(r["id"]):r for r in raw if not r.get("fake")}
    missing = ({r["number"] for r in returns} | set(financial_numbers)) - set(found) - known
    missing_ids = sorted({int(number) for number in missing})
    for offset in range(0,len(missing_ids),50):
        batch = missing_ids[offset:offset+50]
        for r in feed.postings(config["campaign"],{"orders":batch}):
            if int(r["id"]) in batch and not r.get("fake"):
                found[str(r["id"])] = r
    # Statistics expose only a calendar date; get exact order creation timestamps.
    exact = {}
    windows = defaultdict(list)
    for number, order in found.items():
        created = date.fromisoformat(order["creationDate"][:10])
        windows[created.toordinal() // 28].append((int(number), created))
    for entries in windows.values():
        # Without explicit dates this endpoint silently excludes orders older
        # than 30 days, even when their IDs are explicitly requested.
        dates = {"creationDateFrom":str(min(d for _, d in entries)),
                 "creationDateTo":str(max(d for _, d in entries)+timedelta(days=1))}
        ids = [number for number, _ in entries]
        for offset in range(0,len(ids),50):
            for r in feed.pages("POST",f"/v1/businesses/{config['business']}/orders","orders",{"limit":50},
                    {"campaignIds":[config["campaign"]],"orderIds":ids[offset:offset+50],
                     "dates":dates,"fake":False}):
                if r["campaignId"] == config["campaign"]:
                    exact[str(r["orderId"])] = r["creationDate"]
    posts, errors = [], []
    for number,r in found.items():
        try:
            if number not in exact:
                fail("Яндекс не вернул точное время заказа")
            p = feed.post({**r,"creationDate":exact[number]}, config["model"])
            posts.append(p)
        except (ValueError,KeyError,TypeError) as e:
            errors.append({"ref":number,"message":str(e) if isinstance(e,ValueError) else "Не распознан заказ Яндекса",
                           "offers":[i.get("shopSku") for i in r.get("items",[])]})
    return posts,returns,errors


def reconcile(db, client, config):
    net, pending, excluded = defaultdict(int), [], 0
    incomplete = set()
    for row in rows(db,YandexRecord,client=client,kind="transaction"):
        raw = row.data
        try:
            fee = {**reports.charge(raw),"ref":row.ref}
        except (ValueError,KeyError,TypeError):
            post = ledger.record(db,client,"posting",str(raw.get("orderId") or ""))
            if post:
                incomplete.update(i for line in post.data["lines"].values() for i in line["ids"])
            pending.append({"ref":row.ref,"number":str(raw.get("orderId") or ""),"label":raw.get("transactionSource"),
                            "message":"Не распознаны тип или сумма транзакции","minor":None})
            continue
        choice = ledger.record(db,client,"fee_choice",row.ref)
        post = ledger.record(db,client,"posting",fee["number"])
        target = ledger.fee_target(fee,post.data["lines"] if post else {})
        # A financial row is a total for order + SKU, not a unit price.
        # Allocate its signed total once; never multiply by report count.
        if target is None and post and len(fee["skus"]) == 1 and not choice:
            line = post.data["lines"].get(fee["skus"][0])
            if line and line["ids"] and line["qty"] > 1:
                from .common import split
                ids = line["ids"]
                old = line["old"]
                # Refunds belong to returned new units first, matching stock policy.
                return_related = (
                    fee["kind"].lower() in ("возврат", "возврат списания")
                    or "возврат" in str(raw.get("offerOrServiceName") or "").lower()
                )
                if return_related:
                    from api.db.models import Order
                    ids = [oid for oid in ids if db.get(Order, oid).internal_status == "RETURNED"]
                    old = line.get("returned_old", 0)
                if ids or old:
                    portions = split(abs(fee["minor"]), [1]*len(ids)+([old] if old else []))
                    sign = -1 if fee["minor"] < 0 else 1
                    for oid, portion in zip(ids, portions):
                        net[str(oid)] += sign*portion
                    if old:
                        excluded += sign*portions[-1]
                    continue
        if choice and choice.data["minor"] == fee["minor"]:
            target = choice.data["target"]
        if target == "outside":
            excluded += fee["minor"]
        elif isinstance(target,int):
            net[str(target)] += fee["minor"]
        else:
            if post:
                incomplete.update(i for line in post.data["lines"].values() for i in line["ids"])
            pending.append({**fee,"message":"Нет однозначной связи с одной учетной единицей"})
    # A partial sum must not masquerade as the confirmed result of a sale.
    for oid in incomplete:
        net.pop(str(oid),None)
    ledger.save(db,client,"control","net",dict(net))
    return excluded,pending


def tick(client, allow_generation=True):
    with Session() as db:
        active = ledger.record(db,client,"control","start")
        if not active:
            return
        config = active.data
        progress = ledger.record(db,client,"control","progress")
        progress = progress.data if progress else {}
        job = ledger.record(db,client,"control","report")
        job = job.data if job else None
        known = {r.ref for r in rows(db,YandexRecord,client=client,kind="event_post")}
    now = stamp()
    today = now.astimezone(TZ).date()
    first = min(stamp(v["as_of"]).astimezone(TZ).date() for v in config["opening"].values())
    since = date.fromisoformat(progress.get("cursor",str(first)))
    until = min(since+timedelta(days=27),today)
    charges = None
    finance_error = None
    try:
        if job:
            if job.get("at") and now-stamp(job["at"]) > timedelta(hours=6):
                raise reports.FailedReport("Истекло время формирования отчёта Яндекса")
            charges = reports.collect(job["id"])
            if charges is None and not job.get("at"):
                job = {**job,"at":now.isoformat()}
        elif allow_generation:
            report_start = date.fromisoformat(progress.get("report_cursor",str(first)))
            report_end = min(report_start+timedelta(days=27),today)
            job = {"id":reports.generate(config,str(report_start),str(report_end)),
                   "from":str(report_start),"to":str(report_end),"at":now.isoformat()}
        else:
            finance_error = progress.get("finance_error")
        if charges is not None:
            settlements = reports.settlements(charges)
            charges = reports.identify([r for r in charges
                if job["from"] <= reports.transaction_day(r) <= job["to"]])
            seen = {}
            for r in charges:
                ref = str(r.get("transactionId") or "")
                if not ref or (ref in seen and seen[ref] != r):
                    fail("Неоднозначный ID финансовой операции")
                seen[ref] = r
    except reports.FailedReport as e:
        job = None
        finance_error = str(e)
    except Exception as e:
        charges = None
        finance_error = str(e.detail) if isinstance(e,HTTPException) else str(e) if isinstance(e,ValueError) else "Не удалось обработать финансовый отчет Яндекса"
    numbers = {str(r["orderId"]) for r in (charges or []) if r.get("orderId") and str(r["orderId"]).isdigit()}
    posts,returns,errors = gather(config,str(since),str(until),known,numbers)
    if progress.get("caught_up") and until < today-timedelta(days=1):
        live_posts,live_returns,live_errors = gather(config,str(today-timedelta(days=1)),str(today),known)
        posts = list({p["number"]:p for p in posts+live_posts}.values())
        returns = list({r["id"]:r for r in returns+live_returns}.values())
        errors = list({e["ref"]:e for e in errors+live_errors}.values())
    with Session.begin() as db:
        lock(db)
        current = ledger.record(db,client,"control","progress")
        active = ledger.record(db,client,"control","start")
        if not active or active.data != config or (current.data if current else {}) != progress:
            return
        user = get(db,User,config["actor"])
        for p in posts:
            ledger.save(db,client,"event_post",p["number"],p)
            previous_error = ledger.record(db,client,"event_error",p["number"])
            if previous_error:
                db.delete(previous_error)
        for r in returns:
            ledger.save(db,client,"event_return",r["id"],r)
        for e in errors:
            ledger.save(db,client,"event_error",e["ref"],e)
        db.flush()
        issues = [r.data for r in rows(db,YandexRecord,client=client,kind="event_error")]
        blocked = {config["offers"].get(o) for e in issues for o in e.get("offers",[])} - {None}
        events = [(stamp(r.data["date"]),0,r.ref,r.data) for r in rows(db,YandexRecord,client=client,kind="event_post")]
        for r in rows(db,YandexRecord,client=client,kind="event_return"):
            decision = ledger.record(db,client,"decision",r.ref)
            event = {**r.data,**decision.data,"final":True} if decision else r.data
            events.append((stamp(event["date"]),1,r.ref,event))
        for _,kind,ref,event in sorted(events,key=lambda e:e[:3]):
            pids = ({config["offers"].get(i["offer_id"]) for i in event["items"]} if not kind else
                    {config["offers"].get(event["offer"])}) - {None}
            if kind and not pids:
                continue
            if kind and ledger.record(db,client,"returned",ref):
                continue
            if kind and not event["final"] and config.get("model") == "FBS":
                issues.append({"ref":ref,"number":event.get("number"),"return":True,
                               "message":"Возврат ожидает фактического приема и проверки продавцом"})
                continue
            if pids & blocked:
                issues.append({"ref":ref,"message":"Ожидает сверки более ранней операции"})
                continue
            try:
                with db.begin_nested():
                    if kind:
                        if not event["final"]:
                            fail("Возврат ожидает подтверждения места приема и пригодности")
                        ledger.apply_return(db,user,client,config,event)
                    else:
                        ledger.apply_post(db,user,client,config,event)
            except ValueError as e:
                blocked.update(pids)
                issues.append({"ref":ref,"number":event.get("number"),"return":bool(kind),"message":str(e)})
        report_cursor = progress.get("report_cursor",str(first))
        if charges is not None:
            ledger.save(db,client,"settlements",job["from"],
                        {"to":job["to"],"items":settlements})
            # Payment reports overlap by payout date. Own operations strictly by
            # transaction date and replace the full window, including deletions.
            for old_row in rows(db,YandexRecord,client=client,kind="transaction"):
                if job["from"] <= reports.transaction_day(old_row.data) <= job["to"]:
                    db.delete(old_row)
            db.flush()
            for ref,r in seen.items():
                ledger.save(db,client,"transaction",ref,r)
            end = date.fromisoformat(job["to"])
            report_cursor = str(first if end >= today else end+timedelta(days=1))
            old = ledger.record(db,client,"control","report")
            if old:
                db.delete(old)
        elif job:
            ledger.save(db,client,"control","report",job)
        elif finance_error:
            failed = ledger.record(db,client,"control","report")
            if failed:
                db.delete(failed)
        db.flush()
        excluded,pending = reconcile(db,client,config)
        # Catch up, then revisit the full history in bounded windows, including late corrections.
        cursor = first if until >= today else until+timedelta(days=1)
        ledger.save(db,client,"control","progress",{"at":now.isoformat(),"cursor":str(cursor),
            "caught_up":progress.get("caught_up") or until >= today,
            "report_cursor":report_cursor,"issues":issues,"pending":pending,"excluded":excluded,
            "last_request_at":now.isoformat() if allow_generation else progress.get("last_request_at"),
            "last_report_at":now.isoformat() if charges is not None else progress.get("last_report_at"),
            "report_waiting":charges is None,"finance_error":finance_error,"error":None})
        for process in ("orders","finance"):
            state = get(db,Integration,("yandex",process))
            state.status = "ERROR" if process == "finance" and finance_error else "CONNECTED"
            if process == "orders" or charges is not None:
                state.last_synced_at = now
            state.error = finance_error if process == "finance" else None


def sync():
    if not gate.acquire(blocking=False):
        return
    try:
        with Session() as db:
            clients = [r.client for r in rows(db,YandexRecord,kind="control",ref="start")]
            waiting = []
            for client in clients:
                if not ledger.record(db,client,"control","report"):
                    progress = ledger.record(db,client,"control","progress")
                    last = progress.data.get("last_request_at") if progress else None
                    waiting.append((last or "", client))
        # Rotate among shops. A failed shop must not starve other campaigns.
        selected = min(waiting)[1] if waiting else None
        now = stamp().astimezone(TZ)
        month = (now.date().replace(day=1)-timedelta(days=1) if now.minute//5%2 else now.date()).strftime('%Y-%m')
        # Reserve a separate slot for monthly statements on multi-shop businesses.
        with Session() as db:
            businesses=sorted({r.data['business'] for r in rows(db,YandexRecord,kind='control',ref='start')})
            due = []
            for business in businesses:
                scope = f"yandex-business/{business}"
                last = ledger.record(db,scope,"points",month)
                job = ledger.record(db,scope,"points_job",month)
                if last and last.data.get("at") and now-stamp(last.data["at"]) < timedelta(hours=6):
                    continue
                polling = job and now-stamp(job.data["at"]) <= timedelta(hours=6)
                if polling or selected is None or (len(clients)>1 and now.minute<10):
                    due.append(business)
                    if not polling:
                        selected = None
                        break
        errors = {}
        order_errors = {}
        for client in clients:
            try:
                tick(client, allow_generation=client == selected)
                with Session() as db:
                    progress = ledger.record(db,client,"control","progress")
                    if progress and progress.data.get("finance_error"):
                        errors[client] = progress.data["finance_error"]
            except Exception as e:
                logging.getLogger(__name__).warning("Yandex sync failed (%s)",type(e).__name__)
                message = e.detail if isinstance(e,HTTPException) else str(e) if isinstance(e,ValueError) else "Ошибка обработки ответа Яндекса"
                order_errors[client] = message
                with Session.begin() as db:
                    lock(db)
                    previous = ledger.record(db,client,"control","progress")
                    ledger.save(db,client,"control","progress",{**(previous.data if previous else {}),"error":message})
                    state = get(db,Integration,("yandex","orders"))
                    state.status,state.error = "ERROR",message
        # One business report per pass, shared across shops. It is a separate
        # statement: never feed monthly point rows into order proceeds again.
        for process, failures in (("orders",order_errors), ("finance",{**order_errors, **errors})):
            if not failures:
                continue
            with Session.begin() as db:
                lock(db)
                state = get(db,Integration,("yandex",process))
                state.status = "ERROR"
                state.error = " · ".join(f"{client}: {message}" for client,message in failures.items())
        for business in due:
            try:
                points_tick(business,month)
            except Exception:
                logging.getLogger(__name__).warning('Yandex monthly points report pending or unavailable')
    finally:
        gate.release()


async def worker():
    while True:
        try:
            await asyncio.to_thread(sync)
        except Exception:
            logging.getLogger(__name__).warning("Yandex worker failed")
        await asyncio.sleep(300)

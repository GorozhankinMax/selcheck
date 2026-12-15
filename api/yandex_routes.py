from datetime import date, timedelta
from fastapi import APIRouter, Request, HTTPException, BackgroundTasks
from pydantic import BaseModel, Field
from api import auth
from api.db.session import Session, lock
from api.db.models import YandexRecord, YandexLink, Product, Order, OzonRecord
from api.services.common import rows, get, stamp, serialize
from api.services import yandex_accounting as ledger, yandex_sync
from api.adapters import yandex_feed as feed, yandex_reports as reports

router = APIRouter(prefix="/api/integrations/yandex")


def admin(request, db):
    if auth.current(request, db).role != "admin":
        raise HTTPException(403,"Нужны права администратора")


@router.post("/shops/refresh")
def refresh_shops(request: Request):
    with Session() as db:
        admin(request, db)
    # Read every page before writing anything. Discovery never starts accounting.
    available = [{"campaign":r["id"], "business":r["business"]["id"],
                  "model":r["placementType"], "name":r.get("domain") or str(r["id"])}
                 for r in feed.pages("GET", "/v2/campaigns", "campaigns")
                 if r.get("placementType") in ("FBS", "FBY")]
    with Session.begin() as db:
        lock(db)
        for config in available:
            client = ledger.client_id(config["campaign"])
            if not ledger.record(db, client, "control", "config"):
                ledger.save(db, client, "control", "config", config)
    return {"ok": True, "count": len(available)}


@router.get("/accounting")
def status(request: Request):
    with Session() as db:
        admin(request,db)
        from api.services.old_stock import snapshot
        from api.services.marketplace_status import recent_orders
        shared = snapshot(db)
        result = []
        for r in rows(db,YandexRecord,kind="control",ref="config"):
            def data(kind,ref):
                v = ledger.record(db,r.client,kind,ref)
                return v.data if v else None
            links = rows(db,YandexLink,business_id=r.data["business"])
            products = [{"id":pid,"name":get(db,Product,pid).name,"opening":data("opening",pid),
                         "stock":data("stock",pid), "shared_own":shared.get(str(pid))} for pid in sorted({l.product_id for l in links})]
            result.append({**r.data,"active":bool(data("control","start")),"products":products,
                "recent_orders":recent_orders(db,r.client), "progress":data("control","progress"),"checked":data("control","checked"),
                "preview":data("control","preview"),"report":data("control","preview_report"),
                "points_reports":list({p.ref:p.data for cls in (OzonRecord,YandexRecord)
                    for p in rows(db,cls,client=f"yandex-business/{r.data['business']}",kind="points")}.values()),
                "orders":[{"id":o.id,"external":o.external_order_id} for o in rows(db,Order,sync_source="yandex")
                          if o.external_order_id.startswith(r.client+"/")]})
        return {"shops":result,"busy":yandex_sync.gate.locked()}


class PointsCheck(BaseModel):
    campaign: int = Field(gt=0)
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


@router.post("/points")
def points(body: PointsCheck, request: Request):
    with Session() as db:
        admin(request,db)
        config=get(db,YandexRecord,(ledger.client_id(body.campaign),"control","config")).data
    if body.month > date.today().strftime("%Y-%m"):
        raise HTTPException(422,"Месяц не может быть в будущем")
    return yandex_sync.points_tick(config["business"],body.month)


class Check(BaseModel):
    campaign: int = Field(gt=0)
    number: int | None = Field(default=None,gt=0)
    start: date
    end: date


@router.post("/check")
def check(body: Check, request: Request):
    client = ledger.client_id(body.campaign)
    with Session() as db:
        admin(request,db)
        config = get(db,YandexRecord,(client,"control","config")).data
        saved = ledger.record(db,client,"control","preview_report")
        job = saved.data if saved else None
    if body.start>body.end or (body.end-body.start).days>27 or body.end>date.today():
        raise HTTPException(422,"Период проверки: до 28 дней, не в будущем")
    try:
        if job and (job["from"],job["to"],job.get("number")) == (str(body.start),str(body.end),body.number):
            try:
                report_rows = reports.collect(job["id"])
            except reports.FailedReport:
                with Session.begin() as db:
                    lock(db)
                    failed = ledger.record(db,client,"control","preview_report")
                    if failed and failed.data == job:
                        db.delete(failed)
                raise
        else:
            if job and stamp()-stamp(job["at"]) < timedelta(minutes=2):
                raise HTTPException(429,"Новый отчет можно заказать через 2 минуты")
            order_body = {"orders":[body.number]} if body.number else {"dateFrom":str(body.start),"dateTo":str(body.end)}
            orders = list(feed.postings(body.campaign,order_body))
            returns = list(feed.returns(body.campaign,str(body.start),str(body.end)))
            # Retain only summary and accounting information.
            preview = {"orders":[{"number":str(o["id"]),"status":o["status"],
                "items":[{"offer":i["shopSku"],"quantity":i["count"]} for i in o["items"]]}
                for o in orders if not o.get("fake")],"returns":returns}
            job = {"id":reports.generate(config,str(body.start),str(body.end)),"from":str(body.start),
                   "to":str(body.end),"number":body.number,"at":stamp().isoformat()}
            with Session.begin() as db:
                lock(db)
                ledger.save(db,client,"control","preview",preview)
                ledger.save(db,client,"control","preview_report",job)
            return {"waiting":True}
        if report_rows is None:
            return {"waiting":True}
        selected = reports.identify([r for r in report_rows
            if body.number is None or str(r.get("orderId")) == str(body.number)])
        shown = []
        for r in selected:
            try:
                shown.append(reports.charge(r))
            except (ValueError,KeyError,TypeError) as error:
                shown.append({"number":str(r.get("orderId") or ""),"minor":None,
                              "label":r.get("transactionSource"),"message":str(error),
                              "date":r.get("transactionDate"),"transaction_id":r.get("transactionId")})
        with Session.begin() as db:
            lock(db)
            previous = ledger.record(db,client,"control","preview")
            ledger.save(db,client,"control","preview",{**(previous.data if previous else {}),
                "charges":shown,"financial_summary":reports.summary(shown),
                "settlements":reports.settlements(report_rows)})
            # Successful retrieval is not proof of numerical reconciliation.
            ledger.save(db,client,"control","checked",{"at":stamp().isoformat(),"rows":len(report_rows),
                        "recognized":bool(shown) and all(r.get("minor") is not None for r in shown)})
        return {"waiting":False,"charges":shown}
    except ValueError as e:
        raise HTTPException(422,str(e))


@router.post("/sync")
def sync(request: Request, tasks: BackgroundTasks):
    with Session() as db:
        admin(request,db)
    tasks.add_task(yandex_sync.sync)
    return {"queued":True}

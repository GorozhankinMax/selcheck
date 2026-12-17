import os, json, hashlib, uuid, gzip
from starlette.concurrency import run_in_threadpool
from api.services.upload_size import compact
from pathlib import Path
from datetime import date as CalendarDate, datetime, timedelta
from fastapi import FastAPI, Request, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel, Field
from api.db.models import *
from api.db.session import Session, lock
from api.services import catalog, shipments, inventory, orders, finance, economics, ozon_accounting, ozon_sync, yandex_accounting, yandex_sync
from api.services.common import *
from api.adapters import mock
from api import auth
from api.services import old_stock
from api.services import return_inbox
from api.services import inspection
from api.services import labels, planning

import asyncio
from contextlib import asynccontextmanager, suppress


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(ozon_sync.worker())
    planning_task = asyncio.create_task(planning.worker())
    yandex_task = asyncio.create_task(yandex_sync.worker())
    try:
        yield
    finally:
        task.cancel()
        planning_task.cancel()
        with suppress(asyncio.CancelledError):
            await planning_task
        yandex_task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        with suppress(asyncio.CancelledError):
            await yandex_task


app = FastAPI(title="SelCheck", version="0.1.0", lifespan=lifespan)
from api.yandex_routes import router as yandex_router
app.include_router(yandex_router)


@app.get("/api/inspection/snapshot")
def inspection_snapshot(request: Request, start: str, end: str):
    inspection.authorize(request.headers.get("X-SelCheck-Inspection-Key"))
    try:
        if not start or not end:
            raise ValueError()
        a, b = stamp(start), stamp(end)
        if a >= b or b - a > timedelta(days=366):
            raise ValueError()
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(422, "Укажите период до 366 дней в ISO 8601")
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse
    with Session() as db:
        result = inspection.snapshot(db, a, b)
        return JSONResponse(jsonable_encoder(result), headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


COMMANDS = {
    "marketplace.return.receive": return_inbox.receive,
    "legacy.stock.set": old_stock.set_quantity,
    "product.save": catalog.product,
    "settings.save": catalog.settings,
    "ozon.opening.save": catalog.ozon_opening,
    "ozon.start": ozon_accounting.start,
    "ozon.return.resolve": ozon_accounting.resolve_return,
    "ozon.fee.resolve": ozon_accounting.resolve_fee,
    "ozon.cancel.resolve": ozon_accounting.resolve_cancel,
    "yandex.configure": yandex_accounting.configure,
    "yandex.opening.save": yandex_accounting.opening,
    "yandex.start": yandex_accounting.start,
    "yandex.resolve": yandex_accounting.resolve,
    "user.save": catalog.user_update,
    "shipment.create": shipments.create,
    "shipment.update": shipments.update,
    "shipment.document.rename": shipments.rename_document,
    "shipment.receive": shipments.receive,
    "shipment.costs": shipments.costs,
    "order.create": orders.create,
    "order.ship": orders.ship,
    "order.buy": orders.buy,
    "order.cancel": orders.cancel,
    "order.return": orders.return_order,
    "inventory.writeoff": inventory.writeoff,
    "inventory.count": inventory.inventory_count,
    "expense.create": finance.expense,
    "expense.void": finance.void_expense,
    "payout.create": finance.payout,
    "finance.transaction": finance.transaction,
    "finance.refund": finance.refund_cash,
    "finance.marketplace_receipt": finance.marketplace_receipt,
    "mock.order": mock.ingest,
    "mock.finance": mock.finance_event,
}


class Action(BaseModel):
    key: str = Field(min_length=16, max_length=128)
    action: str
    payload: dict


class Login(BaseModel):
    init_data: str = Field(max_length=16000)


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "SelCheck"}


@app.get("/api/auth/session")
def session_identity(request: Request):
    with Session() as db:
        return {"user": serialize(auth.current(request, db))}


@app.post("/api/auth/telegram")
def telegram(body: Login):
    if not os.getenv("BOT_TOKEN"):
        raise HTTPException(503, "Telegram-бот еще не настроен")
    try:
        identity = auth.verify_init_data(body.init_data, os.environ["BOT_TOKEN"])
    except (ValueError, KeyError, TypeError):
        raise HTTPException(401, "Недействительные данные Telegram")
    with Session() as db:
        user = db.scalar(
            select(User).where(User.telegram_id == identity["id"], User.active == True)
        )
        if not user:
            raise HTTPException(403, "Доступ только для добавленных пользователей")
        return {"token": auth.issue(user), "user": serialize(user)}


@app.post("/api/commands")
def command(body: Action, request: Request):
    if body.action not in COMMANDS:
        raise HTTPException(400, "Неизвестная операция")
    digest = hashlib.sha256(
        json.dumps(
            {"action": body.action, "payload": body.payload},
            sort_keys=True,
            ensure_ascii=False,
        ).encode()
    ).hexdigest()
    try:
        with Session.begin() as db:
            lock(db)
            user = auth.current(request, db)
            if (body.action in ["settings.save", "user.save", "legacy.stock.set", "marketplace.return.receive"] or body.action.startswith(("ozon.", "yandex."))) and user.role != "admin":
                raise HTTPException(403, "Нужны права администратора")
            old = db.get(Command, body.key)
            if old:
                if old.actor_id != user.id or old.request_hash != digest:
                    raise HTTPException(409, "Ключ операции уже использован")
                return old.result
            if body.action.startswith("mock.") and os.getenv("ENABLE_MOCK") != "true":
                raise HTTPException(403, "Mock-режим отключен на сервере")
            if body.action in ("order.buy", "order.cancel", "order.return", "order.ship", "finance.transaction", "payout.create"):
                ids = body.payload.get("ids", [body.payload.get("id")])
                if any(get(db, Order, oid).sync_source in ("ozon", "yandex") for oid in ids):
                    fail("Эту операцию обновляет API маркетплейса")
            result = COMMANDS[body.action](db, user, body.payload)
            db.add(
                Command(
                    key=body.key, actor_id=user.id, request_hash=digest, result=result
                )
            )
            db.flush()
            return result
    except IntegrityError:
        raise HTTPException(
            409, "Операция конфликтует с существующими данными. Обновите экран"
        )
    except (ValueError, KeyError, TypeError, ArithmeticError) as e:
        raise HTTPException(
            422, str(e) if isinstance(e, ValueError) else "Проверьте заполнение полей"
        )


@app.post("/api/shipments/quote")
def purchase_quote(body: dict, request: Request):
    from api.services.purchase import quote
    with Session() as db:
        auth.current(request, db)
    try:
        return quote(body)
    except (ValueError, KeyError, TypeError, ArithmeticError) as e:
        raise HTTPException(422, str(e) if isinstance(e, ValueError) else "Проверьте заполнение расчета")


@app.get("/api/integrations/ozon/preview")
def ozon_preview(request: Request):
    with Session() as db:
        user = auth.current(request, db)
        if user.role != "admin":
            raise HTTPException(403, "Проверка подключения доступна администратору")
    from api.adapters.ozon import catalog_preview
    return catalog_preview()


class FboSearch(BaseModel):
    since: datetime
    until: datetime
    offer_id: str = Field(min_length=1, max_length=500)
    cursor: str = Field(default="", max_length=4096)


@app.post("/api/integrations/ozon/fbo-search")
def search_fbo(body: FboSearch, request: Request):
    with Session() as db:
        if auth.current(request, db).role != "admin":
            raise HTTPException(403, "Диагностика доступна администратору")
    from api.adapters.ozon import fbo_candidates
    return fbo_candidates(body.since, body.until, body.offer_id, body.cursor)


@app.get("/api/integrations/yandex/preview")
def yandex_preview(request: Request, business_id: int | None = None, page_token: str = ""):
    with Session() as db:
        if auth.current(request, db).role != "admin":
            raise HTTPException(403, "Подключение доступно администратору")
    if (business_id is not None and business_id < 1) or len(page_token) > 4096:
        raise HTTPException(422, "Некорректный кабинет или страница")
    from api.adapters.yandex import preview
    return preview(business_id, page_token)


class OzonDiagnostic(BaseModel):
    kind: str = Field(pattern="^(fbs|fbo|returns|finance)$")
    number: str = Field(default="", max_length=100, pattern="^[0-9-]*$")
    last_id: int = Field(default=0, ge=0)


@app.post("/api/integrations/ozon/diagnostic")
def ozon_diagnostic(body: OzonDiagnostic, request: Request):
    with Session() as db:
        if auth.current(request, db).role != "admin":
            raise HTTPException(403, "Диагностика доступна администратору")
        posting = ozon_accounting.record(db, ozon_accounting.client_id(), "posting", body.number) if body.kind == "finance" else None
        origin = {sku: {"old": line["old"], "new": len(line["ids"]), "qty":line["qty"],
                        "product":get(db, Product, line["pid"]).name if line["pid"] else None}
                  for sku, line in posting.data["lines"].items()} if posting else {}
    from api.adapters.ozon import diagnose
    result = diagnose(body.kind, body.number, body.last_id)
    if body.kind == "finance":
        result["origin"] = origin
    return result


@app.get("/api/integrations/ozon/accounting")
def ozon_progress(request: Request):
    with Session() as db:
        if auth.current(request, db).role != "admin":
            raise HTTPException(403, "Нужны права администратора")
        client = ozon_accounting.client_id()
        active = ozon_accounting.record(db, client, "control", "start")
        progress = ozon_accounting.record(db, client, "control", "progress")
        from api.services.old_stock import snapshot
        from api.services.marketplace_status import recent_orders
        return {"recent_orders": recent_orders(db,client), "shared_own": snapshot(db), "active": bool(active), "progress": progress.data if progress else {},
                "stock": {s.ref:s.data for s in rows(db, OzonRecord, client=client, kind="stock")},
                "orders": [{"id":o.id, "label":o.external_order_id[len(client)+1:]}
                           for o in db.scalars(select(Order).filter_by(sync_source="ozon").order_by(Order.id.desc()))
                           if o.external_order_id.startswith(client+"/")] if progress and progress.data.get("pending") else [],
                "error": get(db, Integration, ("ozon","orders")).error}


class OzonDailyCheck(BaseModel):
    number: str = Field(pattern=r"^[0-9]+-[0-9]+-[0-9]+$", max_length=100)
    sku: str = Field(pattern=r"^[0-9]+$", max_length=30)
    day: CalendarDate


@app.post("/api/integrations/ozon/daily-check")
def ozon_daily_check(body: OzonDailyCheck, request: Request):
    with Session() as db:
        if auth.current(request, db).role != "admin":
            raise HTTPException(403, "Диагностика доступна администратору")
    from api.adapters.ozon_feed import daily
    lines = {body.sku: {"qty": 1, "ids": [1]}}
    short = body.number.rsplit("-", 1)[0]
    matched = []
    total = 0
    for fee in daily(body.day):
        if fee["number"] not in (body.number, short):
            continue
        included = fee["number"] == body.number and ozon_accounting.fee_target(fee, lines) == 1
        if included:
            total += fee["minor"]
        matched.append({**fee, "included": included})
    return {"rows": matched, "total_minor": total}


@app.post("/api/integrations/ozon/readiness")
def ozon_readiness(request: Request):
    with Session() as db:
        if auth.current(request, db).role != "admin":
            raise HTTPException(403, "Нужны права администратора")
    from api.adapters.ozon import diagnostic_request
    now = stamp()
    period = {"since": (now-timedelta(days=1)).isoformat(), "to":now.isoformat()}
    probes = [
        ("Заказы FBS", "/v4/posting/fbs/list", {"filter":period,"limit":1,"cursor":""}, "postings"),
        ("Заказы FBO", "/v3/posting/fbo/list", {"filter":period,"limit":1,"cursor":""}, "postings"),
        ("Возвраты", "/v1/returns/list", {"filter":{},"limit":1,"last_id":0}, "returns"),
        ("Финансовый отчет", "/v1/finance/accrual/by-day", {"date":str((now-timedelta(days=1)).date()),"last_id":""}, "accruals"),
    ]
    checks = []
    for name, path, body, field in probes:
        try:
            raw = diagnostic_request(path, body)
            if not isinstance(raw.get("result", raw).get(field), list):
                raise HTTPException(502, "Неожиданный формат ответа")
            checks.append({"name":name, "result":"Доступ подтвержден"})
        except HTTPException as error:
            checks.append({"name":name, "result":error.detail})
    return {"checks":checks}


@app.get("/api/integrations/ozon/multi-unit")
def ozon_multi_unit(request: Request, window: int = 0):
    from api.adapters.ozon_feed import multi_unit_example
    with Session() as db:
        if auth.current(request, db).role != "admin":
            raise HTTPException(403, "Нужны права администратора")
        offers = {link.offer_id for link in rows(db, OzonLink, client_id=ozon_accounting.client_id())}
    if not 0 <= window < 13 or not offers:
        raise HTTPException(422, "Для поиска нужны связанный товар и допустимый период")
    end = stamp().replace(hour=0,minute=0,second=0,microsecond=0) + timedelta(days=1-28*window)
    return multi_unit_example(end-timedelta(days=28), min(end,stamp()), offers)


@app.post("/api/integrations/ozon/sync")
def ozon_sync_now(request: Request):
    with Session() as db:
        if auth.current(request, db).role != "admin":
            raise HTTPException(403, "Нужны права администратора")
        if not ozon_accounting.record(db, ozon_accounting.client_id(), "control", "start"):
            raise HTTPException(422, "Сначала подтвердите остатки и старт учета")
    ozon_sync.sync()
    return ozon_progress(request)


@app.get("/api/returns")
def returns_inbox(request: Request):
    with Session() as db:
        auth.current(request,db)
        return {"items":return_inbox.pending(db)}


@app.get("/api/state")
def state(
    request: Request,
    start: str | None = None,
    end: str | None = None,
    period: str | None = None,
    start_day: str | None = None,
    end_day: str | None = None,
):
    with Session() as db:
        user = auth.current(request, db)
        from zoneinfo import ZoneInfo

        tz = ZoneInfo(economics.config(db).get("timezone", "Europe/Moscow"))
        local_today = (
            stamp().astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0)
        )
        if period:
            b = local_today + timedelta(days=1)
            if period == "today":
                a = local_today
            elif period == "week":
                a = local_today - timedelta(days=6)
            elif period in ("thirty", "month"):
                a = local_today - timedelta(days=29)
            elif period == "all":
                dates = [db.scalar(select(func.min(field))) for field in
                         (Order.ordered_at, Expense.date, Cash.date, Movement.created_at)]
                a = min([local_today] + [stamp(d).astimezone(tz) for d in dates if d])
                a = a.replace(hour=0, minute=0, second=0, microsecond=0)
            elif period == "custom":
                try:
                    a = datetime.strptime(start_day or "", "%Y-%m-%d").replace(
                        tzinfo=tz
                    )
                    b = datetime.strptime(end_day or "", "%Y-%m-%d").replace(
                        tzinfo=tz
                    ) + timedelta(days=1)
                except ValueError:
                    raise HTTPException(422, "Укажите начало и конец периода")
            else:
                raise HTTPException(422, "Неизвестный период")
        else:
            a = stamp(start) if start else stamp() - timedelta(days=30)
            b = stamp(end) if end else stamp()
        if a >= b or (period != "all" and b - a > timedelta(days=366)):
            raise HTTPException(422, "Период должен составлять от 1 до 366 дней")
        products = []
        for p in rows(db, Product):
            data = serialize(p)
            data["ozon_links"] = [serialize(x) for x in rows(db, OzonLink, product_id=p.id, client_id=os.getenv("OZON_CLIENT_ID", "").strip())]
            data["yandex_links"] = [serialize(x) for x in rows(db, YandexLink, product_id=p.id)]
            data["stock"] = inventory.display_stock(db, p.id)
            data["planning"] = economics.procurement(db, p)
            batches = []
            total = Decimal(0)
            quantity = 0
            for batch in rows(db, Batch, product_id=p.id):
                r = inventory.balance(db, p.id, "OWN_WAREHOUSE", batch.id)
                cost = Decimal(batch.total_cost_minor) / batch.quantity
                batches.append(
                    {**serialize(batch), "remaining": r, "unit_cost_minor": str(cost)}
                )
                total += cost * r
                quantity += r
            data["batches"] = batches
            data["average_cost_minor"] = str(total / quantity) if quantity else None
            products.append(data)
        paid = {x.order_id for x in rows(db, PayoutOrder)}
        oo = []
        for o in db.scalars(select(Order).order_by(Order.ordered_at.desc())):
            oo.append(
                {
                    **serialize(o),
                    "items": [serialize(i) for i in rows(db, OrderItem, order_id=o.id)],
                    "paid": o.id in paid,
                }
            )
        calculated = economics.calculate(db)
        ss = []
        for s in db.scalars(select(Shipment).order_by(Shipment.ordered_at.desc())):
            ss.append(
                {
                    **serialize(s),
                    "items": [
                        serialize(i) for i in rows(db, ShipmentItem, shipment_id=s.id)
                    ],
                    "economics": economics.shipment_economics(db, s.id, calculated),
                    "documents": [serialize(d) for d in rows(db, ShipmentDocument, shipment_id=s.id)],
                    "edit_token": shipments.edit_token(db, s),
                }
            )
        from api.services.marketplace_status import account_names
        account_labels = account_names(db)
        return {
            "user": serialize(user),
            "return_inbox": return_inbox.pending(db),
            "products": products,
            "orders": oo,
            "shipments": ss,
            "suppliers": [serialize(x) for x in rows(db, Supplier)],
            "accounts": [
                {**serialize(x), "name": account_labels.get(x.id, x.name)}
                for x in rows(db, Account)
            ],
            "expenses": [
                {
                    **serialize(x),
                    "product_ids": [
                        a.product_id for a in rows(db, ExpenseProduct, expense_id=x.id)
                    ],
                    "documents": [
                        serialize(d) for d in rows(db, Document, expense_id=x.id)
                    ],
                }
                for x in rows(db, Expense)
            ],
            "users": [serialize(x) for x in rows(db, User)],
            "settings": economics.config(db),
            "integrations": [serialize(x) for x in rows(db, Integration)],
            "report": economics.report(db, a, b, calculated),
            "mock_enabled": os.getenv("ENABLE_MOCK") == "true",
            "pending_payout_minor": sum(
                o["actual_minor"] or 0
                for o in oo
                  if o["internal_status"] == "BOUGHT" and not o["paid"] and o["sync_source"] not in ("ozon", "yandex")
            ),
        }


@app.get("/api/history/{entity}/{id}")
def history(entity: str, id: int, request: Request):
    with Session() as db:
        auth.current(request, db)
        q = select(Audit).order_by(Audit.created_at.desc()).limit(300)
        if entity != "all":
            q = q.where(Audit.entity == entity, Audit.entity_id == id)
        result = {"audit": [serialize(x) for x in db.scalars(q)]}
        if entity == "products":
            result["movements"] = [
                serialize(x)
                for x in db.scalars(
                    select(Movement)
                    .where(Movement.product_id == id)
                    .order_by(Movement.id.desc())
                    .limit(500)
                )
            ]
        if entity == "orders":
            result["history"] = [
                serialize(x) for x in rows(db, OrderHistory, order_id=id)
            ]
            result["fees"] = [
                serialize(x) for x in rows(db, FinancialTransaction, order_id=id)
            ]
            result["allocations"] = [
                {**serialize(a), "product_id": i.product_id, "batch": serialize(b)}
                for i, a, b in orders.allocations(db, get(db, Order, id))
            ]
        return result


def storage():
    if any(not os.getenv(k) for k in ("S3_ACCESS_KEY", "S3_SECRET_KEY", "S3_BUCKET")):
        raise HTTPException(503, "Хранилище документов еще не настроено")
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=os.getenv("S3_ENDPOINT") or None,
        aws_access_key_id=os.environ["S3_ACCESS_KEY"],
        aws_secret_access_key=os.environ["S3_SECRET_KEY"],
        region_name=os.getenv("S3_REGION", "us-east-1"),
    )


class LabelRequest(BaseModel):
    kind: str = "shipment"
    layout: str = "compact"


@app.post("/api/orders/{id}/labels")
def create_order_labels(id: int, request: Request, body: LabelRequest):
    with Session.begin() as db:
        user = auth.current(request, db)
        order = get(db, Order, id)
        parts = (order.external_order_id or "").split("/")
        if order.sync_source == "ozon" and len(parts) >= 2:
            posting = db.get(OzonRecord, (parts[0], "posting", parts[1]))
            if posting and posting.data.get("scheme") == "fbo":
                raise HTTPException(422, "Этот заказ отправляет склад Озона. Этикетка для самостоятельной отгрузки не требуется.")
        from sqlalchemy import delete
        db.execute(delete(LabelDocument).where(LabelDocument.expires_at <= stamp()))
        active = list(db.scalars(select(LabelDocument).where(LabelDocument.actor_id == user.id)))
        for doc in active:
            if doc.order_id == id and doc.state == "pending" and doc.context["kind"] == body.kind and doc.context["layout"] == body.layout:
                return labels.response(doc)
        if len(active) >= 40:
            raise HTTPException(429, "Слишком много документов. Повторите через 30 минут.")
        try:
            context, data = labels.prepare(order, body.kind, body.layout)
        except (KeyError, TypeError, ValueError, OverflowError):
            raise HTTPException(502, "Маркетплейс вернул неполные данные этикеток. Повторите позже.") from None
        context["order_state"] = order.internal_status
        doc = LabelDocument(id=str(uuid.uuid4()), order_id=id, actor_id=user.id,
                            expires_at=stamp()+timedelta(minutes=30), state="ready" if data else "pending",
                            context=context, pdf=data)
        db.add(doc)
        return labels.response(doc)


@app.get("/api/labels/{id}")
def label_status(id: str, request: Request):
    with Session.begin() as db:
        user = auth.current(request, db)
        doc = db.scalar(select(LabelDocument).where(LabelDocument.id == id).with_for_update())
        if not doc or doc.actor_id != user.id or stamp(doc.expires_at) <= stamp():
            raise HTTPException(410, "Документ истёк. Сформируйте этикетки заново.")
        if doc.state == "pending":
            try:
                data = labels.finish(doc.context)
                if data:
                    doc.pdf = data
                    doc.state = "ready"
            except HTTPException as error:
                if error.status_code in (429, 502):
                    raise
                doc.state = "error"
                doc.error = error.detail
            except (KeyError, TypeError, ValueError, OverflowError):
                doc.state = "error"
                doc.error = "Маркетплейс вернул неполные данные. Сформируйте этикетки заново."
        return labels.response(doc)


@app.get("/api/labels/{id}/pdf")
def label_pdf(id: str, request: Request):
    with Session() as db:
        doc = db.get(LabelDocument, id)
        labels.authorize_ticket(db, doc, request.headers.get("X-Label-Ticket", ""))
        if doc.state != "ready" or not doc.pdf:
            raise HTTPException(409, "Этикетки ещё не готовы")
        return Response(doc.pdf, media_type="application/pdf", headers={
            "Content-Disposition": 'inline; filename="selcheck-labels.pdf"',
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"})


@app.post("/api/products/{id}/photo")
async def upload_product_photo(id: int, request: Request, file: UploadFile = File(...)):
    with Session() as db:
        auth.current(request, db)
        get(db, Product, id)
    data = await file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "Фото больше 10 МБ")
    typ = ("image/png" if data.startswith(b"\x89PNG\r\n\x1a\n") else
           "image/jpeg" if data.startswith(b"\xff\xd8\xff") else
           "image/webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None)
    if not typ:
        raise HTTPException(422, "Выберите фото PNG, JPEG или WebP")
    data = await run_in_threadpool(compact, data, typ, product=True)
    key = "products/" + str(uuid.uuid4())
    client = storage()
    client.put_object(Bucket=os.environ["S3_BUCKET"], Key=key, Body=data, ContentType=typ)
    try:
        with Session.begin() as db:
            lock(db)
            user = auth.current(request, db)
            product = get(db, Product, id)
            old_key = product.photo_key
            product.photo_key = key
            audit(db, user, "products", id, "Обновлено фото товара")
    except Exception:
        client.delete_object(Bucket=os.environ["S3_BUCKET"], Key=key)
        raise
    if old_key:
        try:
            client.delete_object(Bucket=os.environ["S3_BUCKET"], Key=old_key)
        except Exception:
            pass
    return {"id":id,"photo_key":key}


@app.get("/api/products/{id}/photo")
def product_photo(id: int, request: Request, version: str = ""):
    with Session() as db:
        auth.current(request, db)
        product = get(db, Product, id)
        if not product.photo_key or (version and version != product.photo_key):
            raise HTTPException(404, "Фото не найдено")
        obj = storage().get_object(Bucket=os.environ["S3_BUCKET"], Key=product.photo_key)
        return Response(obj["Body"].read(), media_type=obj["ContentType"],
                        headers={"X-Content-Type-Options":"nosniff","Cache-Control":"private, max-age=86400"})


@app.delete("/api/products/{id}/photo")
def delete_product_photo(id: int, request: Request):
    with Session.begin() as db:
        lock(db)
        user = auth.current(request, db)
        product = get(db, Product, id)
        old_key = product.photo_key
        product.photo_key = None
        if old_key:
            audit(db, user, "products", id, "Удалено фото товара")
    if old_key:
        try:
            storage().delete_object(Bucket=os.environ["S3_BUCKET"], Key=old_key)
        except Exception:
            pass
    return {"ok":True}


@app.post("/api/expenses/{id}/document")
async def upload(id: int, request: Request, file: UploadFile = File(...)):
    return await upload_document(id, request, file, Expense, Document, "expense_id", "expenses")


@app.post("/api/shipments/{id}/document")
async def upload_shipment(id: int, request: Request, file: UploadFile = File(...), title: str = Form("", max_length=200)):
    return await upload_document(id, request, file, Shipment, ShipmentDocument, "shipment_id", "shipments", title)


async def upload_document(id, request, file, parent_model, document_model, parent_key, entity, title=""):
    with Session() as db:
        auth.current(request, db)
        get(db, parent_model, id)
    data = await file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "Файл больше 10 МБ")
    typ = (
        "application/pdf"
        if data.startswith(b"%PDF-")
        else (
            "image/png"
            if data.startswith(b"\x89PNG\r\n\x1a\n")
            else (
                "image/jpeg"
                if data.startswith(b"\xff\xd8\xff")
                else (
                    "image/webp"
                    if data[:4] == b"RIFF" and data[8:12] == b"WEBP"
                    else None
                )
            )
        )
    )
    if not typ:
        raise HTTPException(422, "Поддерживаются PDF, PNG, JPEG и WebP")
    data = await run_in_threadpool(compact, data, typ)
    packed = typ == "application/pdf" and data.startswith(b"\x1f\x8b")
    key = "receipts/" + str(uuid.uuid4()) + (".gz" if packed else "")
    client = storage()
    client.put_object(
        Bucket=os.environ["S3_BUCKET"], Key=key, Body=data, ContentType="application/gzip" if packed else typ
    )
    try:
        with Session.begin() as db:
            lock(db)
            user = auth.current(request, db)
            get(db, parent_model, id)
            doc = document_model(
                **{parent_key: id},
                **({"title": title.strip() or None} if document_model is ShipmentDocument else {}),
                key=key,
                filename=Path(file.filename or "document").name,
                content_type=typ,
                size=len(data),
            )
            db.add(doc)
            db.flush()
            audit(
                db,
                user,
                entity,
                id,
                "Прикреплен документ",
                after={"document_id": doc.id},
            )
            return serialize(doc)
    except Exception:
        client.delete_object(Bucket=os.environ["S3_BUCKET"], Key=key)
        raise


@app.get("/api/documents/{id}")
def document(id: int, request: Request):
    return download_document(id, request, Document)


@app.get("/api/shipment-documents/{id}")
def shipment_document(id: int, request: Request):
    return download_document(id, request, ShipmentDocument)


def download_document(id, request, model):
    with Session() as db:
        auth.current(request, db)
        doc = get(db, model, id)
        obj = storage().get_object(Bucket=os.environ["S3_BUCKET"], Key=doc.key)
        data = obj["Body"].read()
        return Response(
            gzip.decompress(data) if doc.key.endswith(".gz") else data,
            media_type=doc.content_type,
            headers={
                "Content-Disposition": "attachment",
                "X-Content-Type-Options": "nosniff",
            },
        )


STATIC = Path(__file__).resolve().parent.parent / "web" / "dist"
if STATIC.exists():
    app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")

    @app.get("/version.json", include_in_schema=False)
    def release_version():
        return FileResponse(STATIC / "version.json", headers={"Cache-Control": "no-store"})

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/print-labels/{id}", include_in_schema=False)
    def label_print_page(id: str):
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

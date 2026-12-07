"""One inbox for physical marketplace receipts; no network calls or guessed stock."""
from api.db.models import OzonRecord, YandexRecord, Product
from . import ozon_accounting as ledger, yandex_accounting
from .common import rows, get, fail, audit


def pending(db):
    result = []
    for cls,source in ((OzonRecord,"ozon"),(YandexRecord,"yandex")):
        for start in rows(db,cls,kind="control",ref="start"):
            config = start.data
            progress = ledger.record(db,start.client,"control","progress")
            issues = {i["ref"]:i for i in (progress.data if progress else {}).get("issues",[]) if i.get("return")}
            for record in rows(db,cls,client=start.client,kind="event_return"):
                event = record.data
                if record.ref not in issues or ledger.record(db,start.client,"returned",record.ref):
                    continue
                # Warehouse resale receipts are automatic, not seller pickups.
                if event.get("destination") == "fbo" and event.get("final"):
                    continue
                pid = config["offers"].get(event["offer"])
                product = db.get(Product,pid) if pid else None
                if not product:
                    continue
                label = str(event.get("label") or "")
                ready = (label == "READY_FOR_PICKUP" if source == "yandex" else
                         event.get("pickup_status") == "ArrivedAtReturnPlace" or
                         label.lower() in ("в пункте выдачи","готов к получению","готов к выдаче"))
                collected = source == "yandex" and label == "PICKED"
                if not ready and not collected:
                    continue
                result.append({"client":start.client,"ref":record.ref,"source":source,
                    "shop":config.get("name") or ("Ozon" if source=="ozon" else str(config.get("campaign"))),
                    "number":event["number"],"product":product.name,"quantity":event["qty"],
                    "date":event["date"],"label":label,"ready":ready,"collected":collected,
                    "message":issues[record.ref]["message"]})
    return sorted(result,key=lambda r:(not r["ready"],r["date"],r["client"],r["ref"]))


def receive(db,user,payload):
    if payload.get("received") is not True:
        fail("Подтвердите фактическое получение и проверку товара")
    client,ref = str(payload["client"]),str(payload["ref"])
    if not any(r["client"]==client and r["ref"]==ref for r in pending(db)):
        fail("Возврат уже обработан или отсутствует в очереди. Обновите главную")
    destination = payload.get("destination")
    if destination not in ("fbs","defect"):
        fail("Выберите свой склад или брак")
    body = {"ref":ref,"destination":destination,"date":payload.get("date"),"old_qty":None}
    if client.startswith("yandex/"):
        yandex_accounting.resolve(db,user,{**body,"campaign":int(client.split("/")[1]),"kind":"return"})
    else:
        if client != ledger.client_id():
            fail("Учет Ozon относится к другому подключению")
        ledger.resolve_return(db,user,body)
    event = get(db,YandexRecord if client.startswith("yandex/") else OzonRecord,(client,"event_return",ref)).data
    decision = ledger.record(db,client,"decision",ref).data
    config = ledger.record(db,client,"control","start").data
    ledger.apply_return(db,user,client,config,{**event,**decision,"final":True})
    if not ledger.record(db,client,"returned",ref):
        fail("Дата приема раньше начала учета. Проверьте дату возврата")
    progress = ledger.record(db,client,"control","progress")
    progress.data = {**progress.data,"issues":[r for r in progress.data.get("issues",[]) if r["ref"]!=ref]}
    audit(db,user,"products",config["offers"][event["offer"]],"Подтвержден прием возврата с главной",after={"client":client,**body})
    return {"ok":True}

"""Market onboarding and ledger. No accounting before explicit start."""
from api.db.models import YandexLink, YandexRecord, Product, Account, Order
from api.adapters import yandex_feed as feed
from .common import rows, get, integer, stamp, fail, audit
from .ozon_accounting import record, save, fee_target
from . import old_stock


def client_id(campaign):
    return "yandex/" + str(integer(campaign, 1))


def links(db, user, product, requested):
    if not isinstance(requested, list) or len(requested) > 100:
        fail("Некорректный список связей Яндекса")
    wanted = {(integer(r["business_id"], 1), str(r["offer_id"]).strip()) for r in requested}
    if len(wanted) != len(requested) or any(not o or len(o)>255 for _,o in wanted):
        fail("Некорректные или повторяющиеся артикулы Яндекса")
    existing = rows(db, YandexLink, product_id=product.id)
    previous = {(r.business_id,r.offer_id) for r in existing}
    if wanted == previous:
        return
    if user.role != "admin":
        fail("Связи Яндекса изменяет администратор")
    for active in rows(db, YandexRecord, kind="control", ref="start"):
        if str(product.id) in active.data["opening"]:
            fail("Связи товара зафиксированы запущенным учетом Яндекса")
    catalogs = {b:feed.catalog(b) for b in {b for b,_ in wanted-previous}}
    for b,o in wanted-previous:
        if o not in catalogs[b]:
            fail("Артикул не найден в каталоге кабинета Яндекса")
        if rows(db, YandexLink, business_id=b, offer_id=o):
            fail("Артикул Яндекса уже связан с другим товаром")
    for row in existing:
        if (row.business_id,row.offer_id) not in wanted:
            db.delete(row)
    for b,o in wanted-previous:
        db.add(YandexLink(product_id=product.id,business_id=b,offer_id=o))
    audit(db,user,"products",product.id,"Изменены связи Яндекса",{"links":sorted(previous)}, {"links":sorted(wanted)})


def configure(db, user, p):
    client = client_id(p["campaign"])
    if record(db,client,"control","start"):
        fail("Учет этого магазина уже запущен")
    config = feed.shop(integer(p["campaign"],1))
    previous = record(db,client,"control","config")
    if previous and previous.data != config:
        for ref in ("checked","preview","preview_report"):
            old = record(db,client,"control",ref)
            if old:
                db.delete(old)
    save(db,client,"control","config",config)
    return config


def opening(db, user, p):
    client = client_id(p["campaign"])
    config = get(db,YandexRecord,(client,"control","config")).data
    if record(db,client,"control","start"):
        fail("Стартовые остатки уже зафиксированы")
    pid = integer(p["product_id"],1)
    if not rows(db,YandexLink,business_id=config["business"],product_id=pid):
        fail("Сначала свяжите товар с кабинетом Яндекса")
    if not p.get("as_of") or stamp(p["as_of"]) > stamp():
        fail("Укажите дату сверки не позже текущего времени")
    value = {"as_of":stamp(p["as_of"]).isoformat(), "fbs":integer(p["fbs"]), "fbo":integer(p["fbo"])}
    save(db,client,"opening",pid,value)
    audit(db,user,"products",pid,"Стартовые остатки Яндекса",after=value)
    return value


def start(db, user, p):
    client = client_id(p["campaign"])
    if p.get("confirmed") is not True:
        fail("Подтвердите сверку остатков и дату начала")
    if record(db,client,"control","start"):
        fail("Учет уже запущен")
    config = get(db,YandexRecord,(client,"control","config")).data
    mapped = rows(db,YandexLink,business_id=config["business"])
    if not mapped:
        fail("Свяжите товары в карточках SelCheck")
    initial = {}
    for pid in {r.product_id for r in mapped}:
        draft = record(db,client,"opening",pid)
        if not draft:
            fail("Сохраните старые остатки для каждого связанного товара")
        pool = old_stock.initialize(db, pid, draft.data["fbs"], draft.data["as_of"])
        value = {**draft.data, "fbs":pool["quantity"], "as_of":pool["as_of"], "fbo_as_of":draft.data["as_of"]}
        initial[str(pid)] = value
        save(db,client,"stock",pid,{k:value[k] for k in ("fbs","fbo")})
    account = Account(marketplace="yandex", name="Яндекс · "+str(config["campaign"]))
    db.add(account)
    db.flush()
    value = {**config,"actor":user.id,"account_id":account.id,"source":"yandex", "opening":initial,
             "offers":{r.offer_id:r.product_id for r in mapped}}
    save(db,client,"control","start",value)
    audit(db,user,"accounts",account.id,"Начат учет Яндекса",after=value)
    return {"ok":True}


def resolve(db, user, p):
    client = client_id(p["campaign"])
    progress = get(db,YandexRecord,(client,"control","progress")).data
    ref = str(p["ref"])
    if p["kind"] == "fee":
        fee = next((f for f in progress.get("pending",[]) if f["ref"] == ref),None)
        if not fee or fee.get("minor") is None:
            fail("Нет распознанной денежной строки для назначения")
        target = p["order_id"]
        if target != "outside":
            order = get(db,Order,integer(target,1))
            if order.sync_source != "yandex" or not order.external_order_id.startswith(client+"/"):
                fail("Выберите продажу текущего магазина Яндекса")
            target = order.id
        save(db,client,"fee_choice",ref,{"target":target,"minor":fee["minor"],"actor":user.id})
    elif p["kind"] == "return":
        config = get(db,YandexRecord,(client,"control","start")).data
        if config.get("model") == "FBS" and p.get("destination") == "fbo":
            fail("Возврат FBS принимается на свой склад или в брак после получения и проверки")
        if not any(i["ref"] == ref and i.get("return") for i in progress.get("issues",[])):
            fail("Возврат отсутствует в очереди")
        if p["destination"] not in ("fbs","fbo","defect") or not p.get("date") or stamp(p["date"])>stamp():
            fail("Укажите фактические место и дату приема")
        save(db,client,"decision",ref,{"destination":p["destination"],"date":stamp(p["date"]).isoformat(),
             "old_qty":None if p.get("old_qty") in (None,"") else integer(p["old_qty"]),"actor":user.id})
    else:
        fail("Неизвестный вид сверки")
    return {"ok":True}

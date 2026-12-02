import os
from api.db.models import *
from api.db.session import Session, lock


def seed(db):
    for id, name in [("ozon", "Ozon"), ("yandex", "Яндекс Маркет"), ("avito", "Авито")]:
        if not db.get(Marketplace, id):
            db.add(Marketplace(id=id, name=name))
    db.flush()
    for marketplace, name in [
        ("ozon", "Ozon"),
        ("yandex", "Яндекс"),
        ("avito", "Авито Макс"),
        ("avito", "Авито Нурик"),
    ]:
        from sqlalchemy import select

        if not db.scalar(select(Account).filter_by(marketplace=marketplace, name=name)):
            db.add(Account(marketplace=marketplace, name=name))
    for k, v in [
        ("tax_bps", 600),
        ("tax_basis", "order"),
        ("timezone", "Europe/Moscow"),
    ]:
        if not db.get(Setting, k):
            db.add(Setting(key=k, value=v))
    for mp in ["ozon", "yandex"]:
        for process in ["orders", "finance"]:
            if not db.get(Integration, (mp, process)):
                db.add(Integration(marketplace=mp, process=process))
    for key, name, role in [
        ("ADMIN_TELEGRAM_ID", "Макс", "admin"),
        ("USER_TELEGRAM_ID", "Нурик", "user"),
    ]:
        tid = os.getenv(key)
        if tid and not db.scalar(select(User).where(User.telegram_id == int(tid))):
            db.add(User(telegram_id=int(tid), name=name, role=role))
    db.flush()


if __name__ == "__main__":
    with Session.begin() as db:
        lock(db)
        seed(db)
        from api.services.finance import backfill_avito_receipts
        backfill_avito_receipts(db)

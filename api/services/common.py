from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from sqlalchemy import select
from api.db.models import Audit


def fail(msg):
    raise ValueError(msg)


def get(db, cls, id):
    row = db.get(cls, id)
    if row is None:
        fail("Запись не найдена")
    return row


def rows(db, cls, **filters):
    return list(db.scalars(select(cls).filter_by(**filters)))


def stamp(value=None):
    if not value:
        return datetime.now(timezone.utc)
    d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return d.replace(tzinfo=timezone.utc) if not d.tzinfo else d


def integer(value, minimum=0):
    if isinstance(value, bool) or str(value) != str(int(value)) or int(value) < minimum:
        fail("Некорректное целое число")
    return int(value)


def money(value):
    d = Decimal(str(value))
    if not d.is_finite() or d < 0 or d.as_tuple().exponent < -2:
        fail("Сумма должна быть неотрицательной, до 2 знаков после запятой")
    if d > Decimal("1000000000"):
        fail("Сумма слишком велика")
    return int(d * 100)


def rounded(value):
    return int(Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def split(total, weights):
    w = [Decimal(str(x)) for x in weights]
    if not w or any(x < 0 for x in w) or sum(w) <= 0:
        fail("Укажите положительные доли распределения")
    raw = [Decimal(total) * x / sum(w) for x in w]
    result = [int(x) for x in raw]
    for i in sorted(range(len(w)), key=lambda i: raw[i] - result[i], reverse=True)[
        : total - sum(result)
    ]:
        result[i] += 1
    return result


def serialize(row):
    return {
        c.name: (stamp(v).isoformat() if isinstance(v, datetime) else v)
        for c in row.__table__.columns
        if (v := getattr(row, c.name)) is not ...
    }


def audit(db, user, entity, id, action, before=None, after=None):
    db.add(
        Audit(
            actor_id=user.id,
            entity=entity,
            entity_id=id,
            action=action,
            before=before,
            after=after,
        )
    )

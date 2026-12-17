"""Demand is observed only when stock is available. Predictions are independent of ledgers."""
import asyncio
import logging
import os
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal as D
from math import ceil
from zoneinfo import ZoneInfo
from urllib.request import urlopen
from urllib.parse import urlencode

from sqlalchemy import select
from api.db.models import (DemandForecast, Movement, Order, OrderItem, Product,
                           Setting, Shipment, ShipmentItem, User)
from api.db.session import Session, lock
from .common import rows, stamp, rounded
from .inventory import stock

DAY = timedelta(days=1)
WEIGHTS = [(40, 35, 25), (55, 30, 15), (25, 40, 35)]


def estimate(series):
    # Newest first, disjoint bands. Keep real zeros; missing days carry no weight.
    bands = [series[:7], series[7:30], series[30:90]]
    means = [D(sum(b)) / len(b) if b else None for b in bands]
    recent, prior = bands[0], series[7:35]
    change = None
    if len(recent) == 7 and len(prior) >= 7 and sum(prior) >= 7:
        base = D(sum(prior)) / len(prior)
        ratio = means[0] / base
        # A single large order cannot confirm growth.
        if ratio <= 1 or (sum(bool(x) for x in recent) >= 3
                          and sum(recent) - max(recent) >= base * 6):
            change = rounded((ratio - 1) * 100)
    forecasts = []
    for weights in WEIGHTS:
        parts = [(m, w) for m, w in zip(means, weights) if m is not None]
        avg = sum(m*w for m,w in parts) / sum(w for _,w in parts) if parts else D(0)
        if change is not None and change >= 20 and means[0] > avg:
            avg += (means[0] - avg) / 2
        forecasts.append(avg)
    return forecasts, change, means


def evaluate(records, available, counts, today):
    history, errors = [], [0]*len(WEIGHTS)
    # Monday snapshots predict Monday through Sunday. No training on partial weeks.
    for r in sorted(records, key=lambda x: x.day, reverse=True):
        first = date.fromisoformat(r.day)
        if first.weekday() or first + 7*DAY > today or not r.data.get("trained"):
            continue
        days = [first+i*DAY for i in range(7)]
        if not available.issuperset(days):
            continue
        actual = sum(counts[d] for d in days)
        for i, qty in enumerate(r.data["variants"]):
            errors[i] += abs(qty-actual)
        history.append(dict(day=r.day, expected=r.data["expected"], actual=actual))
        if len(history) == 8:
            break
    best = errors.index(min(errors)) if len(history) >= 3 else 0
    return best, history


def project(free, arrivals, speed, lead, target, safety):
    # Lost demand before a new order can arrive is not a backlog.
    balance = D(free)
    missed = need = 0
    reorder = None
    horizon = lead + target + safety
    points = sorted({0, lead, horizon, *(i for i in arrivals if 0 <= i < horizon)})
    for day, end in zip(points, points[1:]):
        balance += arrivals[day]
        if day >= lead and speed and reorder is None:
            threshold = day + max(0, int(balance / speed) - safety)
            if threshold < end:
                reorder = threshold - lead
        balance -= speed * (end-day)
        if balance < 0:
            if day < lead:
                missed -= balance
            else:
                need -= balance
            balance = D(0)
    if speed and reorder is None:
        reorder = target + int(balance / speed)
    # Avoid an extra unit due to recurring decimal fractions.
    return ceil(round(missed, 10)), ceil(round(need, 10)), reorder


def forecast(db, product, cfg, now=None):
    zone = ZoneInfo(cfg.get("timezone", "Europe/Moscow"))
    def local(value):
        return stamp(value).astimezone(zone).date()

    today = local(now)
    pid = product.id
    s = stock(db, pid)
    free = max(0, s["available"]) + s["MARKETPLACE_WAREHOUSE"]
    counts, outcomes = Counter(), Counter()
    orders = db.execute(select(Order.ordered_at, Order.internal_status, OrderItem.quantity)
                        .join(OrderItem, OrderItem.order_id == Order.id)
                        .where(OrderItem.product_id == pid))
    items = [(local(t), status, n) for t, status, n in orders if local(t) <= today]
    for d, status, n in items:
        counts[d] += n
    # Reconstruct the primary selling channel. A residual FBO unit alone does not
    # imply the seller warehouse was taking orders normally.
    movements = rows(db, Movement, product_id=pid)
    own = any(m.location == "OWN_WAREHOUSE" for m in movements)
    changes = Counter()
    signs = {"OWN_WAREHOUSE": 1, "RESERVED": -1} if own else {"MARKETPLACE_WAREHOUSE": 1}
    for m in movements:
        changes[local(m.created_at)] += signs.get(m.location, 0) * m.quantity
    balance = s["available" if own else "MARKETPLACE_WAREHOUSE"]
    available, full_days = set(), set()
    for i in range(366):
        day = today - i*DAY
        end_balance = balance
        balance -= changes[day]
        if i and min(balance, end_balance) > 0:
            full_days.add(day)
        if i and (balance > 0 or counts[day]):
            available.add(day)
    observed = sorted(available, reverse=True)[:90]
    for d, status, n in items:
        if observed and d >= observed[-1]:
            outcomes[status] += n
    closed = sum(outcomes[k] for k in ("BOUGHT","CANCELLED","RETURNED"))
    keep = D(outcomes["BOUGHT"]) / closed if closed else D(1)
    variants, change, means = estimate([counts[d] for d in observed])
    best, history = evaluate(rows(db, DemandForecast, product_id=pid), full_days, counts, today)
    gross = variants[best]
    speed = gross * keep
    supplies = db.execute(select(Shipment, ShipmentItem.quantity)
                          .join(ShipmentItem, ShipmentItem.shipment_id == Shipment.id)
                          .where(ShipmentItem.product_id == pid)).all()
    leads = [max(1,(local(a.received_at)-local(a.ordered_at)).days)
             for a,_ in supplies if a.status == "RECEIVED" and a.received_at]
    lead = ceil(sum(leads)/len(leads)) if leads else product.lead_days
    safety = cfg.get("safety_days",10) + (max(leads)-lead if len(leads)>=3 else 0)
    arrivals, overdue = Counter(), 0
    for shipment, n in supplies:
        if shipment.status == "TRANSIT":
            offset = (local(shipment.ordered_at)-today).days + lead
            if offset < 0:
                overdue += n
            else:
                arrivals[offset] += n
    missed, qty, reorder = project(free, arrivals, speed, lead, product.target_days, safety)
    return dict(
        rates={str(n): str(D(sum(q for d,q in counts.items() if (today-d).days<n))/n)
               for n in (7,30,90)},
        observed=len(observed), last=observed[0].isoformat() if observed else None,
        gross=float(gross), speed=float(speed), change=change, closed=closed,
        keep=rounded(keep*100), lead_days=lead, safety=safety, target_days=product.target_days,
        free=free, overdue=overdue, missed=missed, recommended=qty,
        arrivals=[dict(day=(today+i*DAY).isoformat(), quantity=arrivals[i]) for i in sorted(arrivals)],
        reorder=(today+reorder*DAY).isoformat() if reorder is not None and reorder<3650 else None,
        coverage=float(D(free)/speed) if speed else None,
        priority="critical" if missed or overdue else "soon" if qty else "normal",
        means=[float(m) if m is not None else None for m in means], weights=WEIGHTS[best],
        variants=[rounded(x*7) for x in variants], expected=rounded(gross*7), history=history)


def snapshot(db, now=None):
    cfg = {s.key:s.value for s in rows(db, Setting)}
    current = stamp(now).astimezone(ZoneInfo(cfg.get("timezone","Europe/Moscow")))
    day = current.date().isoformat()
    owner = int(os.getenv("ADMIN_TELEGRAM_ID") or 0)
    notify = (cfg.get("planning_alerts") and 10 <= current.hour < 20 and os.getenv("BOT_TOKEN")
              and db.scalar(select(User.id).filter_by(active=True, role="admin", telegram_id=owner)))
    messages = []
    for p in rows(db, Product, active=True):
        record = db.get(DemandForecast,(p.id,day))
        if record and (not notify or record.data.get("checked")):
            continue
        x = forecast(db,p,cfg,current)
        if not record:
            record = DemandForecast(product_id=p.id, day=day,
                                    data=dict(variants=x["variants"], expected=x["expected"], trained=x["observed"] >= 7))
            db.add(record)
        if notify:
            previous = db.get(DemandForecast,(p.id,(current.date()-DAY).isoformat()))
            old = previous.data.get("signals",[]) if previous else []
            signals = {}
            if (x["change"] or 0) >= 20 and x["last"] == (current.date()-DAY).isoformat():
                signals["growth"] = f'спрос +{x["change"]}%'
            if x["missed"]:
                signals["short"] = f'риск дефицита {x["missed"]} шт.'
            if x["recommended"] and not x["overdue"] and x["reorder"] == day:
                signals["order"] = f'заказать {x["recommended"]} шт.'
            if x["overdue"]:
                signals["late"] = "проверьте срок поставки"
            record.data = {**record.data, "checked":True, "signals":list(signals)}
            fresh = [msg for key,msg in signals.items() if key not in old]
            if fresh:
                messages.append(p.name+" · "+", ".join(fresh))
    return owner, messages


def tick():
    with Session.begin() as db:
        lock(db)
        owner, messages = snapshot(db)
    # At most one attempt per day. Never hold the accounting lock over HTTP.
    if messages:
        data = urlencode(dict(chat_id=owner,text=("SelCheck · Закупки\n"+"\n".join(messages))[:4000])).encode()
        with urlopen("https://api.telegram.org/bot"+os.environ["BOT_TOKEN"]+"/sendMessage",
                     data=data,timeout=10) as response:
            response.read()


async def worker():
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception as exc:
            logging.getLogger(__name__).warning("Planning failed (%s)", type(exc).__name__)
        await asyncio.sleep(1800)

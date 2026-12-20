"""Private hourly rates and immutable shift snapshots."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN
from typing import Literal
from pydantic import BaseModel, Field
from .main import app, db, Request, HTTPException, require_admin, lock, check_day, log_change, today

CENT = Decimal("0.01")

def amount_for(row, rate):
    if rate is None or row.get("reason"):
        return None
    hours = Decimal(row["hours"])
    started, ended = row.get("started"), row.get("ended")
    if started and ended:
        exact = (Decimal(str((ended-started).total_seconds())) - Decimal(row.get("pause") or 0)*60)/3600
        if exact > 0 and exact.quantize(CENT, rounding=ROUND_HALF_EVEN) == hours:
            hours = exact
    return (hours * rate).quantize(CENT, rounding=ROUND_HALF_UP)

def add_financial_fields(c, rows, person, readonly=False, closed=None):
    visible = [r for r in rows if person == 1 or r["person_id"] == person]
    if not visible:
        return
    snapshots = {r["entry_id"]:r for r in c.execute(
        "SELECT entry_id,rate FROM shift_rate_snapshots WHERE entry_id=ANY(%s)",
        ([r["id"] for r in visible],)).fetchall()}
    for row in visible:
        rate = snapshots.get(row["id"],{}).get("rate")
        row["rate"] = rate
        row["amount"] = amount_for(row,rate)
        row["can_set_rate"] = bool(person==1 and not readonly and not row.get("reason")
            and (closed is None or row["work_date"]>closed) and row["work_date"]<=today())

class EntryVersion(BaseModel):
    id: int = Field(gt=0)
    revision: int = Field(gt=0)

class RateChange(BaseModel):
    person_id: int = Field(gt=0)
    object_id: int = Field(gt=0)
    work_date: date
    scope: Literal["day","site","default"]
    rate: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    entries: list[EntryVersion] = Field(min_length=1,max_length=500)

@app.post("/api/rates")
def set_rate(v:RateChange, request:Request):
    with db() as c:
        actor = require_admin(request,c)
        if request.headers.get("X-View-Only"):
            raise HTTPException(403,"Просмотр без изменений")
        closed = lock(c)
        check_day(v.work_date,closed)
        rows=c.execute("""SELECT t.id,t.revision,s.rate,s.event_id FROM timesheet t
            LEFT JOIN shift_rate_snapshots s ON s.entry_id=t.id
            WHERE t.person_id=%s AND t.object_id=%s AND t.work_date=%s
            AND t.deleted_at IS NULL AND t.reason IS NULL ORDER BY t.id FOR UPDATE OF t""",
            (v.person_id,v.object_id,v.work_date)).fetchall()
        if not rows or sorted((r["id"],r["revision"]) for r in rows)!=sorted((r.id,r.revision) for r in v.entries):
            raise HTTPException(409,"Записи изменились. Обновите сводку.")
        def event(scope,oid):
            return c.execute("""INSERT INTO rate_events(person_id,object_id,effective_on,scope,rate,actor)
                VALUES(%s,%s,%s,%s,%s,%s) RETURNING id""",
                (v.person_id,oid,v.work_date,scope,v.rate,actor)).fetchone()["id"]
        # Explicit correction of the selected day is always applied; persistent settings
        # only affect later inserted or explicitly moved shifts, not existing history.
        persistent_id=event(v.scope,None if v.scope=="default" else v.object_id) if v.scope!="day" else None
        eid=event("day",v.object_id)
        ids=[r["id"] for r in rows]
        c.execute("""INSERT INTO shift_rate_snapshots(entry_id,event_id,rate)
            SELECT unnest(%s::bigint[]),%s,%s ON CONFLICT(entry_id)
            DO UPDATE SET event_id=excluded.event_id,rate=excluded.rate""",(ids,eid,v.rate))
        c.execute("UPDATE timesheet SET revision=revision+1 WHERE id=ANY(%s)",(ids,))
        return log_change(c,actor,"Изменение ставки",rows,
            {"person_id":v.person_id,"object_id":v.object_id,"work_date":v.work_date,
             "scope":v.scope,"rate":v.rate,"entries":ids,"event_id":eid,"persistent_event_id":persistent_id})

from datetime import date
from decimal import Decimal
from uuid import UUID
from typing import Literal
from .main import app, db, Request, Response, HTTPException, identity, require_admin, today, lock, BaseModel, Field
from .rates import add_financial_fields


@app.get("/api/wallet")
def wallet(request:Request,response:Response,worker:int=0):
    response.headers["Cache-Control"]="private, no-store"
    with db() as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        me=identity(request,c)
        if worker and worker!=me:
            require_admin(request,c)
        who=worker or me
        people=c.execute("SELECT id,full_name FROM persons ORDER BY full_name").fetchall() if me==1 else []
        rows=c.execute("""SELECT t.id,t.person_id,t.work_date AS day,t.hours,t.approved_at,o.name,
                   d.started,d.ended,d.pause FROM timesheet t
                   JOIN objects o ON o.id=t.object_id LEFT JOIN crew_details d ON d.entry=t.id
                   WHERE t.person_id=%s AND t.deleted_at IS NULL AND NULLIF(t.reason,'') IS NULL
                   AND t.work_date<=%s ORDER BY t.work_date DESC,t.id DESC""",(who,today())).fetchall()
        add_financial_fields(c,rows,who,True)
        ops=[dict(day=r["day"],kind="shift" if r["approved_at"] else "pending",
                  amount=r["amount"],name=r["name"],hours=r["hours"],rate=r["rate"]) for r in rows]
        ops.extend(c.execute("SELECT day,kind,amount,note FROM worker_cash WHERE worker=%s ORDER BY day DESC,created_at DESC",(who,)).fetchall())
        return dict(worker=who,people=people,ops=ops,today=today())


class Cash(BaseModel):
    token:UUID
    worker:int=Field(gt=0)
    day:date
    kind:Literal["opening","payment","advance","bonus","adjust"]
    amount:Decimal=Field(max_digits=12,decimal_places=2)
    note:str=Field(max_length=180)


@app.post("/api/wallet")
def record(v:Cash,request:Request):
    with db() as c:
        actor=require_admin(request,c)
        lock(c)
        if v.day>today() or v.day.year<2000 or (v.kind in ("payment","advance","bonus") and v.amount<=0) or (v.kind=="adjust" and (not v.amount or not v.note.strip())):
            raise HTTPException(422,"Проверьте дату, сумму и основание корректировки")
        if not c.execute("SELECT id FROM persons WHERE id=%s",(v.worker,)).fetchone():
            raise HTTPException(404,"Сотрудник не найден")
        amount=-v.amount if v.kind in ("payment","advance") else v.amount
        args=(v.worker,v.day,v.kind,amount,v.note)
        old=c.execute("SELECT worker,day,kind,amount,note FROM worker_cash WHERE token=%s",(v.token,)).fetchone()
        if old:
            if tuple(old.values())!=args:
                raise HTTPException(409,"Повтор операции с другими данными")
            return {"ok":True}
        opening=c.execute("SELECT day FROM worker_cash WHERE worker=%s AND kind='opening'",(v.worker,)).fetchone()
        if (v.kind=="opening" and opening) or (v.kind!="opening" and (not opening or v.day<opening["day"])):
            raise HTTPException(409,"Сначала задайте один начальный остаток. Операции доступны с этой даты.")
        c.execute("INSERT INTO worker_cash(worker,day,kind,amount,note,actor,token) VALUES(%s,%s,%s,%s,%s,%s,%s)",(*args,actor,v.token))
        return {"ok":True}

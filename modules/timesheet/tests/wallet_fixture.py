"""Run only against the isolated December rates fixture. All writes roll back."""
import os
assert os.environ.get("WALLET_FIXTURE")=="20261220"
from backend import main, wallet as w
from pathlib import Path
from uuid import uuid4
from contextlib import nullcontext
from datetime import date
import hashlib
c=main.db()
try:
 c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
 c.execute(Path("backend/wallet.sql").read_text())
 w.db=lambda:nullcontext(c)
 def req(p):
    t=uuid4().hex
    if p:
        c.execute("INSERT INTO sessions(token_hash,person_id,expires_at) VALUES(%s,%s,now()+interval '1 minute')",(hashlib.sha256(t.encode()).hexdigest(),p))
    return main.Request({"type":"http","method":"GET","headers":[(b"cookie",("session="+t).encode())]})
 def read(r,i=0):return w.wallet(r,main.Response(),i)
 def denied(fn,code):
    try:fn()
    except main.HTTPException as e:assert e.status_code==code,e
    else:raise AssertionError()
 a,b,d=req(1),req(2),req(3)
 denied(lambda:read(req(None)),401)
 denied(lambda:read(b,3),403)
 def op(k,n):return w.Cash(token=uuid4(),worker=2,day=date(2026,12,15),kind=k,amount=n,note="test")
 o=op("opening",1000)
 denied(lambda:w.record(o,b),403)
 w.record(o,a)
 denied(lambda:w.record(op("opening",0),a),409)
 v=op("payment",200)
 w.record(v,a);w.record(v,a)
 c.execute("UPDATE timesheet SET approved_at=now(),approved_by=1 WHERE id in (1,2)")
 x=read(b)
 assert x["people"]==[] and x["ops"]==read(a,2)["ops"]
 assert not any(i.get("note")=="test" for i in read(d)["ops"])
 assert sum(i["amount"] for i in x["ops"] if i["kind"]!="pending" and i["day"]>=o.day)==2200
 assert any(i["amount"]==None and i["kind"]=="shift" for i in x["ops"])
 assert any(i["kind"]=="pending" for i in x["ops"])
 print("PASS wallet access, approved, pending, missing, carry, payment, replay")
finally:
 c.rollback()
 c.close()

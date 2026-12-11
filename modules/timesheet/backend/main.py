import os, hashlib, hmac, secrets
from datetime import date
from decimal import Decimal
import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
app=FastAPI()
def db(): return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)
def identity(request, c):
    token=request.cookies.get("session","")
    r=c.execute("SELECT person_id FROM sessions WHERE token_hash=%s AND expires_at>now()", (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
    if not r: raise HTTPException(401,"Войдите в систему")
    return r["person_id"]
def responsible(c,p,o):
    return bool(c.execute("SELECT 1 FROM object_responsibles WHERE person_id=%s AND object_id=%s",(p,o)).fetchone())
class Login(BaseModel):
    username:str
    password:str
class Entry(BaseModel):
    person_id:int
    object_id:int
    work_date:date
    hours:Decimal=Field(gt=0,le=24,max_digits=4,decimal_places=2)
@app.post("/api/login")
def login(v:Login,response:Response):
    with db() as c:
        r=c.execute("SELECT * FROM accounts WHERE username=%s",(v.username,)).fetchone()
        if not r or not hmac.compare_digest(r["password_hash"],hashlib.scrypt(v.password.encode(),salt=bytes.fromhex(r["salt"]),n=16384,r=8,p=1).hex()): raise HTTPException(401,"Неверный логин или пароль")
        t=secrets.token_urlsafe(32)
        c.execute("INSERT INTO sessions(token_hash,person_id,expires_at) VALUES(%s,%s,now()+interval '7 days')",(hashlib.sha256(t.encode()).hexdigest(),r["person_id"]))
        response.set_cookie("session",t,httponly=True,secure=os.getenv("COOKIE_SECURE","true")=="true",samesite="strict",max_age=604800)
        return {"ok":True}
@app.post("/api/logout")
def logout(request:Request,response:Response):
    with db() as c: c.execute("DELETE FROM sessions WHERE token_hash=%s",(hashlib.sha256(request.cookies.get("session","").encode()).hexdigest(),))
    response.delete_cookie("session")
    return {"ok":True}
@app.get("/api/context")
def context(request:Request):
    with db() as c:
        p=identity(request,c)
        managed=c.execute("SELECT object_id FROM object_responsibles WHERE person_id=%s",(p,)).fetchall()
        return {"me":c.execute("SELECT * FROM persons WHERE id=%s",(p,)).fetchone(),"objects":c.execute("SELECT * FROM objects ORDER BY name").fetchall(),"managed":[r["object_id"] for r in managed],"people":c.execute("SELECT * FROM persons ORDER BY full_name").fetchall() if managed else []}
@app.get("/api/entries")
def entries(request:Request,review:bool=False):
    with db() as c:
        p=identity(request,c)
        return c.execute("SELECT t.*,p.full_name,o.name AS object_name FROM timesheet t JOIN persons p ON p.id=t.person_id JOIN objects o ON o.id=t.object_id WHERE "+("EXISTS (SELECT 1 FROM object_responsibles r WHERE r.object_id=t.object_id AND r.person_id=%s)" if review else "t.person_id=%s")+" ORDER BY work_date DESC,t.id DESC",(p,)).fetchall()
@app.post("/api/entries")
def add(v:Entry,request:Request):
    with db() as c:
        p=identity(request,c)
        if p!=v.person_id and not responsible(c,p,v.object_id): raise HTTPException(403)
        if not c.execute("SELECT 1 FROM persons WHERE id=%s",(v.person_id,)).fetchone() or not c.execute("SELECT 1 FROM objects WHERE id=%s",(v.object_id,)).fetchone(): raise HTTPException(400,"Неизвестный объект или человек")
        c.execute("INSERT INTO timesheet(person_id,object_id,work_date,hours,created_by) VALUES(%s,%s,%s,%s,%s)",(v.person_id,v.object_id,v.work_date,v.hours,p))
        return {"ok":True}
@app.post("/api/entries/{entry_id}/approve")
def approve(entry_id:int,request:Request):
    with db() as c:
        p=identity(request,c)
        r=c.execute("UPDATE timesheet t SET approved_by=%s,approved_at=now() WHERE id=%s AND approved_at IS NULL AND EXISTS(SELECT 1 FROM object_responsibles r WHERE r.object_id=t.object_id AND r.person_id=%s) RETURNING id",(p,entry_id,p)).fetchone()
        if not r: raise HTTPException(403,"Нет доступа или запись уже подтверждена")
        return {"ok":True}
@app.put("/api/entries/{entry_id}")
def edit(entry_id:int,v:Entry,request:Request):
    with db() as c:
        p=identity(request,c)
        if v.person_id!=p: raise HTTPException(403)
        r=c.execute("UPDATE timesheet SET object_id=%s,work_date=%s,hours=%s WHERE id=%s AND person_id=%s AND approved_at IS NULL RETURNING id",(v.object_id,v.work_date,v.hours,entry_id,p)).fetchone()
        if not r: raise HTTPException(403)
        return {"ok":True}
@app.delete("/api/entries/{entry_id}")
def delete_entry(entry_id:int,request:Request):
    with db() as c:
        p=identity(request,c)
        r=c.execute("DELETE FROM timesheet t WHERE id=%s AND ((person_id=%s AND approved_at IS NULL) OR EXISTS(SELECT 1 FROM object_responsibles r WHERE r.object_id=t.object_id AND r.person_id=%s)) RETURNING id",(entry_id,p,p)).fetchone()
        if not r: raise HTTPException(403,"Нет доступа к удалению записи")
        return {"ok":True}
app.mount("/",StaticFiles(directory="/app/frontend",html=True),name="frontend")

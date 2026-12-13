import hashlib, secrets, hmac
from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, Field
from .main import app, db, session_owner, log_change


def hashed(value):
    return hashlib.sha256(value.encode()).hexdigest()


def viewer(request, c, owner):
    token = request.headers.get("X-View-Only")
    if not token:
        return owner
    if owner != 1 or request.method != "GET" or request.url.path not in {
        "/api/context", "/api/team", "/api/entries", "/api/week"
    }:
        raise HTTPException(403,"Просмотр без изменений")
    grant=c.execute("""SELECT target FROM view_grants WHERE token_hash=%s
        AND session_hash=%s AND until_at>clock_timestamp()""",
        (hashed(token),hashed(request.cookies.get("session","")))).fetchone()
    if not grant:
        raise HTTPException(410,"Просмотр завершён")
    return grant["target"]


class ViewRequest(BaseModel):
    target:int
    password:str=Field(max_length=128)
    current:str=Field(default="",max_length=256)


def matches(value,salt,digest):
    return hmac.compare_digest(digest,hashlib.scrypt(value.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex())


@app.post("/api/view")
def start_view(v:ViewRequest,request:Request,response:Response):
    response.headers["Cache-Control"]="no-store"
    with db() as c:
        p=session_owner(request,c)
        if p!=1 or request.headers.get("X-View-Only"):
            raise HTTPException(403)
        if v.target==p or not c.execute("SELECT id FROM persons WHERE id=%s",(v.target,)).fetchone():
            raise HTTPException(422,"Выберите сотрудника")
        c.execute("INSERT INTO view_key(owner_id) VALUES(1) ON CONFLICT DO NOTHING")
        key=c.execute("SELECT *,retry_after>now() AS blocked FROM view_key WHERE owner_id=1 FOR UPDATE").fetchone()
        if key["blocked"]:
            raise HTTPException(429,"Повторите через 10 минут")
        if key["digest"]:
            valid=matches(v.password,key["salt"],key["digest"])
        else:
            acc=c.execute("SELECT salt,password_hash FROM accounts WHERE person_id=1").fetchone()
            valid=acc and matches(v.current,acc["salt"],acc["password_hash"])
            if valid:
                if len(v.password.strip())<12 or v.current==v.password:
                    raise HTTPException(422,"Нужен отдельный пароль от 12 символов")
                salt=secrets.token_bytes(16)
                digest=hashlib.scrypt(v.password.encode(),salt=salt,n=16384,r=8,p=1).hex()
                c.execute("UPDATE view_key SET salt=%s,digest=%s WHERE owner_id=1",(salt.hex(),digest))
        if not valid:
            c.execute("""UPDATE view_key SET failures=mod(failures+1,5),
                retry_after=CASE WHEN failures>=4 THEN now()+interval '10 minutes' END WHERE owner_id=1""")
        else:
            c.execute("UPDATE view_key SET failures=0,retry_after=NULL WHERE owner_id=1")
            token=secrets.token_urlsafe(32)
            c.execute("DELETE FROM view_grants WHERE until_at<=now()")
            c.execute("INSERT INTO view_grants VALUES(%s,%s,%s,now()+interval '15 minutes')",
                      (hashed(token),hashed(request.cookies["session"]),v.target))
            log_change(c,p,"Начало просмотра",None,{"person_id":v.target})
            return {"token":token}
    raise HTTPException(403,"Проверьте пароль")


@app.post("/api/view/exit")
def exit_view(request:Request):
    with db() as c:
        p=session_owner(request,c)
        row=c.execute("DELETE FROM view_grants WHERE token_hash=%s AND session_hash=%s RETURNING target",
            (hashed(request.headers.get("X-View-Only","")),hashed(request.cookies["session"]))).fetchone()
        if row:
            log_change(c,p,"Выход из просмотра",None,{"person_id":row["target"]})
    return {"ok":True}

from datetime import date,timedelta
from calendar import monthrange
from typing import Literal
from .main import app, db, identity, today, Request, HTTPException, Response
from .teams import catalog,powers,member,opened
from .rates import add_financial_fields

@app.get("/api/week")
def week(request:Request,response:Response,day:date|None=None,site:int=0,mode:Literal["week","month"]="week"):
    response.headers["Cache-Control"]="private, no-store"
    with db() as c:
        p=identity(request,c)
        anchor=day or today()
        if not date(2000,1,1)<=anchor<=date(2099,12,31):
            raise HTTPException(422,"Проверьте дату")
        first=anchor-timedelta(days=anchor.weekday()) if mode=="week" else anchor.replace(day=1)
        end=first+timedelta(days=7 if mode=="week" else monthrange(first.year,first.month)[1])
        sites=catalog(c,p)
        level=(c.execute("SELECT lvl FROM crew_visibility WHERE worker=%s",(p,)).fetchone() or {"lvl":1})["lvl"]
        available=[s['id'] for s in sites]
        historical=c.execute("""SELECT DISTINCT o.id,o.name,true AS closed FROM timesheet t JOIN objects o ON o.id=t.object_id
            WHERE t.person_id=%s AND t.deleted_at IS NULL AND t.object_id<>ALL(%s) ORDER BY o.name""",(p,available)).fetchall() if available else c.execute("""SELECT DISTINCT o.id,o.name,true AS closed FROM timesheet t JOIN objects o ON o.id=t.object_id WHERE t.person_id=%s AND t.deleted_at IS NULL ORDER BY o.name""",(p,)).fetchall()
        sites=sites+historical
        if site and site not in [s["id"] for s in sites]:
            raise HTTPException(403,"Нет доступа к объекту")
        rights={o:powers(c,p,o) for o in available}
        scope=[o for o in available if p==1 or level==3 or "check" in rights[o]]
        entries=c.execute("""SELECT t.id,t.person_id,t.object_id,t.work_date,t.hours,t.approved_at,t.reason,t.revision,
            u.full_name,o.name,d.started,d.ended,d.pause,d.reviewer,d.note
            FROM timesheet t JOIN objects o ON o.id=t.object_id JOIN persons u ON u.id=t.person_id
            LEFT JOIN crew_details d ON d.entry=t.id
            WHERE t.deleted_at IS NULL AND t.work_date>=%s AND t.work_date<%s
            AND (%s=0 OR t.object_id=%s)
            AND (t.person_id=%s OR %s=1 OR (t.object_id=ANY(%s)
            AND EXISTS(SELECT 1 FROM crew_members m WHERE m.site=t.object_id AND m.worker=t.person_id)))
            ORDER BY work_date,t.id""",(first,end,site,site,p,p,scope)).fetchall()
        closed=c.execute("SELECT closed FROM sheet_policy").fetchone()["closed"]
        readonly=bool(request.headers.get("X-View-Only"))
        add_financial_fields(c,entries,p,readonly,closed)
        names={}
        for e in entries:
            oid=e["object_id"]; own=e["person_id"]==p; active=not readonly and (not closed or e["work_date"]>closed)
            pending=not e["reason"] and not e["approved_at"]; rr=rights.get(oid,[])
            e["can_edit"]=bool(active and own and not e["approved_at"] and opened(c,oid) and member(c,p,oid))
            e["can_delete"]=bool(active and (own or p==1) and not e["approved_at"])
            e["can_approve"]=bool(active and p==1 and pending)
            e["can_reject"]=bool(active and p==1 and not e["reason"])
            e["can_check"]=bool(active and p!=1 and pending and not e["reviewer"] and "check" in rr and (not own or "lead" in rr))
            names[e["person_id"]]=e["full_name"]
        people=[{"id":i,"full_name":n} for i,n in sorted(names.items(),key=lambda x:x[1])]
        if not people: people=[c.execute("SELECT id,full_name FROM persons WHERE id=%s",(p,)).fetchone()]
        disputes=[]
        if p==1 and not readonly:
            disputes=c.execute("""SELECT d.id,d.site,d.worker,d.started,d.stopped,d.reason,
                u.full_name,o.name FROM crew_disputes d
                JOIN persons u ON d.worker=u.id JOIN objects o ON d.site=o.id
                WHERE d.resolved IS NULL ORDER BY d.started,d.id""").fetchall()
        return dict(disputes=disputes,monday=first,start=first,end=end-timedelta(days=1),mode=mode,today=today(),people=people,sites=sites,entries=entries,me=p,view_only=readonly)

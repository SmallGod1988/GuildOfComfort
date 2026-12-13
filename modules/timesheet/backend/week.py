from datetime import date,timedelta
from .main import app, db, identity, today, Request, HTTPException
from .teams import catalog,powers


@app.get("/api/week")
def week(request:Request,day:date|None=None,site:int=0):
    with db() as c:
        p=identity(request,c)
        monday=day or today()
        monday-=timedelta(days=monday.weekday())
        if not date(2000,1,1)<=monday<=date(2099,12,31):
            raise HTTPException(422,"Проверьте дату")
        end=monday+timedelta(days=7)
        sites=catalog(c,p)
        available=[s['id'] for s in sites]
        if site and site not in available:
            raise HTTPException(403)
        level=(c.execute("SELECT lvl FROM crew_visibility WHERE worker=%s",(p,)).fetchone() or {"lvl":1})["lvl"]
        scope=[o for o in available if (not site or site==o) and
               (p==1 or level==3 or "check" in powers(c,p,o))]
        people=c.execute("""SELECT id,full_name FROM persons u
            WHERE (%s=1 AND %s=0) OR (id=%s AND %s=0)
            OR EXISTS(SELECT 1 FROM crew_members m WHERE m.worker=u.id AND
             (m.site=ANY(%s) OR (m.worker=%s AND m.site=%s)))
            ORDER BY full_name,id""",(p,site,p,site,scope,p,site)).fetchall()
        entries=c.execute("""SELECT t.person_id,t.work_date,t.hours,t.approved_at,t.reason,
            o.name,d.started,d.ended,d.pause,d.reviewer
            FROM timesheet t JOIN objects o ON o.id=t.object_id
            LEFT JOIN crew_details d ON d.entry=t.id
            WHERE t.deleted_at IS NULL AND t.work_date>=%s AND t.work_date<%s
            AND (%s=0 OR t.object_id=%s)
            AND (t.person_id=%s OR %s=1 OR (t.object_id=ANY(%s)
            AND EXISTS(SELECT 1 FROM crew_members m WHERE m.site=t.object_id AND m.worker=t.person_id)))
            ORDER BY work_date,t.id""",(monday,end,site,site,p,p,scope)).fetchall()
        missing={e["person_id"] for e in entries}-{x["id"] for x in people}
        if missing:
            people+=c.execute("SELECT id,full_name FROM persons WHERE id=ANY(%s) ORDER BY full_name",(list(missing),)).fetchall()
        return dict(monday=monday,today=today(),people=people,sites=sites,entries=entries)

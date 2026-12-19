# Imported after the shared timesheet helpers have been defined.
from typing import Literal
from .main import (app, db, lock, today, identity, require_admin, log_change, validate,
                   Entry, HTTPException, Request, BaseModel, Field, datetime, timedelta, timezone, Decimal)
MSK = timezone(timedelta(hours=3))
Right = Literal['start','stop','write','check']

def require(ok, message='Нет прав на это действие'):
    if not ok:
        raise HTTPException(403,message)

def member(c,p,o):
    if p==1:
        return 2
    r=c.execute('SELECT lead FROM crew_members WHERE worker=%s AND site=%s',(p,o)).fetchone()
    return (2 if r['lead'] else 1) if r else 0

def opened(c,o):
    return not c.execute('SELECT 1 FROM crew_sites WHERE site=%s AND closed',(o,)).fetchone()

def powers(c,p,o):
    if member(c,p,o)==2:
        return ['start','stop','write','check','lead']
    return [x['right_name'] for x in c.execute('''SELECT DISTINCT unnest(rights) right_name
      FROM crew_grants g JOIN crew_members m ON m.worker=g.issuer AND m.site=g.site AND m.lead
      JOIN crew_members t ON t.worker=g.worker AND t.site=g.site
      WHERE g.site=%s AND g.worker=%s AND until_at>clock_timestamp()''',(o,p))]

def authorize(c,p,t,o,right):
    require(opened(c,o) and member(c,t,o) and (p==t or right in powers(c,p,o)))

def catalog(c,p):
    return c.execute("""SELECT o.*,s.lat,s.lon,coalesce(s.closed,false) closed,
      coalesce(m.lead,false) lead,h.last_day
      FROM objects o LEFT JOIN crew_sites s ON s.site=o.id
      LEFT JOIN crew_members m ON m.site=o.id AND m.worker=%s
      LEFT JOIN crew_runs r ON r.site=o.id AND r.worker=%s
      LEFT JOIN LATERAL (
        SELECT coalesce((d.ended AT TIME ZONE 'Europe/Moscow')::date,t.work_date) last_day,
          coalesce(d.ended,t.created_at) last_moment,t.id last_id
        FROM timesheet t LEFT JOIN crew_details d ON d.entry=t.id
        WHERE t.object_id=o.id AND t.person_id=%s AND t.deleted_at IS NULL AND t.reason IS NULL
        ORDER BY last_day DESC,last_moment DESC,last_id DESC LIMIT 1
      ) h ON true
      WHERE %s=1 OR (m.worker IS NOT NULL AND NOT coalesce(s.closed,false))
      ORDER BY coalesce(s.closed,false),(r.worker IS NOT NULL) DESC,
        h.last_day DESC NULLS LAST,h.last_moment DESC NULLS LAST,h.last_id DESC NULLS LAST,
        lower(o.name),o.name,o.id""",(p,p,p,p)).fetchall()

class Change(BaseModel):
    site:int
    worker:int
    action:Literal['assign','add_member','visibility','site','delegate','revoke','duty','start','stop','cancel','ack','check','manual','resolve']
    value:int=0
    revision:int=0
    rights:list[Right]=[]
    until:datetime|None=None
    started:datetime|None=None
    ended:datetime|None=None
    pause:int=Field(default=0,ge=0,lt=1440)
    note:str=Field(default='',max_length=300)
    lat:float|None=Field(default=None,ge=-90,le=90)
    lon:float|None=Field(default=None,ge=-180,le=180)

@app.get('/api/team')
def team(request:Request,site:int=0):
    with db() as c:
        p=identity(request,c)
        sites=catalog(c,p)
        mine=c.execute('SELECT r.*,o.name FROM crew_runs r JOIN objects o ON o.id=r.site WHERE worker=%s',(p,)).fetchone()
        result=dict(me=p,sites=sites,mine=mine,now=datetime.now(MSK))
        if p==1:
            result["disputes"]=c.execute("SELECT d.*,u.full_name,o.name FROM crew_disputes d JOIN persons u ON d.worker=u.id JOIN objects o ON d.site=o.id WHERE d.resolved IS NULL ORDER BY started").fetchall()
        if not site:
            return result
        require(any(s['id']==site for s in sites))
        rights=powers(c,p,site)
        lvl=(c.execute('SELECT lvl FROM crew_visibility WHERE worker=%s',(p,)).fetchone() or {'lvl':1})['lvl']
        result.update(rights=rights,lvl=lvl,people=[],grants=[],entries=[])
        if lvl>=2:
            result['summary']=c.execute("SELECT m.site,count(*) total,count(r.worker) running FROM crew_members m LEFT JOIN crew_runs r ON r.worker=m.worker AND r.site=m.site WHERE m.site=ANY(%s) GROUP BY m.site",([s['id'] for s in sites],)).fetchall()
        if lvl or rights:
            people=c.execute('''SELECT u.id,u.full_name,m.lead,coalesce(v.lvl,1) lvl,
               r.started,r.site active FROM persons u LEFT JOIN crew_members m ON m.worker=u.id AND m.site=%s
               LEFT JOIN crew_visibility v ON v.worker=u.id LEFT JOIN crew_runs r ON r.worker=u.id
               WHERE m.worker IS NOT NULL OR %s=1 ORDER BY u.full_name''',(site,p)).fetchall()
            for u in people:
                if p!=1:
                    u.pop('lvl')
                if u['active']!=site or (not rights and lvl<3 and u['id']!=p):
                    u.pop('started')
                active_site=u.pop('active')
                u['status']='На смене' if active_site==site else 'Вне смены'
                if 'start' in rights and active_site and active_site!=site:
                    u['status']='На другом объекте'
            result['people']=people
        if 'lead' in rights:
            result['grants']=c.execute('SELECT worker,rights,until_at FROM crew_grants WHERE site=%s AND issuer=%s AND until_at>now()',(site,p)).fetchall()
        if rights or lvl:
            result['duty']=c.execute('SELECT worker FROM crew_duty WHERE site=%s AND day=%s',(site,today())).fetchone()
        if 'lead' in rights:
            result['my_checks']=c.execute('''SELECT t.id,t.hours,t.work_date,t.revision,d.started,d.ended,d.pause
              FROM timesheet t LEFT JOIN crew_details d ON d.entry=t.id
              WHERE t.object_id=%s AND t.person_id=%s AND t.deleted_at IS NULL
              AND t.reason IS NULL AND t.approved_at IS NULL AND (d.reviewer IS NULL OR %s=1)
              AND t.work_date>COALESCE((SELECT closed FROM sheet_policy),'-infinity'::date)
              ORDER BY work_date DESC,t.id DESC''',(site,p,p)).fetchall()
        if 'check' in rights or lvl==3:
            result['entries']=c.execute('''SELECT t.id,t.person_id,t.hours,t.work_date,t.approved_at,t.revision,d.reviewer
              FROM timesheet t JOIN crew_members m ON t.person_id=m.worker AND m.site=t.object_id
              LEFT JOIN crew_details d ON d.entry=t.id WHERE t.object_id=%s AND t.deleted_at IS NULL AND t.reason IS NULL
              ORDER BY work_date DESC,t.id DESC LIMIT 100''',(site,)).fetchall()
        return result

@app.post('/api/team')
def change(v:Change,request:Request):
    with db() as c:
        p=identity(request,c)
        closed=lock(c)
        return apply_change(c,p,closed,v,request,datetime.now(MSK))


class Selected(BaseModel):
    worker: int
    started: datetime | None = None


class Batch(BaseModel):
    site: int
    action: Literal['start','stop']
    workers: list[Selected] = Field(min_length=1,max_length=150)
    pause: int = Field(default=0,ge=0,lt=1440)
    note: str = Field(default='',max_length=300)


@app.post('/api/team/batch')
def batch(v:Batch,request:Request):
    with db() as c:
        p=identity(request,c)
        closed=lock(c)
        require(v.action in powers(c,p,v.site) and opened(c,v.site))
        ids={item.worker for item in v.workers}
        if len(ids)!=len(v.workers):
            raise HTTPException(422,'Выберите сотрудников без повторов.')
        # All rows share the same transaction, time and normal shift checks.
        at=datetime.now(MSK)
        for item in v.workers:
            require(c.execute('SELECT 1 FROM crew_members WHERE site=%s AND worker=%s',
                              (v.site,item.worker)).fetchone())
            operation=Change(site=v.site,worker=item.worker,action=v.action,
                             started=item.started,pause=v.pause,note=v.note)
            apply_change(c,p,closed,operation,request,at)
        return {'count':len(ids),'at':at}


def apply_change(c,p,closed,v,request,now):
    o,t,a=v.site,v.worker,v.action
    require(c.execute('SELECT 1 FROM objects WHERE id=%s',(o,)).fetchone())
    require(c.execute('SELECT 1 FROM persons WHERE id=%s',(t,)).fetchone())
    r=c.execute('SELECT * FROM crew_runs WHERE worker=%s',(t,)).fetchone()
    before=None
    if a=='resolve':
        require_admin(request,c)
        require(v.note.strip() and c.execute("UPDATE crew_disputes SET resolved=%s WHERE id=%s AND worker=%s AND site=%s AND resolved IS NULL RETURNING id",(v.note,v.value,t,o)).fetchone())
    elif a=='add_member':
        require_admin(request,c)
        require(opened(c,o),'Объект закрыт')
        saved=c.execute('INSERT INTO crew_members(site,worker,lead) VALUES(%s,%s,false) ON CONFLICT(site,worker) DO NOTHING RETURNING worker',(o,t)).fetchone()
        if not saved:
            raise HTTPException(409,'Сотрудник уже назначен на объект. Обновите список.')
    elif a in ('assign' ,'visibility','site'):
        require_admin(request,c)
        if a=='assign':
            require(v.value in (0,1,2))
            if v.value==0 and r and r["site"]==o:
                raise HTTPException(409,"У сотрудника активная смена. Сначала завершите или отмените её, затем снимите доступ.")
            before=c.execute('SELECT * FROM crew_members WHERE site=%s AND worker=%s',(o,t)).fetchone()
            if not before or v.value!=1+int(before['lead']):
                c.execute('DELETE FROM crew_grants WHERE site=%s AND (issuer=%s OR worker=%s)',(o,t,t))
                c.execute('DELETE FROM crew_duty WHERE site=%s AND worker=%s AND day>=%s',(o,t,today()))
            c.execute('DELETE FROM crew_members WHERE site=%s AND worker=%s',(o,t))
            if v.value:
                c.execute('INSERT INTO crew_members VALUES(%s,%s,%s)',(o,t,v.value==2))
        elif a=='visibility':
            require(v.value in range(4))
            c.execute('INSERT INTO crew_visibility VALUES(%s,%s) ON CONFLICT(worker) DO UPDATE SET lvl=excluded.lvl',(t,v.value))
        else:
            require((v.lat is None)==(v.lon is None))
            if v.value and c.execute("SELECT 1 FROM crew_runs WHERE site=%s LIMIT 1",(o,)).fetchone():
                raise HTTPException(409,"На объекте есть активные смены. Сначала завершите их.")
            c.execute('INSERT INTO crew_sites VALUES(%s,%s,%s,%s) ON CONFLICT(site) DO UPDATE SET closed=excluded.closed,lat=excluded.lat,lon=excluded.lon',(o,bool(v.value),v.lat,v.lon))
            if v.value:
                c.execute('DELETE FROM crew_grants WHERE site=%s',(o,))
    elif a in ('delegate','revoke','duty'):
        require(member(c,p,o)==2 and opened(c,o))
        if a=='duty':
            require(member(c,t,o)==2)
            c.execute('INSERT INTO crew_duty VALUES(%s,%s,%s) ON CONFLICT(site,day) DO UPDATE SET worker=excluded.worker',(o,today(),t))
        else:
            c.execute('DELETE FROM crew_grants WHERE site=%s AND issuer=%s AND worker=%s',(o,p,t))
            if a=='delegate':
                require(member(c,t,o)==1 and v.rights and v.until and v.until.tzinfo and v.until>datetime.now(MSK))
                c.execute('INSERT INTO crew_grants VALUES(%s,%s,%s,%s,%s)',(o,p,t,v.rights,v.until))
    elif a=='check':
        rights=powers(c,p,o)
        require('check' in rights and member(c,t,o) and (p!=t or 'lead' in rights))
        row=c.execute('''SELECT work_date FROM timesheet WHERE id=%s AND person_id=%s
          AND object_id=%s AND revision=%s AND deleted_at IS NULL AND approved_at IS NULL
          AND reason IS NULL FOR UPDATE''',(v.value,t,o,v.revision)).fetchone()
        if not row:
            raise HTTPException(409,'Запись изменилась. Обновите список.')
        if closed and row['work_date']<=closed:
            raise HTTPException(409,'Период закрыт')
        saved=c.execute('''INSERT INTO crew_details(entry,reviewer) VALUES(%s,%s)
          ON CONFLICT(entry) DO UPDATE SET reviewer=excluded.reviewer
          WHERE crew_details.reviewer IS NULL RETURNING entry''',(v.value,p)).fetchone()
        if not saved:
            raise HTTPException(409,'Запись уже проверена. Обновите список.')
    elif a=='start':
        authorize(c,p,t,o,'start')
        if r:
            raise HTTPException(409,'Смена уже идёт')
        start=v.started or now
        if not start.tzinfo or start>now:
            raise HTTPException(422,'Укажите время начала не позже текущего времени МСК')
        if now-start>=timedelta(hours=24):
            raise HTTPException(422,'Смена длится 24 часа или больше. Внесите завершённую смену вручную.')
        if closed and start.astimezone(MSK).date()<=closed:
            raise HTTPException(409,'Период закрыт')
        if c.execute('''SELECT 1 FROM crew_details d JOIN timesheet t ON t.id=d.entry
          WHERE t.person_id=%s AND t.deleted_at IS NULL AND d.started<%s AND d.ended>%s''',(t,now,start)).fetchone():
            raise HTTPException(409,'Смена пересекается с записанным временем')
        c.execute('INSERT INTO crew_runs(worker,site,starter,started) VALUES(%s,%s,%s,%s)',(t,o,p,start))
    else:
        if a=='manual':
            authorize(c,p,t,o,'write')
            require(v.started and v.ended and v.started.tzinfo and v.ended.tzinfo)
            start,end=v.started,v.ended
            if r and end>r['started']:
                raise HTTPException(409,'Сначала завершите активную смену')
        else:
            if not r or r['site']!=o or r['started']!=v.started:
                raise HTTPException(409,'Смена изменилась. Обновите страницу.')
            before=r
            if p!=t:
                authorize(c,p,t,o,'stop')
            start,end=r['started'],v.ended or now
            if a=='ack':
                require(p==t)
                c.execute('UPDATE crew_runs SET acknowledged=true WHERE worker=%s',(t,))
            else:
                c.execute('DELETE FROM crew_runs WHERE worker=%s',(t,))
            if a=='cancel' and now-start>=timedelta(minutes=5) and not v.note.strip():
                raise HTTPException(422,'Укажите причину отмены')
            if a=='cancel' and (now-start>timedelta(hours=1) or p==t!=r['starter']):
                c.execute('INSERT INTO crew_disputes(site,worker,started,reason) VALUES(%s,%s,%s,%s)',(o,t,start,v.note or 'Оспорен запуск'))
        if a in ('stop','manual'):
            if a=='stop' and end-start>timedelta(hours=16) and not v.note.strip():
                raise HTTPException(422,'Больше 16 часов. Уточните окончание смены и укажите причину.')
            if not start<end<=now or end-start>timedelta(hours=24):
                raise HTTPException(422,'Проверьте время начала и окончания')
            hours=round(Decimal(str((end-start).total_seconds()-60*v.pause))/3600,2)
            if hours<=0:
                raise HTTPException(422,'Смена короче минуты или перерыв слишком большой. Проверьте время или отмените ошибочный запуск.')
            day=start.astimezone(MSK).date()
            validate(c,Entry(person_id=t,object_id=o,work_date=day,hours=hours),closed)
            if c.execute('''SELECT 1 FROM crew_details d JOIN timesheet t ON t.id=d.entry
              WHERE t.person_id=%s AND t.deleted_at IS NULL AND d.started<%s AND d.ended>%s''',(t,end,start)).fetchone():
                raise HTTPException(409,'Смена пересекается с записанным временем')
            if c.execute('SELECT 1 FROM timesheet WHERE person_id=%s AND object_id=%s AND work_date=%s AND hours=%s AND deleted_at IS NULL AND id NOT IN (SELECT entry FROM crew_details WHERE started IS NOT NULL)',(t,o,day,hours)).fetchone():
                raise HTTPException(409,'Такие часы уже введены вручную. Сверьте записи перед отправкой.')
            entry=c.execute('INSERT INTO timesheet(person_id,object_id,work_date,hours,created_by) VALUES(%s,%s,%s,%s,%s) RETURNING id',(t,o,day,hours,p)).fetchone()
            c.execute('INSERT INTO crew_details(entry,started,ended,pause,starter,note) VALUES(%s,%s,%s,%s,%s,%s)',(entry['id'],start,end,v.pause,r['starter'] if a=='stop' else p,v.note))
    return log_change(c,p,'crew.'+a,before,v.model_dump())

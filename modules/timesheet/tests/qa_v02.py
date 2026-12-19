import os,json,uuid,time,threading,urllib.request,urllib.error,hashlib,secrets,io
from datetime import datetime,timedelta,timezone
from concurrent.futures import ThreadPoolExecutor
import psycopg,uvicorn
from psycopg.rows import dict_row
from backend.main import app
assert '@qa-db:' in os.environ['DATABASE_URL']
server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=8000,log_level='critical',access_log=False))
threading.Thread(target=server.run,daemon=True).start()
for i in range(50):
 if server.started:break
 time.sleep(.1)
assert server.started
URL='http://127.0.0.1:8000'
MSK=timezone(timedelta(hours=3)); password='QA_ISOLATED_20261219'
salt=secrets.token_bytes(16); digest=hashlib.scrypt(password.encode(),salt=salt,n=16384,r=8,p=1).hex()
cookies={}
def sql(q,p=(),fetch=False):
 with psycopg.connect(os.environ['DATABASE_URL'],row_factory=dict_row) as c:
  r=c.execute(q,p);return r.fetchall() if fetch else None
def req(actor,method,path,body=None,expect=200,headers=None):
 h={'Content-Type':'application/json'}
 if actor is not None:h['Cookie']=cookies[actor]
 if headers:h.update(headers)
 r=urllib.request.Request(URL+path,method=method,headers=h,data=None if body is None else json.dumps(body).encode())
 try:
  x=urllib.request.urlopen(r,timeout=10);status=x.status;data=x.read();hdr=x.headers
 except urllib.error.HTTPError as e:status=e.code;data=e.read();hdr=e.headers
 try:data=json.loads(data)
 except:pass
 assert status==expect,(method,path,'expected',expect,'got',status,str(data)[:260])
 return data,hdr
def reset():
 sql('TRUNCATE persons,objects,sheet_policy RESTART IDENTITY CASCADE')
 sql('INSERT INTO sheet_policy DEFAULT VALUES')
 sql("INSERT INTO persons(id,full_name) VALUES(1,'QA owner'),(2,'QA worker'),(3,'QA lead'),(4,'QA lead2'),(5,'QA outside'),(6,'QA worker2')")
 sql("INSERT INTO objects(id,name) VALUES(1,'QA Alpha'),(2,'QA Beta')")
 sql("INSERT INTO crew_members(site,worker,lead) VALUES(1,1,true),(1,2,false),(1,3,true),(1,4,true),(1,6,false),(2,5,false),(2,2,false)")
 with psycopg.connect(os.environ['DATABASE_URL']) as c:
  for a in range(1,7):
   c.execute('INSERT INTO accounts VALUES(%s,%s,%s,%s)',(a,'qa'+str(a),salt.hex(),digest))
   t=secrets.token_urlsafe(24);c.execute("INSERT INTO sessions VALUES(%s,%s,now()+interval '1 hour')",(hashlib.sha256(t.encode()).hexdigest(),a));cookies[a]='session='+t
def get(a,path):return req(a,'GET',path)[0]
def change(a,action,worker=2,site=1,expect=200,**kw):return req(a,'POST','/api/team',dict(site=site,worker=worker,action=action,**kw),expect)[0]
def batch(a,action,workers,site=1,expect=200,**kw):return req(a,'POST','/api/team/batch',dict(site=site,action=action,workers=workers,**kw),expect)[0]
def dt(h=0,d=0): return datetime.now(MSK)-timedelta(days=d,hours=h)
def interval(d=1,h=8,m=0):
 day=dt(d=d).date();start=datetime.combine(day,datetime.min.time(),MSK)+timedelta(hours=8)
 return dict(started=start.isoformat(),ended=(start+timedelta(hours=h,minutes=m)).isoformat())
def day(d=1):return str(dt(d=d).date())
def raw(p=2,o=1,h=8,d=1,token=None):return dict(person_id=p,object_id=o,hours=h,work_date=day(d),token=token or str(uuid.uuid4()))
def add(a,p=2,o=1,h=8,d=1,expect=200,body=None):return req(a,'POST','/api/entries',body or raw(p,o,h,d),expect)[0]
def own(a):return get(a,'/api/entries')
def decision(a,action,e,expect=200,**kw):return req(a,'DELETE' if action=='delete' else 'POST','/api/entries/'+str(e['id'])+('' if action=='delete' else '/'+action),dict(revision=e['revision'],**kw),expect)[0]
def edit(a,e,h,expect=200,**kw):
 v=dict(person_id=e['person_id'],object_id=e['object_id'],work_date=e['work_date'],hours=h,revision=e['revision']);v.update(kw)
 return req(a,'PUT','/api/entries/'+str(e['id']),v,expect)[0]
def auth():
 req(None,'GET','/api/context',expect=401);req(None,'POST','/api/login',dict(username='qa2',password='wrong'),401)
 _,hdr=req(None,'POST','/api/login',dict(username='qa2',password=password));cookies[2]=hdr['Set-Cookie'].split(';')[0]
 assert get(2,'/api/context')['me']['id']==2;req(2,'GET','/api/admin',expect=403);get(1,'/api/admin')
def role():
 assert {s['id'] for s in get(5,'/api/context')['objects']}=={2};req(5,'GET','/api/team?site=1',expect=403)
 change(2,'start',worker=6,expect=403);change(2,'assign',worker=6,value=2,expect=403)
 change(1,'assign',worker=5,value=2)
 assert all('lead' in get(p,'/api/team?site=1')['rights'] for p in (3,4,5))
def timer():
 start=dt(h=2).replace(microsecond=0).isoformat();change(2,'start',started=start)
 mine=get(2,'/api/team')['mine'];assert datetime.fromisoformat(mine['started'])==datetime.fromisoformat(start)
 assert next(p for p in get(3,'/api/team?site=1')['people'] if p['id']==2)['started']==mine['started']
 change(2,'start',site=2,expect=409);end=(datetime.fromisoformat(start)+timedelta(hours=1,minutes=30)).isoformat()
 change(2,'stop',started=mine['started'],ended=end);assert get(2,'/api/team')['mine'] is None and float(own(2)[0]['hours'])==1.5
 change(2,'stop',started=start,ended=end,expect=409);assert len(own(2))==1
def group_start():
 s=dt(h=2).replace(microsecond=0).isoformat(); workers=[dict(worker=p,started=s) for p in (2,3,6)]
 batch(3,'start',workers);assert all(get(p,'/api/team')['mine'] for p in (2,3,6))
 batch(3,'stop',workers);assert all(get(p,'/api/team')['mine'] is None and len(own(p))==1 for p in (2,3,6))
def batch_atomic():
 batch(3,'start',[dict(worker=2),dict(worker=5)],expect=403);assert get(2,'/api/team')['mine'] is None
def cancel():
 s=dt(h=2).isoformat();change(3,'start',started=s);change(2,'cancel',started=s,expect=422);assert get(2,'/api/team')['mine']
 change(2,'cancel',started=s,note='mistake');assert get(2,'/api/team')['mine'] is None and not own(2)
 assert len(get(1,'/api/team')['disputes'])==1
def manual():
 i=interval();change(2,'manual',**i,pause=30);assert float(own(2)[0]['hours'])==7.5
 change(2,'manual',site=2,**i,expect=409);change(2,'manual',started=i['ended'],ended=i['started'],expect=422)
def duplicates():
 b=raw(h=8)
 with ThreadPoolExecutor(4) as pool:list(pool.map(lambda _:add(2,body=b),range(4)))
 assert len(own(2))==1;add(2,h=8,expect=409);add(2,h=12,o=2);add(2,h=5,o=2,expect=409)
 add(2,d=-1,expect=422)
def self_review():
 change(3,'manual',worker=3,**interval());e=own(3)[0];change(3,'check',worker=3,value=e['id'],revision=e['revision'])
 assert own(3)[0]['reviewer']==3;decision(3,'approve',own(3)[0],403);decision(1,'approve',own(3)[0])
def review():
 change(2,'manual',**interval());e=own(2)[0];change(3,'check',value=e['id'],revision=e['revision'])
 change(4,'check',value=e['id'],revision=e['revision'],expect=409);decision(1,'reject',e,reason='fix')
 e=own(2)[0];assert e['reason'] and e['reviewer'] is None;edit(2,e,7);assert own(2)[0]['reason'] is None;decision(1,'approve',own(2)[0]);decision(1,'delete',own(2)[0],409)
def batch_approve():
 add(2);add(3,p=3,h=6);a,b=own(2)[0],own(3)[0]
 payload={'items':[dict(id=a['id'],revision=a['revision']),dict(id=b['id'],revision=999)]};req(1,'POST','/api/entries/approve-selected',payload,409);assert not own(2)[0]['approved_at']
 payload['items'][1]['revision']=b['revision'];req(1,'POST','/api/entries/approve-selected',payload)
 assert own(2)[0]['approved_at'] and own(3)[0]['approved_at']
def summary():
 add(2,h=8);add(5,p=5,o=2,h=4);add(3,p=3,h=6)
 for mode in ('week','month'):
  url='/api/week?day='+day()+'&mode='+mode
  x=get(2,url);assert {r['person_id'] for r in x['entries']}=={2};assert x['entries'][0]['can_edit'] and not x['entries'][0]['can_approve']
  x=get(3,url);assert {r['person_id'] for r in x['entries']}=={2,3};assert all(r['can_check'] for r in x['entries'])
  x=get(1,url);assert len(x['entries'])==3 and all(r['can_approve'] for r in x['entries']);assert all('id' in r and 'object_id' in r and 'revision' in r for r in x['entries'])
  req(3,'GET',url+'&site=2',expect=403)
def close_period():
 add(2);p=dict(closed=day(),previous=None);req(1,'POST','/api/admin/period',p,409);decision(1,'approve',own(2)[0]);req(1,'POST','/api/admin/period',p)
 add(2,h=7,expect=409);decision(1,'reject',own(2)[0],409,reason='fix')
def delegate():
 change(3,'delegate',rights=['start','stop'],until=(dt()+timedelta(hours=2)).isoformat());change(2,'start',worker=6,started=dt(h=1).isoformat());change(3,'revoke');change(2,'stop',worker=6,started=get(6,'/api/team')['mine']['started'],expect=403)
def preview():
 v,_=req(1,'POST','/api/view',dict(target=2,password='QA_VIEW_ONLY_12345',current=password))
 hdr={'X-View-Only':v['token']};w,_=req(1,'GET','/api/week?mode=month&day='+day(),headers=hdr);assert w['me']==2 and w['view_only']
 req(1,'POST','/api/team',dict(site=1,worker=2,action='start'),403,headers=hdr)
def preserve_interval():
 change(2,'manual',**interval());e=own(2)[0];change(3,'check',value=e['id'],revision=e['revision']);e=own(2)[0]
 edit(2,e,7);a=own(2)[0];assert a['started']==e['started'] and a['ended']==e['ended'] and a['reviewer'] is None
 logs=sql("SELECT before_data,after_data FROM sheet_log WHERE action='Исправление' ORDER BY id DESC LIMIT 1",fetch=True);assert logs[0]['before_data']['crew_details']['started'] and logs[0]['after_data']['crew_details']['started']
def interval_edit():
 change(2,'manual',**interval());e=own(2)[0];v=interval(h=6);edit(2,e,5.5,**v,pause=30)
 a=own(2)[0];assert float(a['hours'])==5.5 and datetime.fromisoformat(a['ended'])==datetime.fromisoformat(v['ended'])
 edit(2,a,4,**v,pause=30,expect=422)
def dup_edit():
 add(2,h=8);add(2,h=6);e=next(r for r in own(2) if float(r['hours'])==6);edit(2,e,8,409);assert sorted(float(r['hours']) for r in own(2))==[6,8]
def protect_access():
 change(2,'start',started=dt(h=2).isoformat());r=get(2,'/api/team')['mine']
 change(1,'assign',value=0,expect=409);assert get(2,'/api/team')['mine']
 change(3,'stop',started=r['started']);change(1,'assign',value=0)
def protect_site():
 change(2,'start',started=dt(h=2).isoformat());r=get(2,'/api/team')['mine']
 change(1,'site',worker=1,value=1,expect=409);change(1,'stop',started=r['started']);change(1,'site',worker=1,value=1)
def delete_export():
 add(2);e=own(2)[0];decision(5,'delete',e,403);decision(2,'delete',e);assert not own(2)
 add(1,p=1,h=5);decision(1,'approve',own(1)[0]);b,_=req(1,'GET','/api/admin/export.xlsx')
 import openpyxl
 assert 'Табель' in openpyxl.load_workbook(io.BytesIO(b)).sheetnames;req(2,'GET','/api/admin/export.xlsx',expect=403)
def archive_scope():
 add(2);change(1,'assign',value=0);w=get(2,'/api/week?day='+day())
 assert len(w['entries'])==1 and not w['entries'][0]['can_edit'] and 1 in [o['id'] for o in w['sites']]
def frontend():
 data,_=req(None,'GET','/');assert b'summaryTab' in data and b'summary-v2.js' in data
 js,_=req(None,'GET','/summary-v2.js');assert b'summaryDetail' in js and b'summaryReview' in js
tests=[auth,role,timer,group_start,batch_atomic,cancel,manual,duplicates,self_review,review,batch_approve,summary,close_period,delegate,preview,preserve_interval,interval_edit,dup_edit,protect_access,protect_site,delete_export,archive_scope,frontend]
passed=0
for f in tests:
 try:reset();f();print(f.__name__,'PASS',flush=True);passed+=1
 except Exception as e:print(f.__name__,'FAIL',repr(e)[:400],flush=True)
print('TOTAL',passed,'/',len(tests),flush=True)
if passed!=len(tests):raise SystemExit(1)

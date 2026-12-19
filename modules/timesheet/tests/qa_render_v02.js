const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes=new Map();
const context={console,Intl,Date,Map,Set,Math,Number,String,Array,document:{querySelectorAll:()=>[]},
 $:id=>{if(!nodes.has(id))nodes.set(id,{});return nodes.get(id)},screenMode:'summary',
 esc:s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;'),
 hh:n=>String(n/100),sumHours:a=>a.reduce((s,r)=>s+(r.reason?0:Math.round(Number(r.hours)*100)),0),
 shiftDate:(d,n)=>new Date(Date.parse(d)+n*86400000).toISOString().slice(0,10)};
vm.createContext(context);
vm.runInContext(fs.readFileSync('frontend/summary-v2.js','utf8')+`
sv.data={start:'2026-12-14',end:'2026-12-20',today:'2026-12-19',me:1,view_only:false,sites:[{id:1,name:'Низино'},{id:2,name:'Славянка'}],people:[{id:2,full_name:'Монтажник Первый'},{id:3,full_name:'Бригадир Второй'}],entries:[{id:1,person_id:2,object_id:1,full_name:'Монтажник Первый',name:'Низино',work_date:'2026-12-14',hours:8,can_approve:true},{id:2,person_id:3,object_id:1,full_name:'Бригадир Второй',name:'Низино',work_date:'2026-12-15',hours:7,approved_at:'2026-12-15'},{id:3,person_id:2,object_id:2,full_name:'Монтажник Первый',name:'Славянка',work_date:'2026-12-16',hours:5,reason:'исправить'}]};
summaryRender();
`,context);
let html=nodes.get('#weekPanel').innerHTML;
assert(html.includes('Низино')&&html.includes('Славянка')&&html.includes('Монтажник П.')&&html.includes('Бригадир В.')&&html.includes('svReview')&&html.includes('↺'));
assert(html.includes('data-person="2" data-site="1" data-day="2026-12-14"'));
vm.runInContext("sv.status='approved';summaryRender()",context);
html=nodes.get('#weekPanel').innerHTML;assert(html.includes('Бригадир В.')&&!html.includes('Монтажник П.')&&!html.includes('id=\"svReview\"'));
vm.runInContext("sv.status='all';sv.group='person';summaryRender()",context);assert(nodes.get('#weekPanel').innerHTML.includes('Монтажник Первый'));
vm.runInContext("sv.period='month';sv.person=2;sv.data.start='2026-12-01';sv.data.end='2026-12-31';summaryRender()",context);html=nodes.get('#weekPanel').innerHTML;
assert(html.includes('sv-calendar')&&html.includes('31</small>')&&!html.includes('Бригадир В.'));
vm.runInContext("sv.data.view_only=true;summaryRender()",context);assert(!nodes.get('#weekPanel').innerHTML.includes('id=\"svAdd\"'));
console.log('PASS weekly grouping, status filters, person grouping, month view, cell keys, read-only rendering');

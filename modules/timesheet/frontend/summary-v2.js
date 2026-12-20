/* Сводка v0.2 — визуализация только разрешённых сервером записей. */
let sv={period:'week',anchor:'',site:0,person:0,sort:'last',status:'all',group:'site',data:null,seq:0,attentionOpen:false};
const svNames={all:'Все записи',pending:'Ожидают подтверждения',approved:'Подтверждённые',returned:'Возвращённые',unchecked:'Без проверки бригадира'};
function svState(r){return r.reason?'returned':r.approved_at?'approved':r.reviewer?'checked':'pending'}
function svDays(w){let n=Math.round((Date.parse(w.end)-Date.parse(w.start))/86400000)+1;return Array.from({length:n},(_,i)=>shiftDate(w.start,i))}
function svDate(d){return d.split('-').reverse().slice(0,2).join('.')}
function svName(n){let a=n.trim().split(/\s+/);return a[0]+(a.length>1?' '+a[1][0]+'.':'')}
function svSelect(label,id,values,value){return '<label>'+esc(label)+'<select id="'+id+'">'+values.map(x=>'<option value="'+esc(x[0])+'" '+(String(x[0])===String(value)?'selected':'')+'>'+esc(x[1])+'</option>').join('')+'</select></label>'}
async function summaryLoad(anchor=sv.anchor){
 const q=++sv.seq;const panel=$('#weekPanel');panel.innerHTML='<p class="muted">Загрузка сводки…</p>';
 try{
   let r=await fetch('/api/week?mode='+sv.period+(anchor?'&day='+encodeURIComponent(anchor):''),{cache:'no-store'});
   if(!r.ok)throw Error('Не удалось загрузить сводку');
   let w=await r.json();if(q!==sv.seq||screenMode!=='summary')return;
   sv.data=w;sv.anchor=w.start;
   summaryAttentionCount(w.disputes?.length||0);
   if(sv.site&&!w.sites.some(s=>s.id===sv.site))sv.site=0;
   if(sv.period==='month'&&!w.people.some(p=>p.id===sv.person))sv.person=w.people.some(p=>p.id===w.me)?w.me:w.people[0]?.id||0;
   summaryRender();
 }catch(e){if(q===sv.seq&&screenMode==='summary')panel.innerHTML='<p role="alert">'+esc(e.message)+'</p><button id="svRetry">Повторить</button>';if($('#svRetry'))$('#svRetry').onclick=()=>summaryLoad()}
}
function svNavigate(step){if(!sv.data)return;let d=sv.data.start;if(sv.period==='week')return summaryLoad(shiftDate(d,step*7));let a=d.split('-').map(Number);return summaryLoad(new Date(Date.UTC(a[0],a[1]-1+step,1)).toISOString().slice(0,10))}
function svMatches(r){return sv.status==='all'||(sv.status==='unchecked'?!r.reason&&!r.approved_at&&!r.reviewer:sv.status==='pending'?!r.reason&&!r.approved_at:svState(r)===sv.status)}
function svRows(){return (sv.data?.entries||[]).filter(r=>(!sv.site||r.object_id===sv.site)&&(sv.period==='week'||r.person_id===sv.person)&&svMatches(r))}
function svSortKey(g){
 const a=g.rows, dates=a.map(r=>r.work_date).sort();
 switch(sv.sort){case 'hours':return -sumHours(a);case 'first':return dates[0]||'';case 'last':return dates.at(-1)||'';case 'pending':return -sumHours(a.filter(r=>!r.approved_at&&!r.reason));case 'staff':return -new Set(a.map(r=>r.person_id)).size;case 'today':return -sumHours(a.filter(r=>r.work_date===sv.data.today));default:return g.name}
}
function svGroups(a,by){
 const groups=new Map();
 for(let r of a){let id=by==='site'?r.object_id:r.person_id,name=by==='site'?r.name:r.full_name;if(!groups.has(id))groups.set(id,{id,name,rows:[]});groups.get(id).rows.push(r)}
 return [...groups.values()].sort((a,b)=>{let x=svSortKey(a),y=svSortKey(b),v=typeof x==='number'?x-y:sv.sort==='last'?String(y).localeCompare(x):String(x).localeCompare(y,'ru');return v||a.name.localeCompare(b.name,'ru')});
}
function svMoney(value){return new Intl.NumberFormat('ru-RU',{maximumFractionDigits:2}).format(Number(value)).replace(/\s/g,'')+' ₽'}
function svCellMoney(rows){
 let active=rows.filter(r=>!r.reason);
 if(!active.length||!active.every(r=>Object.prototype.hasOwnProperty.call(r,'rate')))return '';
 if(active.some(r=>r.amount==null))return '<span class="sv-money" title="Ставка не задана">—</span>';
 let cents=active.reduce((a,r)=>a+Math.round(Number(r.amount)*100),0);
 return '<span class="sv-money">'+svMoney(cents/100)+'</span>';
}
function svCell(rows,d,p,o){
 if(!rows.length)return '<span class="sv-empty">·</span>';
 let cls=rows.some(r=>r.reason)?'back':rows.some(r=>!r.approved_at)?'wait':'ok';
 let n=rows.every(r=>r.reason)?'↺':hh(sumHours(rows));
 return '<button class="sv-cell '+cls+'" data-person="'+p+'" data-site="'+o+'" data-day="'+d+'" aria-label="Записи '+svDate(d)+'">'+n+(rows.length>1?'<sup>+</sup>':'')+svCellMoney(rows)+'</button>';
}
function svWeekGroup(g,days){
 let by=sv.group,sub=new Map();
 for(let r of g.rows){let id=by==='site'?r.person_id:r.object_id,name=by==='site'?r.full_name:r.name;if(!sub.has(id))sub.set(id,{name,rows:[]});sub.get(id).rows.push(r)}
 let output='<div class="sv-grid"><div class="sv-head"> '+(by==='site'?'Сотрудник':'Объект')+'</div>'+days.map((d,i)=>'<div class="sv-head '+(sv.data.today===d?'sv-today':'')+'">'+['Пн','Вт','Ср','Чт','Пт','Сб','Вс'][i]+'<small>'+d.slice(-2)+'</small></div>').join('')+'<div class="sv-head">Σ</div>';
 for(let x of [...sub.values()].sort((a,b)=>sumHours(b.rows)-sumHours(a.rows)||a.name.localeCompare(b.name,'ru'))){
  const first=x.rows[0];output+='<div class="sv-name" title="'+esc(x.name)+'">'+esc(by==='site'?svName(x.name):x.name)+'</div>'+days.map(d=>svCell(x.rows.filter(r=>r.work_date===d),d,first.person_id,first.object_id)).join('')+'<b class="sv-total">'+hh(sumHours(x.rows))+'</b>';
 }
 output+='<b class="sv-head">Итого</b>'+days.map(d=>'<b class="sv-total">'+(sumHours(g.rows.filter(r=>r.work_date===d))?hh(sumHours(g.rows.filter(r=>r.work_date===d))):'·')+'</b>').join('')+'<b class="sv-total">'+hh(sumHours(g.rows))+'</b></div>';
 return output;
}
function svMonthGroup(g,days){
 let first=g.rows[0];let offset=(new Date(days[0]+'T00:00:00Z').getUTCDay()+6)%7;
 return '<div class="sv-calendar">'+['Пн','Вт','Ср','Чт','Пт','Сб','Вс'].map(d=>'<small>'+d+'</small>').join('')+'<span></span>'.repeat(offset)+days.map(d=>'<div class="sv-day '+(d===sv.data.today?'sv-today':'')+'"><small>'+d.slice(-2)+'</small>'+svCell(g.rows.filter(r=>r.work_date===d),d,first.person_id,first.object_id)+'</div>').join('')+'</div>'
}
function summaryAttentionCount(n){
 const b=$('#attentionCount');if(!b)return;
 b.hidden=!n;b.textContent=n||'';b.setAttribute?.('aria-label',n?'Нерешённых отмен: '+n:'');
}
function summaryAttention(w){
 let a=w.me===1&&!w.view_only?w.disputes||[]:[];
 if(!a.length)return '';
 return '<div class="sv-attention"><details id="svAttention" '+(sv.attentionOpen?'open':'')+'><summary>Требует внимания <span class="attention-count">'+a.length+'</span></summary><small>Неразобранные отмены смен по всем объектам и датам.</small>'+a.map(x=>'<div class="line"><b>'+esc(x.full_name)+'</b><small>'+esc(x.name)+' · '+fmt(x.started)+' → '+fmt(x.stopped)+' МСК</small><p>'+esc(x.reason)+'</p><button class="sv-resolve" data-dispute="'+x.id+'">Записать решение</button></div>').join('')+'</details></div>';
}
function summaryResolve(id){
 const x=sv.data?.disputes?.find(r=>r.id===id);
 if(!x||sv.data.view_only||sv.data.me!==1)return;
 box.innerHTML='<h2>Решение по отмене</h2><p>'+esc(x.full_name)+' · '+esc(x.name)+'</p><small>'+fmt(x.started)+' → '+fmt(x.stopped)+' МСК</small><p>'+esc(x.reason)+'</p><small>Часы автоматически не начисляются. Если сотрудник работал, внесите часы отдельно перед закрытием периода.</small><label>Решение<textarea id="svResolution" maxlength="300" rows="3" placeholder="Например: ошибочный запуск, часы не начислять"></textarea></label><p id="svDialogError" role="alert"></p><button class="primary" id="svResolveSave">Сохранить решение</button><button onclick="box.close()">Назад</button>';
 box.oninput=null;box.onclose=null;box.showModal();
 $('#svResolveSave').onclick=async()=>{
  let note=$('#svResolution').value.trim(),b=$('#svResolveSave');
  if(!note){$('#svDialogError').textContent='Укажите решение';return;}
  b.disabled=true;
  try{await svRequest('team','POST',{site:x.site,worker:x.worker,action:'resolve',value:x.id,note});box.close();await summaryLoad();}
  catch(e){$('#svDialogError').textContent=e.message;b.disabled=false}
 };
}
function summaryRender(){
 const w=sv.data;if(!w||screenMode!=='summary')return;
 let days=svDays(w),base=w.entries.filter(r=>(!sv.site||r.object_id===sv.site)&&(sv.period==='week'||r.person_id===sv.person));
 let a=svRows(),p=base.filter(r=>!r.approved_at&&!r.reason),ap=base.filter(r=>r.approved_at);
 let periodTitle=sv.period==='week'?svDate(w.start)+' — '+svDate(w.end)+'.'+w.end.slice(0,4):new Intl.DateTimeFormat('ru-RU',{month:'long',year:'numeric',timeZone:'UTC'}).format(new Date(w.start+'T00:00:00Z'));
 let html=summaryAttention(w)+'<div class="sv-toolbar"><div class="sv-segments"><button data-sv-period="week" class="'+(sv.period==='week'?'on':'')+'">Неделя</button><button data-sv-period="month" class="'+(sv.period==='month'?'on':'')+'">Месяц</button></div><div class="sv-nav"><button id="svPrev" aria-label="Предыдущий период">‹</button><b>'+esc(periodTitle)+'</b><button id="svNext" aria-label="Следующий период">›</button></div><div class="sv-nav"><button id="svNow">Сегодня</button><input id="svDate" aria-label="Выбрать период" type="'+(sv.period==='week'?'date':'month')+'" value="'+(sv.period==='week'?w.start:w.start.slice(0,7))+'"></div></div>';
 const personal=personalMode??(w.me!==1&&!w.entries.some(x=>x.person_id!==w.me))
 html+='<button id="personalToggle">'+(personal?'Общая сводка':'Только мои часы')+'</button>'
 if(personal){html=personalGrid(w,days,html)}else{
 html+='<div class="sv-filter">'+svSelect('Объект','svSite',[[0,'Все объекты'],...w.sites.map(s=>[s.id,s.name+(s.closed?' · закрыт':'')])],sv.site);
 if(sv.period==='month')html+=svSelect('Монтажник','svPerson',w.people.map(p=>[p.id,p.full_name]),sv.person);
 html+='<div class="pair">'+svSelect('Сортировка','svSort',[['last','Последняя запись'],['hours','Количество часов'],['name','По алфавиту'],['first','Первая запись'],['pending','К подтверждению'],['staff','Число сотрудников'],['today','Часы сегодня']],sv.sort)+svSelect('Статус','svStatus',Object.entries(svNames),sv.status)+'</div>';
 if(sv.period==='week')html+=svSelect('Группировка','svGroup',[['site','По объектам'],['person','По сотрудникам']],sv.group);
 html+='</div><div class="sv-stats"><div><small>Всего</small><b>'+hh(sumHours(base))+' ч</b></div><div><small>Принято</small><b>'+hh(sumHours(ap))+' ч</b></div><div><small>Ожидает</small><b>'+hh(sumHours(p))+' ч</b></div></div>';
 if(!w.view_only)html+='<div class="row"><button id="svAdd">Внести свои часы</button>'+(a.some(r=>r.can_approve)?'<button id="svReview" class="primary">Проверить · '+a.filter(r=>r.can_approve).length+'</button>':'')+'</div>';
 let groups=svGroups(a,sv.period==='month'?'site':sv.group);
 for(let g of groups){
   const pend=g.rows.filter(r=>!r.approved_at&&!r.reason);
   html+='<section class="sv-group"><div class="row"><h2>'+esc(g.name)+'</h2><b>'+hh(sumHours(g.rows))+' ч</b></div>'+(pend.length?'<small>'+hh(sumHours(pend))+' ч ожидают подтверждения</small>':'')+(sv.period==='week'?svWeekGroup(g,days):svMonthGroup(g,days))+'</section>';
 }
 if(!groups.length)html+='<div class="sv-group muted">Нет записей в выбранном периоде.</div>';
 html+='<div class="legend"><span class="ok">Принято</span><span class="wait">На проверке</span><span class="back">Возврат</span></div><small>Нажмите на день для детализации. ₽ — начислено (не выплачено); — ставка не задана. Возвращённые записи не входят в сумму; активные таймеры появятся после завершения смены.</small>';
 }
 $('#weekPanel').innerHTML=html;$('#personalToggle').onclick=()=>{personalMode=!personal;summaryRender()};
 if($('#svAttention'))$('#svAttention').ontoggle=e=>{sv.attentionOpen=e.target.open};
 document.querySelectorAll('.sv-resolve').forEach(b=>b.onclick=()=>summaryResolve(+b.dataset.dispute));
 document.querySelectorAll('[data-sv-period]').forEach(b=>b.onclick=()=>{sv.period=b.dataset.svPeriod;summaryLoad(w.start)});
 $('#svPrev').onclick=()=>svNavigate(-1);$('#svNext').onclick=()=>svNavigate(1);$('#svNow').onclick=()=>summaryLoad('');
 $('#svDate').onchange=e=>summaryLoad(e.target.value+(sv.period==='month'?'-01':''));
 for(let [id,k,num] of [['svSite','site',true],['svPerson','person',true],['svSort','sort',false],['svStatus','status',false],['svGroup','group',false]])if($('#'+id))$('#'+id).onchange=e=>{sv[k]=num?+e.target.value:e.target.value;summaryRender()};
 document.querySelectorAll('.sv-cell').forEach(b=>b.onclick=()=>summaryDetail(+b.dataset.person,+b.dataset.site,b.dataset.day));
 if($('#svReview'))$('#svReview').onclick=summaryReview;
 if($('#svAdd'))$('#svAdd').onclick=()=>window.summaryEntry(personal?0:sv.site);
}
function svStatusText(r){return r.reason?'Возврат · '+r.reason:r.approved_at?'Подтверждено':r.reviewer?'Проверено бригадиром':'На проверке'}
async function svRequest(path,method,body){
 let r=await fetch('/api/'+path,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 let v=await r.json();if(!r.ok){if(v.detail?.code==='duplicate'&&!body.confirm_duplicate&&confirm(v.detail.message))return svRequest(path,method,{...body,confirm_duplicate:true});throw Error(typeof v.detail==='string'?v.detail:v.detail?.message||'Проверьте данные');}return v
}
function summaryDetail(p,o,d){
 let rows=sv.data.entries.filter(r=>r.person_id===p&&r.object_id===o&&r.work_date===d);
 if(!rows.length)return;
 box.innerHTML='<div class="row"><h2>'+esc(rows[0].full_name)+'</h2><button onclick="box.close()">✕</button></div><p>'+esc(rows[0].name)+' · '+svDate(d)+'</p>'+rows.map(r=>{
 let measured=r.started&&r.ended?(Date.parse(r.ended)-Date.parse(r.started))/3600000-(r.pause||0)/60:null;
 let buttons=[['edit','Исправить',r.can_edit],['check','Проверить',r.can_check],['approve','Подтвердить',r.can_approve],['reject','Вернуть',r.can_reject],['delete','Удалить',r.can_delete]].filter(x=>x[2]).map(x=>'<button data-entry="'+r.id+'" data-action="'+x[0]+'">'+x[1]+'</button>').join('');
 return '<div class="line"><b>'+hh(Math.round(Number(r.hours)*100))+' ч · '+esc(svStatusText(r))+'</b><small>'+(r.started?fmt(r.started)+' — '+fmt(r.ended)+' · перерыв '+r.pause+' мин':'Введено часами')+'</small>'+(measured!==null&&Math.abs(Number(r.hours)-measured)>.011?'<small>Часы скорректированы отдельно от зафиксированного интервала.</small>':'')+(r.note?'<p>'+esc(r.note)+'</p>':'')+(Object.prototype.hasOwnProperty.call(r,'rate')?'<small>Ставка: '+(r.rate==null?'—':svMoney(r.rate)+'/ч')+' · Начислено: '+(r.amount==null?'—':svMoney(r.amount))+'</small>':'')+'<div class="sv-actions">'+buttons+'</div></div>'
 }).join('')+(rows.some(r=>r.can_set_rate)?'<button class="primary" id="svRateEdit">Изменить ставку</button>':'')+'<p id="svDialogError" role="alert"></p>';
 box.onclose=null;box.oninput=null;box.showModal();
 if($('#svRateEdit'))$('#svRateEdit').onclick=()=>summaryRateEdit(rows);
 box.querySelectorAll('[data-entry]').forEach(b=>b.onclick=async()=>{
  let r=rows.find(x=>x.id===+b.dataset.entry),a=b.dataset.action;if(a==='edit'){box.close();if(r.started&&r.ended)summaryIntervalEdit(r);else window.summaryEntry(r.object_id,r);return;}
  let reason='';if(a==='reject'){reason=prompt('Причина возврата');if(!reason?.trim())return}
  if(a==='delete'&&!confirm('Удалить запись '+r.hours+' ч?'))return;
  if(a==='approve'&&!confirm('Подтвердить '+r.hours+' ч?'))return;
  b.disabled=true;
  try{if(a==='check')await svRequest('team','POST',{site:r.object_id,worker:r.person_id,action:'check',value:r.id,revision:r.revision});else await svRequest('entries/'+r.id+(a==='delete'?'':'/'+a),a==='delete'?'DELETE':'POST',{revision:r.revision,reason});box.close();await summaryLoad();}
  catch(e){$('#svDialogError').textContent=e.message;b.disabled=false}
 });
}
function summaryRateEdit(rows){
 let active=rows.filter(r=>!r.reason),r=active[0];
 if(!r||!active.every(x=>x.can_set_rate))return;
 let same=active.every(x=>x.rate===r.rate);
 box.innerHTML='<h2>Изменить ставку</h2><p>'+esc(r.full_name)+' · '+esc(r.name)+' · '+svDate(r.work_date)+'</p><label>Ставка, ₽/ч<input id="svRate" type="number" inputmode="decimal" min="0.01" max="9999999999.99" step="0.01" value="'+(same&&r.rate!=null?esc(r.rate):'')+'"></label><fieldset class="sv-rate-scopes"><legend>Где применить</legend><label><input type="radio" name="svRateScope" value="day" checked> Только этот день</label><label><input type="radio" name="svRateScope" value="site"> Для этого объекта</label><label><input type="radio" name="svRateScope" value="default"> По умолчанию</label></fieldset><small id="svRateHint"></small><p id="svDialogError" role="alert"></p><button class="primary" id="svRateSave">Сохранить</button><button id="svRateBack">Назад</button>';
 let initial='Только выбранный день. На следующий день действует ставка объекта или ставка по умолчанию.';
 let hints={day:initial,site:'Выбранный день и новые смены этого сотрудника на объекте с этой даты. Другие записанные дни не изменятся.',default:'Выбранный день и новые смены сотрудника с этой даты. Отдельные ставки объектов остаются в силе.'};
 $('#svRateHint').textContent=initial;
 box.querySelectorAll('input[name=svRateScope]').forEach(x=>x.onchange=()=>{$('#svRateHint').textContent=hints[x.value]});
 $('#svRateBack').onclick=()=>{box.close();summaryDetail(r.person_id,r.object_id,r.work_date)};
 $('#svRateSave').onclick=async()=>{
  let input=$('#svRate'),b=$('#svRateSave'),rate=input.value;
  if(!rate||!input.checkValidity()){ $('#svDialogError').textContent='Укажите положительную ставку с точностью до копеек.';return;}
  b.disabled=true;$('#svRateBack').disabled=true;
  try {await svRequest('rates','POST',{person_id:r.person_id,object_id:r.object_id,work_date:r.work_date,rate,scope:box.querySelector('input[name=svRateScope]:checked').value,entries:active.map(x=>({id:x.id,revision:x.revision}))});box.close();await summaryLoad();}
  catch(e){$('#svDialogError').textContent=e.message;b.disabled=false;$('#svRateBack').disabled=false}
 };
}
function summaryIntervalEdit(r){
 box.innerHTML='<h2>Исправить смену</h2><small>'+esc(r.name)+' · МСК</small><label>Начало<input type="datetime-local" id="svStart" value="'+msk(r.started)+'"></label><label>Конец<input type="datetime-local" id="svEnd" value="'+msk(r.ended)+'"></label><label>Перерыв, мин<input type="number" id="svPause" min="0" max="1439" value="'+(r.pause||0)+'"></label>'+svSelect('Объект','svEditSite',sv.data.sites.filter(o=>!o.closed).map(o=>[o.id,o.name]),r.object_id)+'<b id="svNewHours"></b><p id="svDialogError" role="alert"></p><button class="primary" id="svSaveInterval">Сохранить</button><button onclick="box.close()">Отмена</button>';
 const vals=()=>{let start=$('#svStart').value+':00+03:00',end=$('#svEnd').value+':00+03:00',pause=+$('#svPause').value,h=Math.round(((Date.parse(end)-Date.parse(start))/3600000-pause/60)*100)/100;return {person_id:r.person_id,object_id:+$('#svEditSite').value,work_date:$('#svStart').value.slice(0,10),hours:h,started:start,ended:end,pause,revision:r.revision}};
 function update(){let h=vals().hours;$('#svNewHours').textContent=h>0&&h<=24?h+' ч':'Проверьте время';$('#svSaveInterval').disabled=!(h>0&&h<=24)}
 box.oninput=update;box.onclose=()=>{box.oninput=null;box.onclose=null};update();box.showModal();
 $('#svSaveInterval').onclick=async()=>{let b=$('#svSaveInterval');b.disabled=true;try{await svRequest('entries/'+r.id,'PUT',vals());box.close();await summaryLoad()}catch(e){$('#svDialogError').textContent=e.message;b.disabled=false}};
}
function summaryReview(){
 let list=svRows().filter(r=>r.can_approve);
 box.innerHTML='<h2>Подтверждение часов</h2><p>Выберите записи для подтверждения. Возвращённые записи исключены.</p><label><input id="svAll" type="checkbox"> Выбрать все</label>'+list.map(r=>'<label class="sv-check"><input type="checkbox" class="sv-approve" value="'+r.id+'"><span>'+esc(r.full_name)+' · '+esc(r.name)+'<small>'+r.work_date+' · '+r.hours+' ч'+(r.reviewer?' · проверено':' · без проверки')+'</small></span></label>').join('')+'<p id="svDialogError"></p><button id="svCommit" class="primary" disabled>Подтвердить выбранные</button><button onclick="box.close()">Отмена</button>';
 function chosen(){let ids=new Set([...box.querySelectorAll('.sv-approve:checked')].map(b=>+b.value));return list.filter(r=>ids.has(r.id))}
 function update(){let a=chosen();$('#svCommit').disabled=!a.length;$('#svCommit').textContent='Подтвердить · '+a.length+' · '+hh(sumHours(a))+' ч'}
 $('#svAll').onchange=e=>{box.querySelectorAll('.sv-approve').forEach(b=>b.checked=e.target.checked);update()};
 box.querySelectorAll('.sv-approve').forEach(b=>b.onchange=update);
 $('#svCommit').onclick=async()=>{let a=chosen();if(!a.length||!confirm('Подтвердить '+a.length+' записей на '+hh(sumHours(a))+' ч?'))return;$('#svCommit').disabled=true;try{await svRequest('entries/approve-selected','POST',{items:a.map(r=>({id:r.id,revision:r.revision}))});box.close();await summaryLoad()}catch(e){$('#svDialogError').textContent=e.message;update()}};
 box.oninput=null;box.onclose=null;box.showModal()
}

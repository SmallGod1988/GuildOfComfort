let cashSeq=0
const cashLabels={opening:'Начальный остаток',shift:'Смена',pending:'На проверке',payment:'Выплата',advance:'Аванс',bonus:'Премия',adjust:'Корректировка'}
const cashSum=a=>a.reduce((n,x)=>n+Math.round(100*Number(x.amount)),0)
const moneyText=n=>(n/100).toLocaleString('ru-RU',{maximumFractionDigits:2})+' ₽'
const knownSum=a=>a.some(x=>x.amount==null)?'Нет ставки':moneyText(cashSum(a))
function cashRow(title,sub,value){
 return '<div class="cash-row"><div>'+esc(title)+'<small>'+esc(sub)+'</small></div><b>'+esc(value)+'</b></div>'
}
function cashHero(title,value,fields){
 return '<div class="cash-hero">'+title+'<strong>'+value+'</strong><div>'+fields.map(([l,v])=>'<div><small>'+l+'</small>'+v+'</div>').join('')+'</div></div>'
}
async function walletLoad(person=0,m=''){
 const seq=++cashSeq,p=$('#weekPanel')
 p.innerHTML='Загрузка…'
 try{
  const res=await fetch('/api/wallet?worker='+person,{cache:'no-store'})
  if(!res.ok)throw Error('Кошелёк недоступен')
  const w=await res.json()
  if(seq!==cashSeq||screenMode!=='wallet')return
  const ops=w.ops.sort((a,b)=>b.day.localeCompare(a.day)),open=ops.find(x=>x.kind==='opening')
  m=m||w.today.slice(0,7)
  const rows=ops.filter(x=>x.day.slice(0,7)===m),ready=open&&open.day.slice(0,7)<=m
  const counted=x=>x.kind!=='pending'&&ready&&x.day>=open.day
  const ledger=ops.filter(x=>counted(x)&&x.day.slice(0,7)<=m)
  const missing=ledger.filter(x=>x.amount==null)
  const earned=rows.filter(x=>['shift','bonus'].includes(x.kind)),paid=rows.filter(x=>['payment','advance'].includes(x.kind))
  const pending=rows.filter(x=>x.kind==='pending')
  let h=w.people.length?svSelect('Сотрудник','cashWho',w.people.map(x=>[x.id,x.full_name]),w.worker):''
  h+='<div class="sv-nav"><button id="cashPrev">‹</button><input type="month" id="cashMonth" max="'+w.today.slice(0,7)+'" value="'+m+'"><button id="cashNext">›</button></div>'
  h+=cashHero((cashSum(ledger)<0&&!missing.length?'Переплата':'К получению')+' на '+(m===w.today.slice(0,7)?'сегодня':'конец месяца'),!ready?'Нет сверки':missing.length?'Уточняется':moneyText(Math.abs(cashSum(ledger))),[['Заработано',knownSum(earned)],['Получено',moneyText(-cashSum(paid))]])
  h+='<section class="sv-group">'+(ready?cashRow('Остаток на начало',open.day>=m+'-01'?open.day:m+'-01',knownSum(ledger.filter(x=>x.day<m+'-01'||x.kind==='opening'))):'<p>Начальный остаток за этот период не задан. Сумму к выплате пока не считаем.</p>')+
  (missing.length?'<p>Подтверждённых смен без ставки с начала учёта — '+missing.length+'.</p>':'')+
  (ready&&open.day>m+'-01'?'<p>Баланс учитывает операции с '+open.day+'. Заработок показан за весь месяц.</p>':'')+
  cashRow('На проверке','В баланс не входит · '+hh(sumHours(pending))+' ч',knownSum(pending))+'</section>'
  if(w.people.length)h+='<button class="primary" id="cashAdd">'+(open?'Записать операцию':'Задать остаток')+'</button>'
  h+='<h2>Операции</h2>'+svSelect('Показать','cashFilter',[['all','Все операции'],['earned','Начисления'],['paid','Выплаты и авансы'],['pending','На проверке']],'all')+'<section class="sv-group" id="cashList"></section>'
  p.innerHTML=h
  function list(){
   const a=({all:rows,earned,paid,pending})[$('#cashFilter').value]
   $('#cashList').innerHTML=a.map(x=>cashRow(x.name||cashLabels[x.kind],svDate(x.day)+' · '+(x.name?(x.kind==='pending'?'На проверке · ':'')+x.hours+' ч × '+(x.rate==null?'нет ставки':svMoney(x.rate)):(x.note||cashLabels[x.kind])),knownSum([x]))).join('')||'Нет операций'
  }
  list();$('#cashFilter').onchange=list
  function move(n){let [y,k]=m.split('-').map(Number);walletLoad(w.worker,new Date(Date.UTC(y,k-1+n,1)).toISOString().slice(0,7))}
  $('#cashPrev').onclick=()=>move(-1);$('#cashNext').disabled=m>=w.today.slice(0,7);$('#cashNext').onclick=()=>move(1)
  $('#cashMonth').onchange=e=>{if(/^[0-9]{4}-(0[1-9]|1[012])$/.test(e.target.value)&&e.target.checkValidity())walletLoad(w.worker,e.target.value)}
  if(w.people.length){
   $('#cashWho').onchange=e=>walletLoad(+e.target.value,m)
   $('#cashAdd').onclick=()=>cashForm(w,open)
  }
 }catch(e){if(seq===cashSeq&&screenMode==='wallet')p.textContent=e.message}
}
function cashForm(w,open){
 const name=w.people.find(x=>x.id===w.worker).full_name,token=crypto.randomUUID()
 box.innerHTML='<h2>'+esc(name)+'</h2><form id="cashForm">'+svSelect('Операция','cashKind',(open?['payment','advance','bonus','adjust']:['opening']).map(k=>[k,cashLabels[k]]),open?'payment':'opening')+
 '<small>'+(open?'Выплату и аванс вводите положительной суммой. Для уменьшения баланса корректировкой укажите минус и причину.':'Укажите проверенный долг на начало выбранного дня, до начислений этого дня. Переплату введите со знаком минус. Дата задаётся один раз.')+'</small><label>Дата<input id="cashDay" required type="date" min="'+(open?.day||'2000-01-01')+'" max="'+w.today+'" value="'+w.today+'"></label><label>Сумма, ₽<input required id="cashValue" type="number" step="0.01"></label><label>Комментарий для сотрудника<input id="cashNote" maxlength="180"></label><p id="cashError"></p><button class="primary">Записать</button> <button type="button" onclick="box.close()">Отмена</button></form>'
 box.showModal()
 $('#cashForm').onsubmit=async e=>{
  e.preventDefault()
  const b=e.target.querySelector('button'),v={token,worker:w.worker,day:$('#cashDay').value,amount:$('#cashValue').value,kind:$('#cashKind').value,note:$('#cashNote').value}
  if(b.disabled||!confirm(name+' · '+v.day+' · '+cashLabels[v.kind]+' · '+v.amount+' ₽. Записать в журнал?'))return
  b.disabled=true
  try{await svRequest('wallet','POST',v);box.close();walletLoad(w.worker,v.day.slice(0,7))}
  catch(err){b.disabled=false;$('#cashError').textContent=err.message}
 }
}
let personalMode=null
function personalGrid(w,days,toolbar){
 const rows=w.entries.filter(x=>x.person_id===w.me),active=rows.filter(x=>!x.reason)
 const sites=[...new Set(rows.map(x=>x.object_id))]
 const pending=active.filter(x=>!x.approved_at)
 let h=toolbar+cashHero('Подтверждено за период',knownSum(active.filter(x=>x.approved_at)),[['Всего часов',hh(sumHours(active))+' ч'],['На проверке',knownSum(pending)]])
 if(sites.length){
  h+='<h2>Часы и заработок</h2><small>В ячейках часы и рубли. Тире — ставка не задана.</small>'
  let pad=(new Date(w.start).getUTCDay()+6)%7
  let dates=Array(pad).fill('').concat(days)
  while(dates.length%7)dates.push('')
  for(let i=0;i<dates.length;i+=7){
   let week=dates.slice(i,i+7)
   h+='<div class="sv-group"><div class="sv-grid personal"><b>Объект</b>'+week.map((d,k)=>'<div class="sv-head">'+['Пн','Вт','Ср','Чт','Пт','Сб','Вс'][k]+'<small>'+d.slice(-2)+'</small></div>').join('')
   for(let id of sites){
    let a=rows.filter(x=>x.object_id===id&&week.includes(x.work_date))
    if(!a.length)continue
    let rates=[...new Set(a.filter(x=>!x.reason).map(x=>x.rate))]
    h+='<div class="sv-name">'+esc(a[0].name)+'<small>'+(rates.length>1?'Разные ставки':rates[0]==null?'—':svMoney(rates[0])+'/ч')+'</small></div>'+week.map(d=>svCell(a.filter(x=>x.work_date===d),d,w.me,id)).join('')
   }
   h+='<b>Всего</b>'+week.map(d=>'<b class="sv-total">'+(hh(sumHours(active.filter(x=>x.work_date===d)))||'')+'</b>').join('')+'</div></div>'
  }
  h+='<div class="legend"><span class="ok">Принято</span><span class="wait">На проверке</span><span class="back">Возврат</span></div><h2>По объектам · с ожидающими</h2><section class="sv-group">'
  for(let id of sites){
   let a=active.filter(x=>x.object_id===id)
   for(let rate of new Set(a.map(x=>x.rate))){
    let r=a.filter(x=>x.rate===rate)
    h+=cashRow(r[0].name,hh(sumHours(r))+' ч × '+(rate==null?'нет ставки':svMoney(rate)),knownSum(r))
   }
  }
  h+=cashRow('Всего','Без возвратов',knownSum(active))+'</section>'
 }else h+='<p>За этот период смен нет.</p>'
 return h+(!w.view_only?'<button id="svAdd">Внести свои часы</button>':'')
}

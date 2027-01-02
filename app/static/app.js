/* Interface: no framework, no build step. Texts are written in English and translated by t() (see i18n.js). */
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const cap=s=>s?s[0].toUpperCase()+s.slice(1):'';
const cls=c=>c<0?'neg':'';
const sum=a=>a.reduce((x,y)=>x+y,0);
const CURRENCIES=['EUR','USD','GBP','CHF','AUD','BRL','CAD','CZK','DKK','INR','MXN','NOK','NZD','PLN','RON','SEK','TRY','ZAR'];
const KINDS=()=>[['account',t('Account or cash')],['credit',t('Money owed to you')],['debt',t('Money you owe')]];

/* ---------------------------------------------------------------- numbers and dates, following the language */
let nf,nf0,cf,cf0,MONTHS,M3,cur='EUR';
function currency(c){cur=c||'EUR';const o={style:'currency',currency:cur,currencyDisplay:'narrowSymbol',useGrouping:'always'};
  cf=new Intl.NumberFormat(LOCALE(),{...o,minimumFractionDigits:2,maximumFractionDigits:2});cf0=new Intl.NumberFormat(LOCALE(),{...o,minimumFractionDigits:0,maximumFractionDigits:0})}
function locale(){const g={useGrouping:'always'};
  nf=new Intl.NumberFormat(LOCALE(),{...g,minimumFractionDigits:2,maximumFractionDigits:2});nf0=new Intl.NumberFormat(LOCALE(),{...g,maximumFractionDigits:0});
  const m=k=>[...Array(12).keys()].map(i=>new Intl.DateTimeFormat(LOCALE(),{month:k}).format(new Date(2026,i,15)));
  MONTHS=m('long');M3=m('short');document.documentElement.lang=LANG;currency(cur)}
const eur=c=>(c<0?'−':'')+cf.format(Math.abs(c)/100);
const MONEY={};      // amounts in another currency; without one, that of the budget
const money=(c,code,whole)=>{if(!code||code===cur)return whole?eur0(c):eur(c);const k=code+!!whole+LANG;MONEY[k]??=new Intl.NumberFormat(LOCALE(),{style:'currency',currency:code,currencyDisplay:'narrowSymbol',useGrouping:'always',...(whole?{maximumFractionDigits:0,minimumFractionDigits:0}:{})});const a=Math.abs(c)/100;return (c<0&&(!whole||Math.round(a))?'−':'')+MONEY[k].format(whole?Math.round(a):a)};
const eur0=c=>{const r=Math.round(Math.abs(c)/100);return (c<0&&r?'−':'')+cf0.format(r)};
const mname=m=>cap(MONTHS[+m.slice(5)-1])+' '+m.slice(0,4);
const addM=(m,n)=>{const k=+m.slice(0,4)*12+ +m.slice(5)-1+n;return Math.floor(k/12)+'-'+String(k%12+1).padStart(2,'0')};
const dlong=d=>new Intl.DateTimeFormat(LOCALE(),{weekday:'long',day:'numeric',month:'long'}).format(new Date(d+'T12:00'));

/* amounts: 12.50, 12,50, 1,234.56 or 1.234,56, and sums such as 150+102-4*2 */
function parseAmount(s){
  s=String(s).replace(/[^\d.,+\-−–*x×/:÷()=]/gi,'').replace(/^=/,'').replace(/[−–]/g,'-').replace(/[x×]/gi,'*').replace(/[:÷]/g,'/');
  if(!s)return null;
  const comma=LOCALE()==='it-IT';
  let i=0;
  const num=()=>{const m=/^[\d.,]+/.exec(s.slice(i));if(!m)throw 0;i+=m[0].length;let n=m[0];const d=n.lastIndexOf('.'),c=n.lastIndexOf(',');
    if(d>=0&&c>=0)n=d>c?n.replace(/,/g,''):n.replace(/\./g,'').replace(',','.');
    else if(c>=0)n=!comma&&/^\d{1,3}(,\d{3})+$/.test(n)?n.replace(/,/g,''):n.replace(',','.');
    else if(comma&&/^\d{1,3}(\.\d{3})+$/.test(n))n=n.replace(/\./g,'');
    if(!/^(\d+\.?\d*|\.\d+)$/.test(n))throw 0;return +n};
  const atom=()=>{if(s[i]==='('){i++;const v=add();if(s[i++]!==')')throw 0;return v}
    if(s[i]==='-'){i++;return -atom()}if(s[i]==='+'){i++;return atom()}return num()};
  const mul=()=>{let v=atom();while(s[i]==='*'||s[i]==='/'){const o=s[i++],w=atom();v=o==='*'?v*w:v/w}return v};
  const add=()=>{let v=mul();while(s[i]==='+'||s[i]==='-'){const o=s[i++],w=mul();v=o==='+'?v+w:v-w}return v};
  try{const v=add();if(i<s.length||!Number.isFinite(v))return null;const r=Math.round((Math.abs(v)+1e-9)*100);return v<0?-r||0:r}catch{return null}
}
const plain=c=>{const s=(c/100).toFixed(2).replace(/\.00$/,'');return LOCALE()==='it-IT'?s.replace('.',','):s};

/* ---------------------------------------------------------------- state and server */
let asked=false,S=null,view='today',year=null,seg='tx',mon=null,fcat='',acat='';
async function api(path,method='GET',body,raw){
  let r;
  try{r=await fetch(path,{method,headers:body&&!raw?{'Content-Type':'application/json'}:{},body:raw?body:body?JSON.stringify(body):undefined,credentials:'same-origin'})}
  catch{throw Object.assign(new Error(t('The server is not answering. Check the network and try again: nothing has been lost.')),{offline:true})}
  const j=await r.json().catch(()=>({}));
  if(r.status===401){S=null;Wealth.forget();Own.forget();Login.open(j);throw Object.assign(new Error(t('Sign in again.')),{login:true})}
  if(!r.ok){const p={...(j.params||{})};if(p.what)p.what=t(p.what);if(p.month)p.month=mname(p.month);throw new Error(j.error?t(j.error,p):t('Error {code}',{code:r.status}))}
  return j;
}
async function load(){
  try{S=await api('/api/state'+(year?'?year='+year:''));$('alert').innerHTML='';render();
    if(!S.empty&&!S.email&&!S.demo&&!asked){asked=true;meForm()}}
  catch(e){if(!e.login)alertBox(e.message)}
}
let Admin=null;
async function loadAdmin(){try{const [m,c]=await Promise.all([api('/api/admin/mail'),api('/api/admin/copies')]);Admin={...m,...c};if(view==='admin')render()}catch(e){if(!e.login)alertBox(e.message)}}
const alertBox=m=>{$('alert').innerHTML=`<div class="note bad">${esc(m)}</div>`;scrollTo(0,0)};
function toast(m){const b=$('toast');b.textContent=m;b.classList.add('on');clearTimeout(toast.t);toast.t=setTimeout(()=>b.classList.remove('on'),3500)}
const cat=id=>S.cats.find(c=>c.id===id)||{name:'?'};
const per=id=>S.people.find(c=>c.id===id)||{name:'?'};
const box=id=>S.accounts.find(a=>a.id===id);
const live=()=>S.cats.filter(c=>!c.archived);
const curYear=()=>+S.month.slice(0,4);

/* ---------------------------------------------------------------- views */
const NAV=()=>({today:t('Today'),movements:t('Movements'),trends:t('Trends'),accounts:t('Wealth'),budget:t('Budget')});
const ADD=()=>({tx:t('Add expense'),deposits:t('Add deposit'),extras:t('Add one-off'),transfers:t('Move leftover'),moves:t('Move money')});
function render(){
  $('demo').innerHTML=S.demo?`<div class="demo"><span>${t('Demo: made-up data')}</span><button class="link" data-demo>${t('Start again')}</button></div>`:'';
  $('nav').hidden=!!S.empty;$('add').hidden=!!S.empty||view==='budget'||view==='admin';
  if(S.empty){Setup.render();return}
  currency(S.currency);const names=NAV();
  if(view==='admin'&&!S.admin)view='budget';
  $('title').textContent=view==='today'?'Conti di casa':view==='admin'?t('Administration'):names[view];
  $('date').textContent=dlong(S.real_today);
  $('nav').setAttribute('aria-label',t('Sections'));
  document.querySelectorAll('#nav button').forEach(b=>{b.querySelector('span').textContent=names[b.dataset.v];b.dataset.v===(view==='admin'?'budget':view)?b.setAttribute('aria-current','page'):b.removeAttribute('aria-current')});
  $('add').textContent=view==='accounts'?Wealth.on?Wealth.addLabel():t('Add account'):Own.on&&(view==='movements'||view==='trends')?Own.addLabel():view==='movements'?ADD()[seg]:t('Add expense');
  $('notes').innerHTML=[...new Set(S.notes.map(n=>n.note))].slice(0,150).map(n=>`<option value="${esc(n)}">`).join('');
  $('own-notes').innerHTML=(S.own?.notes??[]).map(n=>`<option value="${esc(n)}">`).join('');
  $('view').innerHTML=VIEWS[view]();
  if(view==='trends')charts();
  if(view==='accounts')Wealth.shown();
  if(view==='admin'&&!Admin)loadAdmin();
}
function meter(c){
  const debt=Math.max(-c.carry,0),plus=Math.max(c.carry,0),used=Math.max(c.spent,0)+debt,tick=plus+c.budget*S.day_frac,max=Math.max(plus+c.budget,used,1);
  const k=used>plus+c.budget?'out':used>tick?'over':'';
  return `<div class="bar" aria-hidden="true"><i class="${k}" style="width:${used/max*100}%"></i><u style="left:calc(${Math.min(tick/max*100,100)}% - 1px)"></u></div>`;
}
const R=(n,v,s='')=>`<div class="row"><span>${n}</span><span class="amt ${cls(v)}">${eur(v)}</span>${s?`<span class="sub">${s}</span>`:''}</div>`;
const SUM=(n,v)=>`<div class="row sum"><span>${n}</span><span class="amt ${cls(v)}">${eur(v)}</span></div>`;
const VIEWS={
today(){
  const b=S.balance,core=S.cats.filter(c=>c.core),nofund=sum(S.cats.filter(c=>!c.fund).map(c=>c.today));
  const wait=S.real_today<S.today?`<div class="note">${t('The budget starts in {month}. Until then you see the situation on its first day.',{month:mname(S.start)})}</div>`:'';
  const chk=Math.abs(b.check)>=100?`<button class="row sheet" data-go="accounts" style="margin-top:12px"><b>${t('To reconcile')}</b><span class="amt neg">${eur(b.check)}</span><span class="sub">${b.check<0?t('There is less money in the accounts than expected: an expense is missing or a balance is old.'):t('There is more money in the accounts than expected: a deposit is missing or a balance is old.')}</span></button>`:'';
  const asks=S.users.filter(u=>u.status==='pending');
  return `${asks.length?`<div class="sheet" style="margin-bottom:12px">${asks.map(ask).join('')}</div>`:''}${S.backup_problem?`<button class="note bad" data-go="admin" style="display:block;width:100%;text-align:left;margin-bottom:12px">${t('The copies on Google Drive are not being made: open Administration.')}</button>`:''}${wait}<section class="sheet day">
    <div><div class="mut small">${core.length?t('Everyday spending, as of today'):t('Everyday spending')}</div><div class="big ${cls(b.core)}">${core.length?eur(b.core):'–'}</div><div class="mut small">${core.length?core.map(c=>esc(c.name)).join(', '):t('Choose its categories in Budget')}</div></div>
    <div><div class="mut small">${t('All categories')}</div><div class="mid ${cls(b.residuals)}">${eur(b.residuals)}</div>${S.cats.some(c=>c.fund)?`<div class="mut small">${t('Without funds')} <span class="${cls(nofund)}">${eur(nofund)}</span></div>`:''}</div></section>${chk}
  <h2>${mname(S.month)}</h2>
  <div class="sheet">${S.cats.filter(c=>!c.archived||c.end).map(c=>`<button class="row" data-cat="${c.id}">
    <b>${esc(c.name)}</b><span class="amt ${cls(c.today)}">${eur(c.today)}</span>${meter(c)}
    <span class="sub"><span>${t('Spent {a} of {b}',{a:eur0(c.spent),b:eur0(c.budget)})}</span><span>${t('At month end')} <span class="${cls(c.end)}">${eur0(c.end)}</span></span></span></button>`).join('')}</div>
  <p class="small mut">${t('The figure on the right is what is left today if the budget is used up a little every day. In the bar, the fill is what has been spent and the tick is today.')}</p>`;
},
movements(){
  if(Own.on)return Own.tabs()+Own.view();
  const ms=[...Array(12)].map((_,i)=>S.year+'-'+String(i+1).padStart(2,'0')).filter(m=>m>=S.start&&m<=S.month).reverse();
  if(mon===null||mon!==''&&!ms.includes(mon))mon=ms[0]??'';
  let L=S[seg].filter(x=>!mon||x.date.startsWith(mon));
  if(seg==='tx'&&fcat)L=L.filter(x=>x.cat===+fcat);
  const segs=[['tx',t('Expenses')],['deposits',t('Deposits')],['extras',t('One-offs')],['transfers',t('Transfers')],['moves',t('Between accounts')]];
  const what=x=>seg==='tx'?cat(x.cat).name:seg==='deposits'?per(x.person).name:seg==='extras'?t('One-off'):seg==='moves'?t('{a} to {b}',{a:box(x.src)?.name??'?',b:box(x.dst)?.name??'?'}):t('{a} to {b}',{a:cat(x.src).name,b:cat(x.dst).name});
  let h=`${Own.tabs()}<div class="seg">${segs.map(([k,n])=>`<button data-seg="${k}" aria-pressed="${seg===k}">${n}</button>`).join('')}</div>
  <div class="two"><select id="fmon" aria-label="${t('Month')}"><option value="">${t('All of {year}',{year:S.year})}</option>${ms.map(m=>`<option value="${m}" ${m===mon?'selected':''}>${mname(m)}</option>`).join('')}</select>
  ${seg==='tx'?`<select id="fcat" aria-label="${t('Category')}"><option value="">${t('All categories')}</option>${S.cats.map(c=>`<option value="${c.id}" ${+fcat===c.id?'selected':''}>${esc(c.name)}</option>`).join('')}</select>`:yearSel()}</div>`;
  if(seg==='deposits'){
    const ix=mon?[+mon.slice(5)-1]:ms.map(m=>+m.slice(5)-1);
    h+=`<div class="sheet" style="margin-top:12px">${S.people.map(p=>{const a=sum(ix.map(i=>p.months[i].in)),q=sum(ix.map(i=>p.months[i].quota));
      return `<div class="row"><b>${esc(p.name)}</b><span class="amt">${eur(a)}</span><span class="sub"><span>${t('Share {a}',{a:eur(q)})}</span><span>${a>=q?t('{a} more',{a:eur(a-q)}):t('{a} missing',{a:eur(q-a)})}</span></span></div>`}).join('')}</div>`;
  }
  if(seg==='extras')h+=`<p class="small mut">${t('Costs outside the budget, paid with the savings, and extra income such as interest.')}</p>`;
  if(seg==='transfers')h+=`<p class="small mut">${t('They move leftovers from one category to another, without changing the monthly budgets.')}</p>`;
  if(seg==='moves')h+=`<p class="small mut">${t('Withdrawals, top-ups and other moves between your accounts: they are neither income nor expenses.')}</p>`;
  if(seg==='moves'&&S.recurring.length)h+=`<h2>${t('They repeat by themselves')}</h2><div class="sheet">${S.recurring.map(r=>`<button class="row" data-rec="${r.id}"><b>${esc(r.note||t('{a} to {b}',{a:box(r.src)?.name,b:box(r.dst)?.name}))}</b><span class="amt">${eur(r.amount)}</span><span class="sub"><span>${EVERY().find(([k])=>+k===r.every)?.[1]??t('Every {n} months',{n:r.every})}</span><span>${t('Next on {date}',{date:dshort(r.next)})}</span></span></button>`).join('')}</div><h2>${t('Done')}</h2>`;
  if(!L.length)return h+`<div class="sheet pad" style="margin-top:12px">${t('Nothing here yet. Use the button below to add.')}</div>`;
  h+=`<div class="sheet" style="margin-top:12px"><div class="row sum"><span>${L.length===1?t('1 movement'):t('{n} movements',{n:L.length})}</span><span class="amt">${eur(sum(L.map(x=>x.amount)))}</span></div></div>`;
  let last='';const G=[];
  for(const x of L){if(x.date!==last){G.push([x.date,[]]);last=x.date}G.at(-1)[1].push(x)}
  return h+G.map(([d,xs])=>`<h2>${cap(dlong(d))}</h2><div class="sheet">${xs.map(x=>`<button class="row" data-edit="${x.id}"><b>${esc(x.note||what(x))}</b><span class="amt">${eur(x.amount)}</span><span class="sub"><span>${esc([x.note?what(x):'',box(x.account)?.name??(x.tied!==undefined?t('from a personal account'):'')].filter(Boolean).join(', '))}</span><span>${esc(cap(x.by_user))}</span></span></button>`).join('')}</div>`).join('');
},
trends(){
  if(Own.on)return Own.tabs()+Own.stats();
  const a=S.actual,upto=S.year<curYear()?12:S.year>curYear()?0:+S.month.slice(5);
  return `${Own.tabs()}<div class="two">${yearSel()}<select id="acat" aria-label="${t('Category')}"><option value="">${t('All categories')}</option>${S.cats.map(x=>`<option value="${x.id}" ${+acat===x.id?'selected':''}>${esc(x.name)}</option>`).join('')}</select></div>
  <div style="height:12px"></div>
  <figure class="sheet"><figcaption>${t('Spent since the start of the year')}</figcaption><div class="leg"><span><i></i>${t('Spent')}</span><span><i class="b"></i>${t('Budget, earlier leftover included')}</span></div><div id="c1"></div></figure>
  <figure class="sheet"><figcaption>${t('Spending each month')}</figcaption><div class="leg"><span><i class="q"></i>${t('Spent')}</span><span><i class="q" style="background:var(--ochre)"></i>${t('Over budget')}</span><span><i class="b"></i>${t('Budget for the month')}</span></div><div id="c2"></div></figure>
  <figure class="sheet"><figcaption>${t('Left at month end')}</figcaption><div class="leg"><span><i class="q"></i>${t('Up to this month')}</span><span><i class="g"></i>${t('If nothing else is spent')}</span></div><div id="c3"></div></figure>
  <h2>${t('{year} so far',{year:S.year})}</h2><div class="sheet">
  ${R(t('Paid into the shared account'),a.in)}${R(t('Spending in categories'),-a.spent)}${R(t('Fixed costs'),-a.fixed)}${a.extras?R(t('One-offs'),-a.extras):''}
  ${SUM(t('Net savings, investments included'),a.net)}
  ${a.invest||a.net_pct!==null?R(t('Of which invested'),a.invest,a.net_pct===null?'':`<span>${t('Savings are {p}% of the deposits',{p:nf.format(a.net_pct)})}</span>`):''}</div>
  <h2>${t('Categories compared')}</h2><p class="small mut">${t('Spent against the budget of the months started. "Ahead" and "behind" also count the earlier leftover.')}</p><div class="sheet">${S.cats.map(x=>({x,s:sum(x.year.spent),b:sum(x.year.budget.slice(0,upto))})).sort((p,q)=>q.s-p.s).map(({x,s,b})=>`<button class="row" data-cat="${x.id}"><b>${esc(x.name)}</b><span class="amt">${eur(s)}</span><div class="bar" aria-hidden="true"><i class="${s>b?'over':''}" style="width:${Math.max(0,Math.min(100,s/Math.max(s,b,1)*100))}%"></i></div><span class="sub"><span>${t('Of {a}',{a:eur0(b)})}</span><span>${x.days===null||S.year!==curYear()?'':x.days>=0?t('{n} days ahead',{n:x.days}):t('{n} days behind',{n:-x.days})}</span></span></button>`).join('')}</div>
  <h2>${t('Month by month')}</h2><div class="sheet scroll">${table()}</div>`;
},
accounts(){
  if(Wealth.on)return Wealth.tabs()+Wealth.view();
  const b=S.balance,ok=Math.abs(b.check)<100,kinds=Object.fromEntries(KINDS());
  return `${Wealth.tabs()}<div class="sheet">${S.accounts.map(a=>`<button class="row" data-acc="${a.id}"><b>${esc(a.name)}${a.kind==='account'?'':`<span class="tag">${kinds[a.kind]}</span>`}</b><span class="amt">${eur(a.kind==='debt'?-a.balance:a.balance)}</span><span class="sub"><span>${esc(a.note)}</span><span>${ago(a.at)}</span></span></button>`).join('')}
  ${SUM(t('Total'),b.money)}</div>${S.accounts.length>1?`<div class="acts"><button data-act="money">${t('Move money')}</button></div>`:''}
  <div class="note ${ok?'':'bad'}" style="margin-top:14px"><b>${ok?t('The accounts reconcile'):t('To reconcile: {a}',{a:eur(b.check)})}</b><p class="small" style="margin-bottom:0">${ok?(b.check?t('Difference of {a} between the money in the accounts and what the movements say.',{a:eur(b.check)}):t('The money in the accounts matches the movements recorded.')):b.check<0?t('There is less money than the movements say. Update the balances, then look for an expense that was not recorded.'):t('There is more money than the movements say. Update the balances, then look for a deposit that was not recorded.')}</p>${b.check?`<button data-act="balance" style="margin-top:10px">${t('Write off the difference')}</button>`:''}</div>
  <h2>${t('What can really be spent')}</h2><div class="sheet">
  ${R(t('Total in the accounts'),b.money)}${R(t('Savings put aside'),-b.savings,`<span>${t('Starting savings plus deposits, minus the budgets of the months started')}</span>`)}
  ${SUM(t('Total balance'),b.total)}${R(t('Fixed costs still to be charged'),-b.unpaid)}
  ${SUM(t('Balance after fixed costs'),b.after_fixed)}${R(t('Budget of the days left this month'),-b.to_mature)}
  ${SUM(t('Balance as of today'),b.today)}
  ${R(t('Left in all categories'),b.residuals,`<span>${t('If everything is recorded it equals the balance as of today')}</span>`)}</div>
  ${S.fixed.some(f=>f.amount)?`<h2>${t('Fixed costs in {month}',{month:mname(S.month)})}</h2><div class="sheet">${S.fixed.filter(f=>f.amount).map(f=>`<div class="row"><span>${esc(f.name)}</span><span class="amt">${eur(f.amount)}</span><span class="sub"><span>${f.paid?t('Charged on day {d}',{d:f.day}):t('Due on day {d}',{d:f.day})}</span><span>${esc(box(f.account)?.name||'')}</span></span></div>`).join('')}</div>`:''}`;
},
budget(){
  const a=S.annual,ok=a.saving_pct>=a.goal,tb=sum(live().map(c=>c.budget)),old=S.cats.filter(c=>c.archived);
  return `<div style="max-width:210px;margin-bottom:12px">${yearSel()}</div>
  <section class="sheet day"><div><div class="mut small">${t('Savings planned for {year}',{year:S.year})}</div><div class="big ${ok?'':'neg'}">${nf.format(a.saving_pct)}%</div><div class="mut small">${ok?t('Above the goal of {goal}%',{goal:nf0.format(a.goal)}):t('Below the goal of {goal}%',{goal:nf0.format(a.goal)})}</div></div>
  <div><div class="mut small">${t('In a year, investments included')}</div><div class="mid ${cls(a.saving)}">${eur0(a.saving)}</div>${a.personal?`<div class="mut small">${t('{p}% with what stays personal',{p:nf.format(a.saving_all_pct)})}</div>`:''}</div></section>
  <h2>${t('Categories')}</h2><div class="sheet">${live().map(c=>`<button class="row" data-bcat="${c.id}"><b>${esc(c.name)}${c.core?`<span class="tag">${t('everyday')}</span>`:''}${c.fund?`<span class="tag">${t('fund')}</span>`:''}</b><span class="amt">${eur0(c.budget)}</span></button>`).join('')}
  <div class="row sum"><span>${t('Total per month')}</span><span class="amt">${eur0(tb)}</span></div></div><div class="acts"><button data-act="newcat">${t('Add category')}</button><button data-act="move">${t('Move leftover')}</button></div>
  ${old.length?`<details class="sheet" style="margin-top:12px"><summary>${t('Archived categories')}</summary>${old.map(c=>`<button class="row" data-bcat="${c.id}"><b>${esc(c.name)}</b><span class="amt">${eur0(c.end)}</span></button>`).join('')}</details>`:''}
  <h2>${t('Fixed costs')}</h2><div class="sheet">${S.fixed.filter(f=>f.amount||sum(f.year.plan)).map(f=>`<button class="row" data-fix="${f.id}"><b>${esc(f.name)}${f.invest?`<span class="tag">${t('investment')}</span>`:''}</b><span class="amt">${eur(f.amount)}</span><span class="sub"><span>${t('Day {d}',{d:f.day})}${box(f.account)?', '+esc(box(f.account).name):''}</span><span>${S.year}: ${eur0(sum(f.year.plan))}</span></span></button>`).join('')||`<div class="pad mut">${t('No fixed costs.')}</div>`}</div><div class="acts"><button data-act="newfix">${t('Add fixed cost')}</button></div>
  <h2>${t('People and income')}</h2><div class="sheet">${S.people.map(p=>{const x=p.terms;return x?`<button class="row" data-per="${p.id}"><b>${esc(p.name)}</b><span class="amt">${eur0(x.quota)}</span><span class="sub"><span>${t('{a} for {n} salaries, {p}% shared',{a:eur0(x.salary),n:x.months,p:nf0.format(x.share)})}</span></span></button>`:''}).join('')}</div><div class="acts"><button data-act="newper">${t('Add person')}</button></div>
  <h2>${t('Plan for {year}',{year:S.year})}</h2><div class="sheet">${R(t('Paid into the shared account'),a.common)}${a.bonus?R(t('Other income'),a.bonus):''}${R(t('Budget and fixed costs'),-a.plan_total)}
  ${SUM(t('Left over'),a.margin)}${a.invest?R(t('Investments'),a.invest)+SUM(t('Savings'),a.saving):''}${a.personal?R(t('Salaries that stay personal'),a.personal):''}</div>
  <h2>${t('Settings')}</h2><div class="sheet"><button class="row" data-act="settings"><b>${t('General')}</b><span class="amt">${S.currency}</span><span class="sub">${t('Language, currency, goal, first month, starting savings')}</span></button>
  ${S.admin?`<button class="row" data-go="admin"><b>${t('Administration')}</b><span class="amt small">${S.mail?'':t('To set up')}</span><span class="sub">${t('Emails, backups and administrators of this server')}</span></button>`:''}
</div>
  <h2>${t('Access')}</h2><div class="sheet"><button class="row" data-act="me"><b>${esc(S.me)}</b><span class="amt small">${t('It is you')}</span><span class="sub"><span>${esc(S.email||t('Add your email'))}</span><span>${t('Email and password')}</span></span></button>
  ${S.users.filter(u=>u.name!==S.me).map(u=>u.status==='pending'?ask(u):`<div class="row"><b>${esc(u.name)}</b>${u.status==='new'?`<button class="danger small" data-refuse="${u.id}">${t('Remove')}</button><span class="sub">${t('Chooses email and password at the first sign-in')}</span>`:''}</div>`).join('')}</div>
  <div class="acts"><button data-act="logout">${t('Sign out')}</button></div>
  ${S.mail?'':`<p class="small mut">${S.admin?t('Emails are not set up: without them a forgotten password needs a code created on the server. You can set them up in Administration.'):t('This server cannot send emails yet: if you forget the password, ask the administrator for a code.')}</p>`}
  <h2>${t('Data')}</h2><div class="sheet pad"><p>${t('Export {year} to Excel, or download a copy of everything to keep safe.',{year:S.year})}</p><div class="acts"><a class="btn" href="/api/export.xlsx?year=${S.year}&lang=${LANG}" download>${t('Export to Excel')}</a><a class="btn" href="/api/backup" download>${t('Download a copy')}</a><button data-act="restore">${t('Restore a copy')}</button><button class="danger" data-act="reset">${t('Start over')}</button></div><p class="small mut" style="margin-bottom:0">${t('Version {v}',{v:S.version})}</p></div>`;
},
admin(){
  const m=Admin||{},on=!!m.host,act=S.users.filter(u=>u.status==='active');
  return `<button class="link" data-go="budget" style="margin:-4px 0 8px">${t('Back to Budget')}</button>
  <h2 style="margin-top:0">${t('Emails')}</h2><p class="small mut">${t('They are used to send the code to those who forget their password.')}</p>
  <div class="sheet">${!Admin?`<div class="pad mut">${t('Loading…')}</div>`:on?`<div class="row"><span>${t('Mail server')}</span><span class="amt">${esc(m.host)}</span></div><div class="row"><span>${t('Port')}</span><span class="amt">${m.port}</span></div>${m.user?`<div class="row"><span>${t('User')}</span><span class="amt">${esc(m.user)}</span></div>`:''}<div class="row"><span>${t('Sender')}</span><span class="amt">${esc(m.from||m.user)}</span></div><div class="row"><span>${t('Password')}</span><span class="amt">${m.has_password?t('Set'):t('None')}</span></div>`:`<div class="pad">${t('Not set up yet.')}</div>`}</div>
  ${m.source==='server'?`<p class="small mut">${t('These come from the variables of the server. What you write here takes their place.')}</p>`:''}
  <div class="acts"><button class="${on?'':'main'}" data-act="mail">${on?t('Change'):t('Set up emails')}</button>${on?`<button data-act="mailtest">${t('Send me a test email')}</button>`:''}${m.source==='app'?`<button class="danger" data-act="nomail">${t('Remove')}</button>`:''}</div>
  ${Admin?backups(Admin)+androidApp(Admin):''}
  <h2>${t('Prices of securities')}</h2><div class="sheet"><label class="row check" style="display:flex;align-items:center"><input type="checkbox" data-online ${S.online?'checked':''}><b>${t('Get them from the internet')}</b></label></div><p class="small mut">${t('The server asks Yahoo Finance, an unofficial source that may stop working. Only the codes of securities and currencies are sent, never amounts or names.')}</p>
  <h2>${t('Administrators')}</h2><p class="small mut">${t('Only they see this page.')}</p>
  <div class="sheet">${act.map(u=>`<label class="row check" style="display:flex;align-items:center"><input type="checkbox" data-admin="${u.id}" ${u.admin?'checked':''}><b>${esc(u.name)}</b>${u.name===S.me?`<span class="tag">${t('It is you')}</span>`:''}</label>`).join('')}</div>`;
}};
const when=s=>new Intl.DateTimeFormat(LOCALE(),{weekday:'short',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}).format(new Date(s*1000));
const size=n=>n>1e6?nf.format(n/1e6)+' MB':nf0.format(Math.max(1,n/1e3))+' kB';
function copyName(n){
  const v=n.match(/^before-v([\d.]+)-\d/);
  return v?t('Before version {v}',{v:v[1]}):n.startsWith('before-restore')?t('Before a restore'):n.startsWith('before-reset')?t('Before starting over'):/^conti-\d{4}-/.test(n)?t('Copy of the day'):n;
}
function androidApp({app:a,phones:p}){
  return `<h2>${t('Android app')}</h2><p class="small mut">${t('Load a new version here: the phones find it when the app is opened, or within about a day, and ask to update.')}</p>
  <div class="sheet"><div class="row"><span>${t('Version handed out')}</span><span class="amt">${a?esc(a.version):t('None')}</span>${a?`<span class="sub">${t('Loaded on {date}',{date:when(a.at)})}</span>`:''}</div>${p.map(x=>`<div class="row"><b>${esc(x.name)}</b><span class="amt">${esc(x.version)}</span><span class="sub"><span>${esc(x.model)}, ${t('seen {date}',{date:when(x.seen)})}</span><span class="${a&&x.code<a.code?'neg':''}">${a?x.code<a.code?t('to update'):t('up to date'):''}</span></span></div>`).join('')}</div>
  <div class="acts"><button class="${a?'':'main'}" data-act="apk">${t('Load a new version')}</button>${a?`<button class="danger" data-act="noapk">${t('Remove')}</button>`:''}</div>`;
}
function backups({drive:d,copies:c}){
  return `<h2>${t('Full copy')}</h2><p class="small mut">${t('Everything of everybody: budget, wealth, personal items of each user and accounts. Keep it in a safe place.')}</p>
  <div class="acts"><button class="main" data-act="fullcopy">${t('Download everything')}</button><button data-act="fullrestore">${t('Load a full copy')}</button></div>
  <details class="sheet" style="margin-top:12px"><summary>${t('Copies on the server')}</summary>${c.map(x=>`<div class="row"><b>${esc(copyName(x.name))}</b><span class="amt small">${size(x.size)}</span><span class="sub">${when(x.at)}</span><div class="acts" style="margin-top:6px"><button data-copy="${esc(x.name)}">${t('Download')}</button><button data-back="${esc(x.name)}">${t('Restore')}</button></div></div>`).join('')}</details>
  <p class="small mut">${t('Before a new version opens the data for the first time, a copy is kept here.')}</p>
  <h2>${t('Backup on Google Drive')}</h2>
  ${d.on?`<div class="sheet"><div class="row"><span>${t('Last copy')}</span><span class="amt">${d.last?when(d.last):t('None yet')}</span></div><div class="row"><span>${t('Every evening at')}</span><span class="amt">${d.time}</span></div><div class="row"><span>${t('Folder on the Drive')}</span><span class="amt">${esc(d.folder)}</span></div></div>
   ${d.error?`<div class="note bad" style="margin-top:12px">${d.error==='refused'?t('Google access has expired or was removed: connect the account again'):t('The last copy did not succeed: it is tried again every half an hour.')}</div>`:''}
   <p class="small mut">${t('The last {n} copies are kept, the older ones go to the bin of the Drive.',{n:d.keep})}</p>
   <div class="acts"><button data-act="drivenow">${t('Copy now')}</button><button data-act="drivetime">${t('Change the time')}</button><button data-act="driveon">${t('Connect again')}</button><button class="danger" data-act="driveoff">${t('Disconnect')}</button></div>`
  :`<div class="sheet pad"><p>${t('Every evening a full copy goes to your Google Drive. The app only sees the files it makes itself.')}</p><p class="small">${t('It is set up once, in Google Cloud:')}</p><ol class="small how"><li>${t('On console.cloud.google.com create a project and enable "Google Drive API".')}</li><li>${t('Fill in the consent screen as an external app, then publish it: it must be "In production", otherwise access expires after 7 days.')}</li><li>${t('Create an OAuth client of type "TVs and limited input devices" and copy its ID and secret.')}</li></ol><button class="main" data-act="driveon">${t('Connect Google Drive')}</button></div>`}`;
}
const ask=u=>`<div class="row ask"><b>${t('{name} asks to get in',{name:esc(u.name)})}</b><span class="sub">${esc(u.email||'')}</span><div class="acts" style="margin-top:6px"><button class="main" data-approve="${u.id}">${t('Let in')}</button><button data-refuse="${u.id}">${t('Refuse')}</button></div></div>`;
const yearSel=()=>`<select id="fyear" aria-label="${t('Year')}">${S.years.map(y=>`<option ${y===S.year?'selected':''}>${y}</option>`).join('')}</select>`;
function ago(x){if(!x)return'';const d=Math.floor((Date.now()/1000-x)/86400);return d<1?t('Checked today'):d===1?t('Checked yesterday'):t('Checked {n} days ago',{n:d})}
function table(){
  const N=[...Array(12).keys()],ix=N.filter(i=>S.year+'-'+String(i+1).padStart(2,'0')>=S.start),tr=(n,v,h)=>`<tr${h?' style="font-weight:700"':''}><td>${esc(n)}</td>${ix.map(i=>`<td>${v[i]?nf.format(v[i]/100):'–'}</td>`).join('')}<td><b>${nf.format(sum(v)/100)}</b></td></tr>`;
  const spent=N.map(i=>sum(S.cats.map(c=>c.year.spent[i]))),fx=N.map(i=>sum(S.fixed.map(f=>f.year.paid[i])));
  return `<table><thead><tr><th>${t('Spent')}</th>${ix.map(i=>`<th>${cap(M3[i])}</th>`).join('')}<th>${t('Total')}</th></tr></thead><tbody>${S.cats.map(c=>tr(c.name,c.year.spent)).join('')}${tr(t('Total categories'),spent,1)}${S.fixed.map(f=>tr(f.name,f.year.paid)).join('')}${tr(t('Total with fixed costs'),spent.map((x,i)=>x+fx[i]),1)}</tbody></table>`;
}

/* ---------------------------------------------------------------- charts */
function ticks(lo,hi){const raw=(hi-lo)/4||1,p=10**Math.floor(Math.log10(raw)),s=[1,2,2.5,5,10].map(k=>k*p).find(k=>k>=raw),o=[];for(let v=Math.floor(lo/s)*s;v<hi+s*.999;v+=s)o.push(v);return o}
function plot(id,{lines=[],bars=null,refs=null,tip,names=M3.map((m,i)=>[m,MONTHS[i]]),raw=false}){
  const el=$(id),W=Math.max(300,el.clientWidth),H=W<500?210:250,P=8,T=10,B=24,N=names.length;
  const all=[0,...lines.flatMap(l=>l.v),...(bars?bars.v:[]),...(refs||[])].filter(v=>v!=null),tk=ticks(Math.min(...all),Math.max(...all,100)),lo=tk[0],hi=tk.at(-1),L=Math.max(54,Math.max(...tk.map(v=>nf0.format(v/100).length))*7+10);
  const bw=(W-L-P)/N,x=i=>L+bw*(i+.5),y=v=>T+(H-T-B)*(1-(v-lo)/(hi-lo));
  let g=tk.map(v=>`<line x1="${L}" x2="${W-P}" y1="${y(v)}" y2="${y(v)}" stroke="var(--rule)" stroke-width="${v===0?1.6:.8}"/><text x="${L-7}" y="${y(v)+4}" text-anchor="end">${nf0.format(v/100)}</text>`).join('');
  g+=names.map(([m],i)=>`<text x="${x(i)}" y="${H-6}" text-anchor="middle">${bw<30&&!raw?m.charAt(0).toUpperCase():cap(m)}</text>`).join('');
  if(bars)g+=bars.v.map((v,i)=>{if(!v)return'';const w=Math.min(24,bw-4),a=y(Math.max(v,0)),b=y(Math.min(v,0)),h=Math.max(b-a,1),r=Math.min(4,h,w/2),X=x(i)-w/2;
    const d=v>0?`M${X} ${b}V${a+r}Q${X} ${a} ${X+r} ${a}H${X+w-r}Q${X+w} ${a} ${X+w} ${a+r}V${b}Z`:`M${X} ${a}V${b-r}Q${X} ${b} ${X+r} ${b}H${X+w-r}Q${X+w} ${b} ${X+w} ${b-r}V${a}Z`;
    return `<path d="${d}" fill="${bars.c(i,v)}"/>`}).join('');
  if(refs)g+=refs.map((v,i)=>v==null?'':`<line x1="${x(i)-bw/2+1}" x2="${x(i)+bw/2-1}" y1="${y(v)}" y2="${y(v)}" stroke="var(--mut)" stroke-width="2" stroke-dasharray="4 3"/>`).join('');
  for(const l of lines){const p=l.v.map((v,i)=>v==null?null:[x(i),y(v)]).filter(Boolean);g+=`<polyline points="${p.map(q=>q.join()).join(' ')}" fill="none" stroke="${l.c}" stroke-width="2" ${l.d?'stroke-dasharray="6 5"':''} stroke-linejoin="round"/>`;
    if(!l.d&&p.length)g+=`<circle cx="${p.at(-1)[0]}" cy="${p.at(-1)[1]}" r="4.5" fill="${l.c}" stroke="var(--sheet)" stroke-width="2"/>`}
  el.innerHTML=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(t('{title}: the values are in the table at the bottom',{title:el.parentElement.querySelector('figcaption').textContent}))}">${g}<line class="cr" y1="${T}" y2="${H-B}" stroke="var(--ink)" stroke-width="1" visibility="hidden"/></svg>`;
  const svg=el.firstChild,cr=svg.querySelector('.cr'),fig=el.parentElement;let tp=null;
  svg.onpointermove=svg.onpointerdown=e=>{const b=svg.getBoundingClientRect(),i=Math.max(0,Math.min(N-1,Math.floor(((e.clientX-b.left)/b.width*W-L)/bw)));
    if(!tp){tp=document.createElement('div');tp.className='tip';fig.append(tp)}
    tp.innerHTML=`<b>${cap(names[i][1])}</b><br>${tip(i)}`;cr.setAttribute('x1',x(i));cr.setAttribute('x2',x(i));cr.setAttribute('visibility','visible');
    const px=x(i)/W*b.width+14,f=fig.clientWidth;tp.style.top=el.offsetTop+'px';tp.style.left=Math.max(4,Math.min(f-tp.offsetWidth-4,px>f/2?px-tp.offsetWidth-10:px+10))+'px'};
  svg.onpointerleave=()=>{tp?.remove();tp=null;cr.setAttribute('visibility','hidden')};
}
function charts(){
  if(Own.on){Own.charts();return}
  const cs=acat?[cat(+acat)]:S.cats,N=[...Array(12).keys()],col=k=>N.map(i=>sum(cs.map(c=>c.year[k][i])));
  const key=i=>S.year+'-'+String(i+1).padStart(2,'0'),bud=col('budget'),sp=col('spent'),mv=col('moved'),left=col('left'),op=sum(cs.map(c=>c.year.opening));
  const on=i=>key(i)>=S.start,past=i=>key(i)<=S.month;
  let a=0,b=op;const cs1=N.map(i=>{a+=sp[i];return on(i)&&past(i)?a:null}),cb=N.map(i=>{b+=bud[i]+mv[i];return on(i)?b:null});
  const sl=v=>t('Spent')+' '+eur(v),bl=v=>t('Budget')+' '+eur(v);
  plot('c1',{lines:[{v:cb,c:'var(--mut)',d:1},{v:cs1,c:'var(--fill)'}],tip:i=>(cs1[i]==null?'':sl(cs1[i])+'<br>')+bl(cb[i]??0)});
  plot('c2',{bars:{v:sp,c:(i,v)=>v>bud[i]?'var(--ochre)':'var(--fill)'},refs:bud.map((v,i)=>on(i)?v:null),tip:i=>sl(sp[i])+'<br>'+bl(bud[i])});
  plot('c3',{bars:{v:left.map((v,i)=>on(i)?v:0),c:(i,v)=>!past(i)?'var(--track)':v<0?'var(--red)':'var(--fill)'},tip:i=>t('Left')+' '+eur(on(i)?left[i]:0)});
}

/* ---------------------------------------------------------------- windows */
/* account choice: "" = leave the balances alone */
const boxOpts=k=>[...S.accounts.map(a=>[String(a.id),a.name]),...(k==='tx'?pocket():[]),['',t('No account')]];
/* a shared expense can also be paid from one's own accounts */
const pocket=()=>(S.own?.accounts??[]).filter(a=>a.kind!=='investment').map(a=>['p'+a.id,t('{name} (personal)',{name:a.name})]);
const lastBox=k=>{let v=null;try{v=localStorage.getItem('account-'+k)}catch{}return v!==null&&(v===''||box(+v)||k==='tx'&&pocket().some(([p])=>p===v))?v:S.accounts.length===1?String(S.accounts[0].id):undefined};
const boxField=(k,l,x)=>({k:'account',l,t:'opts',o:x?.own?pocket():boxOpts(x?'':k),v:x?.own?'p'+x.src:x?String(x.account??''):lastBox(k),live:x?null:o=>{
  if(o.account?.[0]==='p')return t('You pay it with your own money: it counts as an extra deposit of yours.');
  const a=box(+o.account),amt=parseAmount(o.amount??'');if(!a)return o.account===''?t('The balances do not change.'):'';
  if(o.date&&o.date<a.checked)return t('The balance does not change: you checked it on {date}, after this movement.',{date:dlong(a.checked)});
  if(!amt)return t('Balance {a}',{a:eur(a.balance)});
  const d=(k==='deposits'?amt:-amt)*(a.kind==='debt'?-1:1);return t('Balance from {a} to {b}',{a:eur(a.balance),b:eur(a.balance+d)})}});
const setBox=(k,o)=>{try{localStorage.setItem('account-'+k,o.account)}catch{}o.account=o.account?+o.account:null};
/* field: {k,l,t,v,hint,live}; t = amount text password date number check opts select months */
function form({title,intro='',fields,ok=t('Save'),save,del,delText=t('Delete')}){
  const D=$('dlg');
  const F=f=>{
    const id='f-'+f.k,h=(f.hint?`<div class="hint">${f.hint}</div>`:'')+(f.live?`<div class="hint" data-live="${f.k}" role="status"></div>`:'');
    if(f.t==='amount')return `<div class="f"><label for="${id}">${f.l}</label><div class="amount"><input id="${id}" name="${f.k}" inputmode="decimal" autocomplete="off" placeholder="${nf.format(0)}" value="${f.v==null?'':plain(f.v)}"><button type="button" data-ins="+" aria-label="${t('Plus')}">+</button><button type="button" data-ins="-" aria-label="${t('Minus')}">−</button></div><div class="hint" data-calc></div>${h}</div>`;
    if(f.t==='check')return `<label class="check"><input type="checkbox" name="${f.k}" ${f.v?'checked':''}><span>${f.l}${h}</span></label>`;
    if(f.t==='opts'||f.t==='months')return `<div class="f" role="group" aria-label="${esc(f.l)}"><div class="l">${f.l}</div><div class="opts">${f.o.map(([v,n])=>`<label><input type="${f.t==='months'?'checkbox':'radio'}" name="${f.k}" value="${esc(v)}" ${(f.t==='months'?f.v.includes(v):f.v===v)?'checked':''}><span>${esc(n)}</span></label>`).join('')}</div>${h}</div>`;
    if(f.t==='select')return `<div class="f"><label for="${id}">${f.l}</label><select id="${id}" name="${f.k}">${f.o.map(([v,n])=>`<option value="${esc(v)}" ${f.v===v?'selected':''}>${esc(n)}</option>`).join('')}</select>${h}</div>`;
    return `<div class="f"><label for="${id}">${f.l}</label><input id="${id}" name="${f.k}" type="${{date:'date',time:'time',number:'number',password:'password'}[f.t]||'text'}" ${f.mode?`inputmode="${f.mode}"`:''} ${f.t==='number'?`inputmode="decimal" step="any"`:''} ${f.t==='date'?`min="${f.min??S.start+'-01'}" max="${f.max??S.today}"`:''} ${f.list?`list="${f.list}"`:''} autocomplete="${f.ac||(f.t==='password'?'new-password':'off')}" maxlength="120" value="${esc(f.v??'')}">${h}</div>`;
  };
  D.innerHTML=`<form method="dialog" novalidate><h2 id="dt">${title}</h2>${intro?`<p class="mut" style="margin:-8px 0 0">${intro}</p>`:''}${fields.map(F).join('')}<div class="err" role="alert"></div><div class="foot"><button type="button" data-x>${t('Cancel')}</button>${del?`<button type="button" class="danger" data-del>${delText}</button>`:''}<button type="submit" class="main">${ok}</button></div></form>`;
  const fm=D.firstChild,err=fm.querySelector('.err'),go=fm.querySelector('.main');
  const run=async fn=>{err.textContent='';go.disabled=true;try{const msg=await fn();D.close();await load();if(msg)toast(typeof msg==='function'?msg():msg)}catch(e){err.textContent=e.message;go.disabled=false}};
  fm.querySelector('[data-x]').onclick=()=>D.close();
  if(del){let armed=0;fm.querySelector('[data-del]').onclick=e=>{if(!armed){armed=1;e.target.textContent=t('Tap again to confirm');return}run(del)}}
  fm.querySelectorAll('.amount').forEach(a=>{const i=a.querySelector('input'),c=a.nextElementSibling;
    const up=()=>{const v=parseAmount(i.value);c.textContent=/[+\-*\/x×−]/.test(i.value.slice(1))?(v===null?t('Finish the sum'):t('Makes {a}',{a:money(v,fields.find(f=>f.k===i.name)?.cur)})):''};
    i.oninput=up;a.querySelectorAll('[data-ins]').forEach(b=>b.onclick=()=>{i.setRangeText(b.dataset.ins,i.selectionStart,i.selectionEnd,'end');i.focus();up()})});
  fm.addEventListener('input',()=>{err.textContent=''});
  const lv=fields.filter(f=>f.live),tell=()=>{const o=Object.fromEntries(new FormData(fm));lv.forEach(f=>fm.querySelector(`[data-live="${f.k}"]`).textContent=f.live(o))};
  if(lv.length){fm.oninput=tell;fm.querySelectorAll('[data-ins]').forEach(b=>b.addEventListener('click',tell));tell()}
  fm.onsubmit=e=>{e.preventDefault();run(()=>{const o={};
    for(const f of fields){const el=fm.elements[f.k];
      if(f.t==='amount'){o[f.k]=f.opt&&!el.value.trim()?0:parseAmount(el.value);if(o[f.k]===null){fm.querySelector('#f-'+f.k).focus();throw new Error(t('Write a valid amount, for example {ex}.',{ex:nf.format(12.5)}))}}
      else if(f.t==='check')o[f.k]=el.checked;
      else if(f.t==='months')o[f.k]=[...fm.querySelectorAll(`[name="${f.k}"]:checked`)].map(x=>+x.value);
      else if(f.t==='opts'){o[f.k]=fm.querySelector(`[name="${f.k}"]:checked`)?.value;if(o[f.k]===undefined)throw new Error(t('Choose: {what}',{what:f.l}))}
      else if(f.t==='number'){o[f.k]=+String(el.value).replace(',','.');if(!el.value||!Number.isFinite(o[f.k]))throw new Error(t('Check: {what}',{what:f.l}))}
      else o[f.k]=f.t==='password'?el.value:el.value.trim()}
    return save(o)})};
  D.showModal();
  const first=fm.querySelector('.amount input');if(first&&!first.value)first.focus();
}
const send=(kind,x,o)=>api('/api/'+kind+(x?'/'+x.id:''),x?'PUT':'POST',o);
const drop=(kind,x,msg)=>x&&(async()=>{const r=await api(`/api/${kind}/${x.id}`,'DELETE');return typeof msg==='function'?msg(r.result):msg});
const catOpts=also=>S.cats.filter(c=>!c.archived||c.id===also).map(c=>[String(c.id),c.name]);
const monthOpts=()=>{const o=[];for(let m=S.start<addM(S.month,-1)?addM(S.month,-1):S.start,i=0;i<14;i++,m=addM(m,1))o.push([m,mname(m)]);return o};
const planned=()=>t('Saved: {p}% savings planned',{p:nf.format(S.annual.saving_pct)});
const dateField=x=>({k:'date',l:t('Date'),t:'date',v:x?.date??S.today});
const fromField=()=>({k:'from',l:t('In force from'),t:'select',o:monthOpts(),v:S.month,hint:t('Earlier months stay as they are.')});

function txForm(x,c){
  const whoami=S.own&&!S.own.person&&pocket().length?[{k:'person',l:t('Who are you in the budget?'),t:'opts',o:[...S.people.map(p=>[String(p.id),p.name])],v:String(x?.person??S.people[0].id),hint:t('It is used only if you pay with your own money.')}]:[];
  form({title:x?t('Edit expense'):t('New expense'),fields:[
    {k:'amount',l:t('Amount'),t:'amount',v:x?.amount,hint:t('For a refund, put a minus in front.')},
    {k:'cat',l:t('Category'),t:'opts',o:catOpts(x?.cat),v:String(x?.cat??c??'')},
    {k:'note',l:t('Note (optional)'),t:'text',v:x?.note,list:'notes'},dateField(x),boxField('tx',t('Paid from'),x),...whoami],ok:x?t('Save'):t('Add'),
   save:async o=>{o.cat=+o.cat;if(o.account?.[0]==='p'){try{localStorage.setItem('account-tx',o.account)}catch{}await Own.common(x,o)}else{delete o.person;setBox('tx',o);await send('tx',x,o)}return()=>{const k=cat(o.cat);return k.today<0?t('{name}: {a} over the pace',{name:k.name,a:eur(-k.today)}):t('{name}: {a} left as of today',{name:k.name,a:eur(k.today)})}},del:x?.own?async()=>{await api('/api/own/moves/'+x.id,'DELETE');return t('Expense deleted')}:drop('tx',x,t('Expense deleted'))});
}
function depForm(x){
  const kinds=[...new Set([t('Salary'),t('Personal expenses'),t('Extra deposit'),t('Other'),...(x?.note?[x.note]:[])])];
  const purse=x?[]:(S.own?.accounts??[]).filter(a=>a.kind!=='investment'),self=S.own?.person;
  form({title:x?t('Edit deposit'):t('New deposit'),intro:t('Money put into the shared account.'),fields:[
    {k:'person',l:t('Who'),t:'opts',o:S.people.map(p=>[String(p.id),p.name]),v:String(x?.person??S.people.find(p=>p.name.toLowerCase()===S.me.toLowerCase())?.id??'')},
    {k:'amount',l:t('Amount'),t:'amount',v:x?.amount},{k:'note',l:t('Note'),t:'opts',o:kinds.map(k=>[k,k]),v:x?.note||kinds[0]},
    {...dateField(x),hint:t('The deposit counts in the month of this date.')},boxField('deposits',t('Paid into'),x),...(purse.length&&self?[{k:'from',l:t('Comes from'),t:'opts',o:[...purse.map(a=>['p'+a.id,a.name]),['',t('None of my accounts')]],v:'',hint:t('Only you see it. The balance of that account goes down by itself.')}]:[])],ok:x?t('Save'):t('Add'),
   save:async o=>{o.person=+o.person;setBox('deposits',o);
    if(o.from){if(o.person!==self)throw new Error(t('From your accounts only your own deposits can leave'));if(!o.account)throw new Error(t('Choose: {what}',{what:t('Paid into')}));await Own.transfer({from:o.from,to:'s'+o.account,amount:o.amount,note:o.note,date:o.date});return t('Deposit saved')}
    delete o.from;await send('deposits',x,o);return t('Deposit saved')},del:drop('deposits',x,t('Deposit deleted'))});
}
function extForm(x){
  form({title:x?t('Edit one-off'):t('New one-off'),intro:t('It does not touch the budgets: it goes straight to the savings.'),fields:[{k:'amount',l:t('Amount'),t:'amount',v:x?.amount,hint:t('For extra income, such as interest or a gift, put a minus in front.')},{k:'note',l:t('Note'),t:'text',v:x?.note},dateField(x),boxField('extras',t('Account'),x)],
   ok:x?t('Save'):t('Add'),save:async o=>{setBox('extras',o);await send('extras',x,o);return t('One-off saved')},del:drop('extras',x,t('One-off deleted'))});
}
function moveForm(x){
  if(S.cats.length<2){toast(t('You need at least two categories'));return}
  const o=S.cats.map(c=>[String(c.id),`${c.name} (${eur(c.end)})`]);
  form({title:x?t('Edit transfer'):t('Move leftover'),intro:t('Moves money already set aside from one category to another. In brackets, what is left at month end.'),fields:[{k:'src',l:t('From'),t:'select',o,v:String(x?.src??S.cats[0].id)},{k:'dst',l:t('To'),t:'select',o,v:String(x?.dst??S.cats.at(-1).id)},{k:'amount',l:t('Amount'),t:'amount',v:x?.amount},{k:'note',l:t('Note (optional)'),t:'text',v:x?.note},dateField(x)],
   ok:x?t('Save'):t('Move'),save:async f=>{f.src=+f.src;f.dst=+f.dst;await send('transfers',x,f);return t('Leftover moved')},del:drop('transfers',x,t('Transfer deleted'))});
}
const EVERY=()=>[['0',t('Never')],['1',t('Every month')],['2',t('Every 2 months')],['3',t('Every 3 months')],['6',t('Every 6 months')],['12',t('Every year')]];
const dshort=d=>new Intl.DateTimeFormat(LOCALE(),{day:'numeric',month:'long',year:'numeric'}).format(new Date(d+'T12:00'));
const nextYear=()=>{const d=new Date(S.real_today+'T12:00');d.setDate(d.getDate()+365);return d.toISOString().slice(0,10)};
function recForm(r){
  const o=S.accounts.map(a=>[String(a.id),a.name]);
  form({title:t('Repeated move'),intro:t('The moves already done do not change.'),fields:[{k:'src',l:t('From'),t:'select',o,v:String(r.src)},{k:'dst',l:t('To'),t:'select',o,v:String(r.dst)},{k:'amount',l:t('Amount'),t:'amount',v:r.amount},{k:'every',l:t('Repeat'),t:'select',o:EVERY().slice(1),v:String(r.every)},{k:'date',l:t('Next time'),t:'date',v:r.next,min:S.real_today,max:nextYear()},{k:'note',l:t('Note (optional)'),t:'text',v:r.note}],
   save:async f=>{f.src=+f.src;f.dst=+f.dst;f.every=+f.every;await api('/api/recurring/'+r.id,'PUT',f);return t('Saved')},del:async()=>{await api('/api/recurring/'+r.id,'DELETE');return t('It will not repeat any more')},delText:t('Stop')});
}
function moneyForm(x){
  const o=S.accounts.map(a=>[String(a.id),`${a.name} (${eur(a.kind==='debt'?-a.balance:a.balance)})`]);
  form({title:x?t('Edit move'):t('Move money'),intro:t('Withdrawals, top-ups and other moves between your accounts: they are neither income nor expenses.'),fields:[{k:'src',l:t('From'),t:'select',o,v:String(x?.src??S.accounts[0]?.id)},{k:'dst',l:t('To'),t:'select',o,v:String(x?.dst??S.accounts[1]?.id)},{k:'amount',l:t('Amount'),t:'amount',v:x?.amount},{k:'note',l:t('Note (optional)'),t:'text',v:x?.note},{...dateField(x),max:x?S.today:nextYear()},...(x?[]:[{k:'every',l:t('Repeat'),t:'select',o:EVERY(),v:'0',hint:t('It is recorded by itself on the same day, starting from the date above.')}])],
   ok:x?t('Save'):t('Move'),save:async f=>{f.src=+f.src;f.dst=+f.dst;f.every=+f.every||0;if(f.every){await api('/api/recurring','POST',f);seg='moves';return t('From now on it repeats by itself')}await send('moves',x,f);return t('Money moved')},del:drop('moves',x,t('Move deleted'))});
}
function accForm(a){
  form({title:a?esc(a.name):t('New account'),fields:[{k:'balance',l:t('Current balance'),t:'amount',v:a?.balance,hint:a?t('Copy the real balance here: if it differs, a movement is missing. You can also write a sum, for example 150+102.'):t('You can also write a sum, for example 150+102.')},{k:'name',l:t('Name'),t:'text',v:a?.name},{k:'kind',l:t('Type'),t:'opts',o:KINDS(),v:a?.kind??'account'},{k:'note',l:t('Note (optional)'),t:'text',v:a?.note}],
   save:async o=>{await send('accounts',a,o);return t('Balance updated')},del:drop('accounts',a,t('Account deleted'))});
}
function catForm(c){
  form({title:c?esc(c.name):t('New category'),intro:c?.archived?t('Archived: saving brings it back.'):'',fields:[{k:'budget',l:t('Budget per month'),t:'amount',v:c?.budget},fromField(),{k:'name',l:t('Name'),t:'text',v:c?.name},
    ...(c?[{k:'opening',l:t('Already set aside before {month}',{month:mname(S.start)}),t:'amount',v:c.opening0,opt:1}]:[]),
    {k:'core',l:t('Everyday spending: it is part of the large figure in Today'),t:'check',v:c?.core},{k:'fund',l:t('Fund for later, such as holidays: left out of "Without funds"'),t:'check',v:c?.fund}],
   save:async o=>{await send('categories',c,o);return planned},del:c?.archived?null:drop('categories',c,r=>r==='archived'?t('Category archived'):t('Category deleted')),delText:c?.used?t('Archive'):t('Delete')});
}
function fixForm(f){
  form({title:f?esc(f.name):t('New fixed cost'),fields:[{k:'amount',l:t('Amount per month'),t:'amount',v:f?.amount},fromField(),...(f?[{k:'only',l:t('Only for that month'),t:'check',v:false,hint:t('For example an insurance that costs more in July.')}]:[]),{k:'name',l:t('Name'),t:'text',v:f?.name},{k:'day',l:t('Day it is charged'),t:'number',v:f?.day??1},{k:'account',l:t('Paid from'),t:'opts',o:boxOpts(),v:String(f?.account??''),hint:t('On the day it is charged the balance goes down by itself.')},{k:'invest',l:t('It is an investment: it counts as savings'),t:'check',v:f?.invest},...(S.targets.length?[{k:'target',l:t('If it is an investment, it goes into'),t:'opts',o:[...S.targets.map(x=>[String(x.id),x.name]),['',t('No account')]],v:String(f?.target??''),hint:t('On that day the money reaches the cash of the investment account, from the next charge on.'),live:o=>o.target&&!o.account?t('Choose also the account it is paid from: otherwise the money would seem to come from nowhere.'):''}]:[])],
   save:async o=>{o.account=o.account?+o.account:null;if('target' in o)o.target=o.invest&&o.target?+o.target:null;await send('fixed',f,o);return planned},del:drop('fixed',f,r=>r==='ended'?t('Fixed cost ended'):t('Fixed cost deleted')),delText:t('End')});
}
function perForm(p){const x=p?.terms||{salary:null,months:12,share:100,vouchers:0,step:0,doubles:''};
  form({title:p?esc(p.name):t('New person'),fields:[{k:'name',l:t('Name'),t:'text',v:p?.name},{k:'salary',l:t('Net monthly salary'),t:'amount',v:x.salary},fromField(),{k:'months',l:t('Salaries per year'),t:'number',v:x.months},{k:'share',l:t('Share in %'),t:'number',v:x.share},
    {k:'vouchers',l:t('Deduction per month'),t:'amount',v:x.vouchers,opt:1,hint:t('Taken off the share, for example meal vouchers already used for the shared shopping.')},{k:'step',l:t('Round the share to'),t:'opts',o:[['0',t('No rounding')],['5000',eur0(5000)],['10000',eur0(10000)]],v:String(x.step)},{k:'doubles',l:t('Months with a double salary'),t:'months',o:M3.map((m,i)=>[String(i+1),cap(m)]),v:x.doubles.split(',')},],
   save:async o=>{o.step=+o.step;await send('people',p,o);return planned},del:S.people.length>1?drop('people',p,t('Person deleted')):null});
}
function setForm(){
  form({title:t('General'),fields:[{k:'lang',l:t('Language'),t:'select',o:Object.entries(LANGS),v:LANG,hint:t('Only on this device.')},{k:'currency',l:t('Currency'),t:'select',o:[...new Set([S.currency,...CURRENCIES])].map(c=>[c,c]),v:S.currency,hint:t('It changes the symbol, it does not convert the amounts.')},{k:'goal',l:t('Savings goal in %'),t:'number',v:S.annual.goal},{k:'bonus',l:t('Other income per year'),t:'amount',v:S.annual.bonus,opt:1,hint:t('Refunds, benefits or bonuses that go into the shared budget. Leave empty if there are none.')},
    {k:'start',l:t('First month'),t:'select',o:[...Array(14)].map((_,i)=>addM(S.real_today.slice(0,7),1-i)).concat(S.start).filter((m,i,a)=>a.indexOf(m)===i).sort().map(m=>[m,mname(m)]),v:S.start},{k:'savings',l:t('Starting savings'),t:'amount',v:S.annual.opening_savings,opt:1}],
   save:async o=>{const l=o.lang;delete o.lang;await api('/api/settings','PUT',o);setLang(l);return t('Saved')}});
}
function meForm(){
  form({title:S.email?t('Email and password'):t('Add your email'),intro:S.email?'':t('It is used to get back in if you forget the password.'),fields:[{k:'email',l:t('Email'),t:'text',v:S.email},...(S.email?[{k:'password',l:t('New password'),t:'password',hint:t('Leave empty to keep the current one.')}]:[]),{k:'current',l:t('Current password'),t:'password',ac:'current-password'}],
   save:async o=>{await api('/api/me','PUT',o);return o.password?t('Saved: the other devices will have to sign in again'):t('Saved')}});
}
function logout(){form({title:t('Sign out'),fields:[{k:'everywhere',l:t('On all my devices'),t:'check',v:false}],ok:t('Sign out'),save:async o=>{await api('/api/logout','POST',o);Wealth.forget();Own.forget();asked=false;year=mon=null;fcat=acat=''}})}
async function user(i,method){try{await api('/api/users/'+i,method);await load();toast(method==='PUT'?t('Now they can sign in'):t('Removed'))}catch(e){alertBox(e.message)}}
async function mailTest(){toast(t('Sending…'));try{await api('/api/admin/mail-test','POST',{lang:LANG});toast(t('Sent to {email}',{email:S.email}))}catch(e){alertBox(e.message)}}
function mailForm(){const m=Admin?.host?Admin:{host:'smtp.gmail.com',port:587,user:'',from:''};
  form({title:t('Emails'),intro:t('With Gmail leave server and port as they are. The password is not the usual one: create an "app password" in your Google account, under Security, after turning on 2-step verification.'),fields:[
    {k:'host',l:t('Mail server'),t:'text',v:m.host},{k:'port',l:t('Port'),t:'number',v:m.port,hint:t('587 for most providers, 465 for some.')},{k:'user',l:t('User'),t:'text',v:m.user,hint:t('Usually your full email address.')},
    {k:'password',l:t('Password'),t:'password',hint:m.has_password?t('Leave empty to keep the current one.'):''},{k:'from',l:t('Sender (optional)'),t:'text',v:m.from===m.user?'':m.from,hint:t('The address the emails come from, if it is different from the user.')}],
   save:async o=>{await api('/api/admin/mail','PUT',o);Admin=null;return t('Saved. Now send yourself a test email')}});
}
function noMail(){form({title:t('Remove the email settings?'),intro:t('Whoever forgets the password will need a code created on the server.'),fields:[],ok:t('Remove'),save:async()=>{await api('/api/admin/mail','DELETE');Admin=null;return t('Removed')}})}
/* full copies: the password is asked again, because they hold the data of everybody */
function askPass(title,intro,ok,go,more=[]){form({title,intro,fields:[...more,{k:'password',l:t('Your password'),t:'password',ac:'current-password'}],ok,save:async o=>{const {ticket}=await api('/api/admin/ticket','POST',{password:o.password});return go(encodeURIComponent(ticket),o)}})}
const nameQ=n=>n?'&name='+encodeURIComponent(n):'';
function fullCopy(n){askPass(t('Download everything'),t('The file holds the data of all users, personal items included, and lets whoever has it restore them.'),t('Download'),k=>{const a=document.createElement('a');a.href='/api/admin/full-copy?t='+k+nameQ(n);a.download='';document.body.append(a);a.click();a.remove();return t('Download started')})}
function fullRestore(file,n){
  askPass(t('Replace everything?'),t('{file} takes the place of everything, for all users: budget, wealth, accounts and passwords. Afterwards everybody signs in again, with the password they had then. A copy of the present data stays on the server.',{file:esc(n?copyName(n):file.name)}),t('Replace'),async(k,o)=>{
    const r=await fetch('/api/admin/restore?t='+k+nameQ(n)+(o.newer?'&newer=1':''),{method:'POST',body:file||'',credentials:'same-origin'}).catch(()=>{throw new Error(t('The server is not answering. Check the network and try again: nothing has been lost.'))});
    const j=await r.json().catch(()=>({}));
    if(r.status===409)throw new Error(t('This copy was made by a newer version: what this one does not know would be lost. To go on anyway tick the box above.'));
    if(!r.ok)throw new Error(j.error?t(j.error,j.params):t('Error {code}',{code:r.status}));
    Admin=null;Setup.clear();Wealth.forget();Own.forget();asked=false;view='today';year=mon=null;fcat=acat='';return t('Copy restored')},
    [{k:'newer',l:t('Accept also a copy made by a newer version'),t:'check',v:false}]);
}
function pickFull(){const i=document.createElement('input');i.type='file';i.accept='.db';i.onchange=()=>{if(i.files[0])fullRestore(i.files[0])};i.click()}
function pickApk(){const i=document.createElement('input');i.type='file';i.accept='.apk,application/vnd.android.package-archive';i.onchange=()=>{const f=i.files[0];if(!f)return;
  askPass(t('Load a new version'),t('{file} will be offered to all the phones that use the app.',{file:esc(f.name)}),t('Load'),async k=>{const r=await api('/api/admin/app?t='+k,'POST',f,true);Admin=null;return t('Version {v} is ready for the phones',{v:r.version})})};i.click()}
function noApk(){form({title:t('Stop handing out this version?'),intro:t('The phones that already have it keep it.'),fields:[],ok:t('Remove'),save:async()=>{await api('/api/admin/app','DELETE');Admin=null;return t('Removed')}})}
function driveForm(){const d=Admin.drive;
  form({title:t('Connect Google Drive'),fields:[{k:'client',l:t('Client ID'),t:'text',v:d.client,hint:t('It ends with .apps.googleusercontent.com')},{k:'secret',l:t('Client secret'),t:'password',hint:d.client?t('Leave empty to keep the current one.'):''}],ok:t('Next'),
   save:async o=>{const r=await api('/api/admin/drive/start','POST',o);setTimeout(()=>driveCode(r),50)}});
}
function driveCode(r){
  const D=$('dlg');let over=false;
  D.innerHTML=`<form method="dialog"><h2 id="dt">${t('Connect Google Drive')}</h2><p>${t('Open this page, sign in with the account where you want the copies and write the code:')}</p><div class="sheet pad" style="text-align:center"><div class="big" style="letter-spacing:.06em;user-select:all">${esc(r.code)}</div></div><a class="btn main" href="${esc(r.url)}" target="_blank" rel="noopener">${t('Open {site}',{site:esc(r.url.replace(/^https:\/\/(www\.)?/,''))})}</a><p class="mut" role="status">${t('Waiting for your confirmation…')}</p><div class="err" role="alert"></div><div class="foot"><button value="x">${t('Cancel')}</button></div></form>`;
  D.addEventListener('close',()=>{over=true},{once:true});D.showModal();
  const again=async()=>{if(over)return;
    try{const x=await api('/api/admin/drive/check','POST',{});if(x.done){over=true;D.close();toast(t('Connected: the first copy is on its way'));driveNow(true);return}}
    catch(e){if(over)return;if(e.offline){setTimeout(again,r.every*1000);return}D.querySelector('.err').textContent=e.message;D.querySelector('[role=status]').textContent='';return}
    setTimeout(again,r.every*1000)};
  setTimeout(again,r.every*1000);
}
async function driveNow(quiet){if(quiet!==true)toast(t('Copying…'));try{await api('/api/admin/drive/now','POST',{});toast(t('Copy saved on Google Drive'))}catch(e){alertBox(e.message)}await loadAdmin();await load()}
function driveTime(){form({title:t('Change the time'),fields:[{k:'time',l:t('Every evening at'),t:'time',v:Admin.drive.time}],save:async o=>{await api('/api/admin/drive','PUT',o);Admin=null;return t('Saved')}})}
function driveOff(){form({title:t('Disconnect Google Drive?'),intro:t('The copies already on the Drive stay there. No more will be made.'),fields:[],ok:t('Disconnect'),save:async()=>{await api('/api/admin/drive','DELETE');Admin=null;return t('Disconnected')}})}
async function setAdmin(el){try{await api('/api/admin/users/'+el.dataset.admin,'PUT',{admin:el.checked});await load();toast(t('Saved'))}catch(e){el.checked=!el.checked;alertBox(e.message)}}
function balanceForm(){form({title:t('Write off the difference'),intro:t('{a} will be added to or taken from the starting savings, so that the accounts reconcile again. Do it only after looking for a forgotten movement.',{a:eur(S.balance.check)}),fields:[],ok:t('Write off'),save:async()=>{await api('/api/settings','PUT',{balance_now:true});return t('The accounts reconcile')}})}
function resetForm(){form({title:t('Delete everything and start over?'),intro:t('Budgets, movements and accounts are deleted and the setup starts again. The items of Wealth stay. A safety copy is kept in the backup folder on the server.'),fields:[{k:'sure',l:t('I want to delete everything'),t:'check',v:false}],ok:t('Delete everything'),save:async o=>{if(!o.sure)throw new Error(t('Tick the box to confirm.'));await api('/api/reset','POST',{confirm:true});Setup.clear();view='today';year=mon=null;fcat=acat='';}})}
function restoreFile(){
  const i=document.createElement('input');i.type='file';i.accept='.db';
  i.onchange=()=>{const f=i.files[0];if(!f)return;
    const go=async rep=>{await api('/api/restore'+(rep?'?replace=1':''),'POST',f,true);Setup.clear();view='today';year=mon=null;fcat=acat='';return t('Copy restored')};
    if(!S.empty)form({title:t('Replace everything?'),intro:t('What is in the app now is replaced by {file}. A safety copy is kept in the backup folder on the server.',{file:esc(f.name)}),fields:[],ok:t('Replace'),save:()=>go(1)});
    else go(0).then(async m=>{await load();toast(m)}).catch(e=>alertBox(e.message))};
  i.click();
}
function setLang(l){storeLang(l);locale()}

/* The Android app calls this on the back button: true if there was something to close or go back from. */
function goBack(){
  if($('dlg').open){$('dlg').close();return true}
  if(!S)return false;
  if(S.empty){const b=document.querySelector('[data-nav="-1"]');b?.click();return !!b}
  if(view==='today')return false;
  if(view==='accounts'&&Wealth.on){if(!Wealth.back())Wealth.on=false;render();scrollTo(0,0);return true}
  view=view==='admin'?'budget':'today';render();scrollTo(0,0);return true;
}

/* ---------------------------------------------------------------- events */
const FORMS={tx:txForm,deposits:depForm,extras:extForm,transfers:moveForm,moves:moneyForm};
const ACTS={restore:restoreFile,newcat:()=>catForm(),newfix:()=>fixForm(),newper:()=>perForm(),move:()=>moveForm(),money:()=>moneyForm(),settings:setForm,me:meForm,logout,mail:mailForm,nomail:noMail,mailtest:mailTest,fullcopy:()=>fullCopy(),fullrestore:pickFull,driveon:driveForm,driveoff:driveOff,drivetime:driveTime,drivenow:driveNow,apk:pickApk,noapk:noApk,balance:balanceForm,reset:resetForm};
$('nav').onclick=e=>{const b=e.target.closest('[data-v]');if(b){view=b.dataset.v;render();scrollTo(0,0)}};
$('add').onclick=()=>Own.on&&(view==='movements'||view==='trends')?Own.add():view==='accounts'?Wealth.on?Wealth.add():accForm():view==='movements'?FORMS[seg]():txForm(null,view==='trends'&&acat?+acat:null);
$('view').onclick=e=>{const b=e.target.closest('button');if(!b)return;const d=b.dataset;
  if(!S)return;
  if(d.w)Wealth.click(d);
  else if(d.o)Own.click(d);
  else if(d.act)ACTS[d.act]();
  else if(d.approve)user(d.approve,'PUT');
  else if(d.refuse)user(d.refuse,'DELETE');
  else if(S.empty)Setup.click(b);
  else if(d.go){view=d.go;Admin=null;render();scrollTo(0,0)}
  else if(d.cat){acat=d.cat;Own.on=false;view='trends';render();scrollTo(0,0)}
  else if(d.seg){seg=d.seg;render()}
  else if(d.edit){const x=S[seg].find(x=>x.id===+d.edit);x.tied!==undefined?Own.edit(x.tied):FORMS[seg](x)}
  else if(d.copy)fullCopy(d.copy);
  else if(d.back)fullRestore(null,d.back);
  else if(d.rec)recForm(S.recurring.find(r=>r.id===+d.rec));
  else if(d.acc)accForm(S.accounts.find(a=>a.id===+d.acc));
  else if(d.bcat)catForm(cat(+d.bcat));
  else if(d.fix)fixForm(S.fixed.find(f=>f.id===+d.fix));
  else if(d.per)perForm(per(+d.per))};
$('view').oninput=e=>{if(S?.empty)Setup.input(e.target)};
$('view').onkeydown=e=>{if(S?.empty&&e.key==='Enter'&&e.target.tagName==='INPUT'){e.preventDefault();document.querySelector('[data-nav="1"]').click()}};
$('view').onchange=e=>{if(!S||S.empty)return;if(e.target.dataset.admin){setAdmin(e.target);return}if('online' in e.target.dataset){api('/api/admin/prices','PUT',{on:e.target.checked}).then(load).catch(x=>alertBox(x.message));return}if(Own.change(e.target)){render();return}const v=e.target.value;switch(e.target.id){
  case'fmon':mon=v;break;case'fcat':fcat=v;break;case'acat':acat=v;break;case'fyear':year=+v;mon=null;load();return;default:return}render()};
$('dlg').addEventListener('click',e=>{if(e.target===$('dlg'))$('dlg').close()});
let rw=innerWidth;addEventListener('resize',()=>{if(innerWidth!==rw){rw=innerWidth;if(S&&!S.empty){if(view==='trends')charts();if(view==='accounts')Wealth.chart()}}});
const refresh=()=>{if(!S||S.empty||document.hidden||$('dlg').open||['SELECT','INPUT'].includes(document.activeElement?.tagName)||document.querySelector('.tip'))return;load()};
setInterval(refresh,30000);document.addEventListener('visibilitychange',refresh);
locale();load();
$('demo').onclick=async e=>{if(!e.target.closest('[data-demo]'))return;try{await api('/api/demo','POST',{who:S.users.findIndex(u=>u.name===S.me),fresh:true});Wealth.forget();Own.forget();Setup.clear();view='today';year=mon=null;fcat=acat='';await load();toast(t('Back to the first data'))}catch(x){alertBox(x.message)}};

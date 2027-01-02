/* Wealth: what you own minus what you owe. Three views: shared, own (only its owner receives it) and both together. */
const Wealth=(()=>{
  let W=null,scope='shared',wait=false,folio=null,FC=null;      // FC: currency of the investment account on the screen, null when it is the one of the budget
  const M=c=>money(c,FC),M0=c=>money(c,FC,true),own=()=>FC||S.currency,ratef=n=>new Intl.NumberFormat(LOCALE(),{minimumFractionDigits:4,maximumFractionDigits:4}).format(n);
  const KIND=()=>({home:t('House or property'),mortgage:t('Mortgage'),account:t('Bank account'),deposit:t('Savings or time deposit'),investment:t('Investments'),pension:t('Pension fund or severance pay'),other:t('Something else you own'),debt:t('Loan or other debt')});
  const GROUP=()=>({available:t('Available at once'),invested:t('Invested'),locked:t('Locked'),home:t('House'),other:t('Other')});
  const SCOPE=()=>({shared:t('Shared'),mine:t('Personal'),both:t('Combined')});
  const day=d=>new Intl.DateTimeFormat(LOCALE(),{day:'numeric',month:'long',year:'numeric'}).format(new Date(d+'T12:00'));
  const mon_=m=>LANG==='it'?mname(m).toLowerCase():mname(m);      // months inside a sentence
  const debt=k=>k==='mortgage'||k==='debt',plus=v=>(v>0?'+':'')+eur0(v);
  const pct=()=>W.share+'%',rate=v=>new Intl.NumberFormat(LOCALE(),{maximumFractionDigits:3}).format(v);
  const me={on:false,tabs,view:page,shown,chart,click,form,forget(){W=null;me.on=false;scope='shared';folio=null},back(){if(!folio)return false;folio=null;return true},
    add(){folio?pick():form()},addLabel:()=>folio?t('Add security'):t('Add item')};
  /* from Movements: a first account of one's own */
  me.addOwn=async()=>{try{W??=await api('/api/wealth');edit(null,'account',false)}catch(e){if(!e.login)alertBox(e.message)}};
  const COLORS={available:'--g1',invested:'--g2',locked:'--g3',home:'--g4',other:'--g5'};

  function tabs(){return `<div class="tabs"><button data-w="off" aria-pressed="${!me.on}">${t('Shared cash')}</button><button data-w="on" aria-pressed="${me.on}">${t('Total wealth')}</button></div>`}
  /* asked again every time the page is refreshed; what is already there stays on screen meanwhile */
  async function shown(){
    if(!me.on||wait){chart();return}
    chart();wait=true;
    try{const n=await api('/api/wealth');if(JSON.stringify(n)!==JSON.stringify(W)){W=n;if(view==='accounts'&&me.on&&!$('dlg').open)render()}}catch(e){if(!e.login)alertBox(e.message)}finally{setTimeout(()=>{wait=false},300)}
  }

  function about(r){
    const bits=[];
    if(r.plan)bits.push(t('{a} a month until {month}',{a:eur(r.payment),month:mon_(r.plan.end.slice(0,7))}));
    if(r.until)bits.push(r.until>W.today?t('Until {date}',{date:day(r.until)}):t('Matured on {date}',{date:day(r.until)}));
    if(r.emergency)bits.push(t('Emergency fund'));
    if(r.portfolio?.currency)bits.push(money(r.portfolio.total,r.portfolio.currency,true));
    if(scope==='both'&&r.shared)bits.push(t('{p} of {a}',{p:pct(),a:eur0(r.whole)}));
    if(r.note)bits.push(esc(r.note));
    return bits.join(', ');
  }
  function row(r){
    const s=about(r),old=r.dated&&!r.payment&&r.amount&&!r.portfolio?.holdings.length?Math.floor((new Date(W.today)-new Date(r.dated))/864e5):0;
    return `<button class="row" ${r.account?`data-acc="${r.account}"`:`data-w="open" data-id="${r.id}"`}><b>${esc(r.name)}${scope==='both'&&r.shared?`<span class="tag">${t('shared')}</span>`:''}</b><span class="amt ${cls(r.amount)}">${eur0(r.amount)}</span>${s||old>60?`<span class="sub"><span>${s}</span><span>${old>60?t('Value of {n} days ago',{n:old}):''}</span></span>`:''}</button>`;
  }
  function page(){
    if(!W)return `<div class="sheet pad mut">${t('Loading…')}</div>`;
    if(folio){if(item(folio))return folioPage(item(folio));folio=null}
    const v=W[scope],G=GROUP(),c=v.change;
    let h=`<div class="seg">${Object.entries(SCOPE()).map(([k,n])=>`<button data-w="scope" data-k="${k}" aria-pressed="${scope===k}">${n}</button>`).join('')}</div>`;
    const what=scope==='shared'?t('House, accounts and investments you have together, counted in full.'):scope==='mine'?t('Only you see these items in the app. They are part of the full copies an administrator can download.'):W.share<100?t('What is yours, plus {p} of what is shared.',{p:pct()}):t('What is yours, plus what is shared.');
    h+=`<section class="sheet day"><div><div class="mut small">${t('Net wealth')}</div><div class="big ${cls(v.net)}">${eur0(v.net)}</div>${scope==='both'?`<div class="mut small">${t('Yours {a}, shared part {b}',{a:eur0(v.own),b:eur0(v.part)})}</div>`:''}</div>
      <div><div class="mut small">${t('Available at once')}</div><div class="mid ${cls(v.groups.available)}">${eur0(v.groups.available)}</div>${v.emergency?`<div class="mut small">${t('Emergency fund {a}',{a:eur0(v.emergency)})}</div>`:''}</div></section>
      <p class="small mut">${what}</p>`;
    if(!v.rows.some(r=>r.id))h+=`<div class="note"><b>${scope==='mine'?t('Nothing personal yet'):scope==='both'?t('So far there are only the accounts'):t('Add the house, the mortgage and the investments')}</b><p class="small" style="margin-bottom:0">${scope==='mine'?t('Here go your own accounts, deposits, investments, pension fund and severance pay.'):t('The accounts of the budget are already here. Use the button below for the rest.')}</p></div>`;
    const parts=Object.keys(G).map(g=>({n:g==='home'?t('House, minus debt'):G[g],v:v.groups[g],c:COLORS[g]}));
    if(parts.filter(x=>x.v>0).length>1)h+=`<h2>${t('What it is made of')}</h2><div class="sheet pad">${split(parts)}</div>`;
    h+=Object.keys(G).map(g=>{const rs=v.rows.filter(r=>r.group===g);return rs.length?`<h2>${G[g]}</h2><div class="sheet">${rs.map(row).join('')}${rs.length>1?`<div class="row sum"><span>${g==='home'?t('Value minus debt'):t('Total')}</span><span class="amt ${cls(v.groups[g])}">${eur0(v.groups[g])}</span></div>`:''}${g==='home'?owned(rs):''}</div>`:''}).join('');
    if(c)h+=`<h2>${t('Since the end of {month}',{month:mon_(c.since)})}</h2><div class="sheet">${c.why.map(w=>`<div class="row"><span>${w.what==='accounts'?t('Accounts of the budget'):w.what==='paid'?t('{name}: paid in',{name:esc(w.name)}):w.what==='market'?t('{name}: gain or loss',{name:esc(w.name)}):w.what==='new'?t('{name}, added this month',{name:esc(w.name)}):debt(w.kind)?t('{name}: debt paid back',{name:esc(w.name)}):esc(w.name)}</span><span class="amt ${cls(w.amount)}">${plus(w.amount)}</span></div>`).join('')}<div class="row sum"><span>${t('Change in wealth')}</span><span class="amt ${cls(c.amount)}">${plus(c.amount)}</span></div></div>`;
    if(v.history.length>1)h+=`<h2>${t('History')}</h2><figure class="sheet"><figcaption>${t('Net wealth')}</figcaption><div id="w1"></div></figure><figure class="sheet"><figcaption>${t('What it is made of')}</figcaption><div class="leg">${parts.filter((x,i)=>v.history.some(m=>m.groups[Object.keys(G)[i]])).map(x=>`<span><i class="q" style="background:var(${x.c})"></i>${x.n}</span>`).join('')}</div><div id="w2"></div></figure>
      <details class="sheet"><summary>${t('All the values')}</summary>${[...v.history].reverse().map(m=>`<div class="row"><span>${mname(m.month)}</span><span class="amt ${cls(m.amount)}">${eur0(m.amount)}</span></div>`).join('')}</details>`;
    else if(v.rows.length)h+=`<p class="small mut">${t('The history starts in {month}: from next month you see the trend and what made it change.',{month:mon_(W.month)})}</p>`;
    return h;
  }
  function chart(){
    if(!$('w1')||!W)return;
    const H=W[scope].history.slice(-12);
    plot('w1',{names:H.map(x=>[M3[+x.month.slice(5)-1],mname(x.month)]),lines:[{v:H.map(x=>x.amount),c:'var(--fill)'}],tip:i=>eur0(H[i].amount)});
    const G=GROUP();stacked('w2',{names:H.map(x=>[M3[+x.month.slice(5)-1],mname(x.month)]),series:Object.keys(G).map(g=>({c:COLORS[g],v:H.map(x=>x.groups[g])})),tip:i=>Object.keys(G).filter(g=>H[i].groups[g]).map(g=>G[g]+' '+eur0(H[i].groups[g])).join('<br>')});
  }
  const item=i=>W.shared.rows.concat(W.mine.rows).find(r=>r.id===+i);

  /* ------------------------------------------------ one item: its value, its plan and the values written so far */
  function open(r){
    const D=$('dlg'),p=r.plan,L=(a,b)=>`<div class="row"><span>${a}</span><span class="amt">${b}</span></div>`;
    D.innerHTML=`<form method="dialog"><h2 id="dt">${esc(r.name)}</h2><p class="mut" style="margin:-8px 0 0">${KIND()[r.kind]}, ${r.shared?t('shared'):t('personal')}</p>
      <div class="sheet">${L(debt(r.kind)?t('Left to pay today'):t('Value'),eur(debt(r.kind)?Math.abs(r.amount):r.amount))}${r.payment?L(t('Instalment'),eur(r.payment))+L(t('Interest rate'),rate(r.rate)+'%'):''}
      ${p?L(t('Next instalment'),day(p.next.date))+L(t('Of which capital'),eur(p.next.capital))+L(t('Of which interest'),eur(p.next.interest))+L(t('Last instalment'),mname(p.end.slice(0,7)))+L(t('Interest still to pay'),eur0(p.interest)):''}</div>
      ${p?`<figure class="sheet"><figcaption>${t('Left to pay at the end of each year')}</figcaption><div id="w3"></div></figure>`:''}
      <div><div class="l mut small" style="margin-bottom:4px">${t('Values written so far')}</div><div class="sheet vals">${[...r.values].reverse().map(v=>`<div class="row"><span>${day(v.date)}<br><b>${eur(v.amount)}</b></span>${r.values.length>1?`<button type="button" class="danger small" data-v="${v.date}">${t('Delete')}</button>`:''}</div>`).join('')}</div></div>
      <div class="err" role="alert"></div><div class="foot"><button value="x">${t('Close')}</button>${!r.shared&&['account','deposit'].includes(r.kind)?`<button type="button" data-moves>${t('Movements')}</button>`:''}<button type="button" class="main" data-change>${t('Update')}</button></div></form>`;
    D.querySelector('[data-moves]')?.addEventListener('click',()=>Own.open(r.id));
    D.querySelector('[data-change]').onclick=()=>form(r);
    D.querySelectorAll('[data-v]').forEach(b=>{let armed=0;b.onclick=async()=>{if(!armed){armed=1;b.textContent=t('Tap again to confirm');return}
      try{await api(`/api/wealth/${r.id}/${b.dataset.v}`,'DELETE');W=await api('/api/wealth');render();open(item(r.id));toast(t('Value deleted'))}catch(e){D.querySelector('.err').textContent=e.message}}});
    if(!D.open)D.showModal();
    if(p){const Y=p.years,n=Math.ceil(Y.length/6);plot('w3',{raw:true,names:Y.map(([y],i)=>[i%n?'':String(y),String(y)]),lines:[{v:Y.map(x=>x[1]),c:'var(--fill)'}],tip:i=>eur0(Y[i][1])})}
  }
  function form(r){if(r)edit(r,r.kind,r.shared);else choose()}
  function choose(){
    window.form({title:t('New item'),fields:[{k:'kind',l:t('What is it?'),t:'opts',o:Object.entries(KIND())},{k:'whose',l:t('Whose is it?'),t:'opts',o:[['shared',t('Shared')],['mine',t('Only mine')]],v:scope==='mine'?'mine':scope==='shared'?'shared':undefined,hint:t('The others do not see what is only yours. It cannot be changed later.')}],
      ok:t('Next'),save:async o=>{setTimeout(()=>edit(null,o.kind,o.whose==='shared'))}});
  }
  function edit(r,kind,shared){
    const d=debt(kind),hints={home:t('What it would sell for today. Once a year is enough.'),investment:t('Only the money not invested, as your broker shows it. The securities are added afterwards.'),pension:t('From the last statement.')};
    window.form({title:r?esc(r.name):KIND()[kind],intro:r?'':shared?t('Shared: everyone in the app sees it.'):t('Only mine: the others do not see it.'),fields:[
      ...(!r&&kind==='investment'?[{k:'currency',l:t('Currency of the account'),t:'select',o:[...new Set([S.currency,...CURRENCIES])].map(c=>[c,c]),v:S.currency,hint:t('Choose the one your broker keeps the cash in. In your wealth it is converted every day.')}]:[]),
      {k:'amount',cur:r?.portfolio?.currency,l:d?t('Left to pay'):kind==='investment'?t('Cash in the account'):t('Value'),t:'amount',opt:kind==='investment',v:r?r.portfolio?r.portfolio.cash:kind==='account'?r.whole:Math.abs(r.whole):null,hint:d?t('The capital left after the last instalment paid, as in the bank\'s plan.'):hints[kind]||''},
      ...(kind==='investment'&&(!r||r.portfolio.currency)?[{k:'fx',l:t('Exchange rate (optional)'),t:'text',mode:'decimal',hint:r?fxHint(r.portfolio.currency):t('Only if the account is in another currency. It is looked up by itself: write it only to correct it.')}]:[]),
      {k:'date',l:t('On the day'),t:'date',v:W.today,min:'1970-01-01',max:W.today,hint:r?t('The values of the earlier dates stay in the history.'):''},
      {k:'name',l:t('Name'),t:'text',v:r?.name??(kind==='home'?t('House'):kind==='mortgage'?t('Mortgage'):'')},
      ...(d?[{k:'payment',l:kind==='mortgage'?t('Monthly instalment'):t('Monthly instalment (optional)'),t:'amount',v:r?.payment||null,opt:kind==='debt'},{k:'rate',l:t('Yearly interest rate in %'),t:'text',v:r?rate(r.rate):'',hint:t('With instalment and rate the debt goes down by itself every month.')},{k:'day',l:t('Day it is charged'),t:'number',v:r?.day??1}]:[]),
      ...(kind==='deposit'?[{k:'until',l:t('Locked until (optional)'),t:'date',v:r?.until??'',min:'1970-01-01',max:'2199-12-31'}]:[]),
      ...(['account','deposit','investment'].includes(kind)?[{k:'emergency',l:t('It is part of the emergency fund'),t:'check',v:r?.emergency}]:[]),
      {k:'note',l:t('Note (optional)'),t:'text',v:r?.note}],ok:r?t('Save'):t('Add'),
      save:async o=>{
        if(d){const n=+String(o.rate).replace('%','').replace(',','.');if(!(n>=0))throw new Error(t('Check: {what}',{what:t('Yearly interest rate in %')}));o.rate=n;o.day=o.payment?o.day:null}
        if('fx' in o)o.fx=o.fx?num(o.fx,t('Exchange rate (optional)')):null;
        const done=await api('/api/wealth'+(r?'/'+r.id:''),r?'PUT':'POST',{...o,kind,shared});if(!r&&kind==='investment')folio=done.id;
        if(!r&&scope!=='both')scope=shared?'shared':'mine';
        W=await api('/api/wealth');return t('Saved')},
      del:r&&(async()=>{await api('/api/wealth/'+r.id,'DELETE');W=await api('/api/wealth');return t('Item deleted, with its history')})});
  }
  function click(d){
    if(d.w==='on'||d.w==='off'){me.on=d.w==='on';folio=null;render();scrollTo(0,0)}
    else if(d.w==='scope'){scope=d.k;render()}
    else if(d.w==='open'){const r=item(d.id);if(r.portfolio){folio=r.id;render();scrollTo(0,0)}else open(r)}
    else if(d.w==='back'){folio=null;render();scrollTo(0,0)}
    else folioClick(d,item(folio));
  }

  /* ------------------------------------------------ pictures */
  function split(parts,f=eur0){
    const P=parts.filter(x=>x.v>0),all=sum(P.map(x=>x.v));
    return `<div class="split" aria-hidden="true">${P.map(x=>`<i style="flex:${x.v/all} 1 0;background:var(${x.c})"></i>`).join('')}</div><div class="key">${P.map(x=>`<i style="background:var(${x.c})"></i><span>${x.n}</span><b>${f(x.v)}</b><span>${nf0.format(x.v/all*100)}%</span>`).join('')}</div>`;
  }
  function owned(rs){
    const v=sum(rs.filter(r=>r.kind==='home').map(r=>r.amount)),d=-sum(rs.filter(r=>r.kind==='mortgage').map(r=>r.amount));if(!v||!d)return'';
    const p=Math.max(0,(v-d)/v*100);
    return `<div class="row"><span class="small">${t('Already paid for: {p}% of the value',{p:nf0.format(p)})}</span><div class="bar" aria-hidden="true"><i style="width:${p}%"></i></div></div>`;
  }
  function stacked(id,{names,series,tip}){
    const el=$(id);if(!el)return;
    const W_=Math.max(300,el.clientWidth),H=W_<500?210:250,P=8,T=10,B=24,N=names.length,up=names.map((_,i)=>sum(series.map(s=>Math.max(s.v[i],0)))),dn=names.map((_,i)=>sum(series.map(s=>Math.min(s.v[i],0))));
    const tk=ticks(Math.min(0,...dn),Math.max(...up,100)),lo=tk[0],hi=tk.at(-1),L=Math.max(54,Math.max(...tk.map(v=>nf0.format(v/100).length))*7+10),bw=(W_-L-P)/N,x=i=>L+bw*(i+.5),y=v=>T+(H-T-B)*(1-(v-lo)/(hi-lo)),w=Math.min(30,bw-4);
    let g=tk.map(v=>`<line x1="${L}" x2="${W_-P}" y1="${y(v)}" y2="${y(v)}" stroke="var(--rule)" stroke-width="${v===0?1.6:.8}"/><text x="${L-7}" y="${y(v)+4}" text-anchor="end">${nf0.format(v/100)}</text>`).join('')+names.map(([m],i)=>`<text x="${x(i)}" y="${H-6}" text-anchor="middle">${bw<30?m.charAt(0).toUpperCase():cap(m)}</text>`).join('');
    names.forEach((_,i)=>{let a=0,b=0;for(const s of series){const v=s.v[i];if(!v)continue;const from=v>0?a:b,to=from+v;if(v>0)a=to;else b=to;const top=y(Math.max(from,to)),h=Math.max(y(Math.min(from,to))-top-1.5,1);g+=`<rect x="${x(i)-w/2}" y="${top}" width="${w}" height="${h}" rx="1.5" fill="var(${s.c})"/>`}});
    el.innerHTML=`<svg viewBox="0 0 ${W_} ${H}" role="img" aria-label="${esc(t('{title}: the values are in the table at the bottom',{title:el.parentElement.querySelector('figcaption').textContent}))}">${g}</svg>`;
    const svg=el.firstChild,fig=el.parentElement;let tp=null;
    svg.onpointermove=svg.onpointerdown=e=>{const b=svg.getBoundingClientRect(),i=Math.max(0,Math.min(N-1,Math.floor(((e.clientX-b.left)/b.width*W_-L)/bw)));if(!tp){tp=document.createElement('div');tp.className='tip';fig.append(tp)}
      tp.innerHTML=`<b>${names[i][1]}</b><br>${tip(i)}`;const px=x(i)/W_*b.width,f=fig.clientWidth;tp.style.top=el.offsetTop+'px';tp.style.left=Math.max(4,Math.min(f-tp.offsetWidth-4,px>f/2?px-tp.offsetWidth-24:px+34))+'px'};
    svg.onpointerleave=()=>{tp?.remove();tp=null};
  }

  /* ------------------------------------------------ inside an investment account */
  const CLASS=()=>({stocks:t('Shares'),bonds:t('Bonds'),commodities:t('Commodities'),money:t('Money market'),other:t('Other')});
  const CCOL={cash:'--g1',stocks:'--g2',bonds:'--g3',commodities:'--g4',money:'--g5',other:'--mut'};
  const OP=()=>({buy:t('Purchase'),sell:t('Sale'),opening:t('Already owned'),deposit:t('Paid in'),withdraw:t('Taken out'),income:t('Coupon or dividend'),cost:t('Cost or tax')});
  const units=n=>new Intl.NumberFormat(LOCALE(),{maximumFractionDigits:6}).format(n),price=p=>new Intl.NumberFormat(LOCALE(),{minimumFractionDigits:2,maximumFractionDigits:4}).format(p);
  const num=(s,what)=>{let v=String(s).trim();if(v.includes(',')&&v.includes('.'))v=v.lastIndexOf(',')>v.lastIndexOf('.')?v.replace(/\./g,'').replace(',','.'):v.replace(/,/g,'');else v=v.replace(',','.');if(!v||!(+v>0))throw new Error(t('Check: {what}',{what}));return +v};
  const fxHint=(from,to=S.currency)=>t('How many {b} for 1 {a}. Leave it empty to use the rate of the day.',{a:from,b:to});
  const raw=n=>n==null?'':String(n).replace('.',LANG==='it'?',':'.');
  const pr=p=>price(p)+(FC?' '+FC:'');
  const color=v=>v<0?'neg':v>0?'pos':'',gain=(g,c)=>`<span class="${color(g)}">${g>0?'+':''}${M(g)}${c?` (${g>0?'+':''}${nf.format(g/c*100)}%)`:''}</span>`;
  const plusE=v=>(v>0?'+':'')+eur(v);
  const quote=h=>h.per100?t('{u} nominal, average {a}',{u:units(h.units),a:pr(h.average)}):t('{u} units, average {a}',{u:units(h.units),a:pr(h.average)});
  const reload=async()=>{W=await api('/api/wealth')};

  function folioPage(r){
    FC=r.portfolio.currency;
    const abroad=r.portfolio.holdings.filter(h=>h.units&&h.home),change=sum(abroad.map(h=>h.home.exchange)),all=sum(abroad.map(h=>h.home.gain));
    const p=r.portfolio,C=CLASS(),own=p.holdings.filter(h=>h.units),gone=p.holdings.filter(h=>!h.units),bad=p.plans.filter(x=>x.problem),old=own.some(h=>!h.symbol&&h.priced&&(new Date(W.today)-new Date(h.priced))/864e5>30);
    const name=i=>esc(p.holdings.find(h=>h.id===i)?.name??'?'),parts=[{n:t('Cash'),v:p.cash,c:CCOL.cash},...Object.keys(C).map(k=>({n:C[k],v:p.split[k],c:CCOL[k]}))];
    const soon=own.filter(h=>h.maturity&&(new Date(h.maturity)-new Date(W.today))/864e5<60);
    return `<button class="link" data-w="back" style="margin:-4px 0 8px">${t('Back to everything')}</button>
    <h2 style="margin-top:0">${esc(r.name)}<span class="tag">${r.shared?t('shared'):t('personal')}</span></h2>
    <section class="sheet day"><div><div class="mut small">${t('Value')}</div><div class="big">${M0(p.total)}</div>${FC?`<div class="mut small">${t('{a} in your wealth',{a:eur0(r.amount)})}</div>`:''}</div><div><div class="mut small">${t('Gain on the securities')}</div><div class="mid ${color(p.gain)}">${p.gain>0?'+':''}${M0(p.gain)}</div>${p.cost?`<div class="mut small">${p.gain>0?'+':''}${nf.format(p.gain/p.cost*100)}%</div>`:''}</div></section>
    ${FC?`<p class="small mut">${p.rated?t('1 {a} = {r} {b}, rate of {date}.',{a:FC,b:S.currency,r:ratef(p.rate),date:day(p.rated)}):t('The exchange rate is missing: write it in Name and options.')}</p>`:''}
    ${abroad.length?`<div class="sheet" style="margin-top:12px"><div class="row"><span>${t('Gain from the securities')}</span><span class="amt ${color(all-change)}">${plusE(all-change)}</span></div><div class="row"><span>${t('Gain from the exchange rate')}</span><span class="amt ${color(change)}">${plusE(change)}</span></div><div class="row sum"><span>${t('In {c}, on the securities you have',{c:S.currency})}</span><span class="amt ${color(all)}">${plusE(all)}</span></div></div>`:''}
    ${bad.map(x=>`<div class="note bad" style="margin-top:12px"><b>${t('Purchase of {name} not done',{name:name(x.holding)})}</b><p class="small">${x.problem==='cash'?t('There was not enough cash in the account on {date}. It is tried again every hour.',{date:day(x.when.slice(0,10))}):t('The price of {date} is not available. Write the purchase by hand, as your broker shows it.',{date:day(x.when.slice(0,10))})}</p><div class="acts"><button data-w="byhand" data-id="${x.id}">${t('Write it by hand')}</button><button data-w="skip" data-id="${x.id}">${t('Skip this month')}</button></div></div>`).join('')}
    ${soon.map(h=>`<div class="note" style="margin-top:12px">${h.maturity<=W.today?t('{name} has matured: record the repayment as a sale.',{name:esc(h.name)}):t('{name} matures on {date}.',{name:esc(h.name),date:day(h.maturity)})}</div>`).join('')}
    ${parts.filter(x=>x.v>0).length>1?`<h2>${t('What it is made of')}</h2><div class="sheet pad">${split(parts,M0)}</div>`:''}
    <h2>${t('Cash')}</h2><div class="sheet"><button class="row" data-w="cash"><b>${t('Not invested')}</b><span class="amt ${cls(p.cash)}">${M(p.cash)}</span><span class="sub"><span>${p.sources.length?p.sources.map(s=>t('{name} arrives on day {d}',{name:esc(s.name),d:s.day})).join(', '):t('Tap to write the real amount')}</span></span></button></div>
    <div class="acts"><button data-w="op" data-k="deposit">${t('Pay in')}</button><button data-w="op" data-k="withdraw">${t('Take out')}</button><button data-w="op" data-k="income">${t('Coupon or dividend')}</button><button data-w="op" data-k="cost">${t('Cost or tax')}</button></div>
    ${r.shared&&!p.sources.length?`<p class="small mut">${t('To have the monthly investment arrive here by itself, open it among the fixed costs in Budget and choose this account.')}</p>`:''}
    <h2>${t('Securities')}</h2>${own.length?`<div class="sheet">${own.map(h=>`<button class="row" data-w="holding" data-id="${h.id}"><b>${esc(h.name)}</b><span class="amt">${M(h.value)}</span><span class="sub"><span>${quote(h)}</span>${gain(h.gain,h.cost)}</span><span class="sub"><span>${h.price?t('Price {a} of {date}',{a:pr(h.price),date:day(h.priced)})+(h.quoted&&h.priced_at?` (${price(h.priced_at)} ${h.quoted})`:''):t('No price yet: the cost is shown')}</span></span></button>`).join('')}</div>`:`<div class="sheet pad">${t('No securities yet. Use the button below: you can look them up by ISIN.')}</div>`}
    <div class="acts">${p.holdings.length?`<button data-w="op" data-k="buy">${t('Buy')}</button>`:''}${own.length?`<button data-w="op" data-k="sell">${t('Sell')}</button>`:''}${own.some(h=>h.symbol)&&S.online?`<button data-w="prices">${t('Update the prices')}</button>`:''}</div>
    ${old?`<p class="small mut">${t('Some prices written by hand are more than a month old: tap the security to update them.')}</p>`:''}
    ${p.earned||p.income?`<div class="sheet" style="margin-top:12px">${p.earned?`<div class="row"><span>${t('Earned by selling')}</span><span class="amt ${color(p.earned)}">${M(p.earned)}</span></div>`:''}${p.income?`<div class="row"><span>${t('Coupons and dividends')}</span><span class="amt">${M(p.income)}</span></div>`:''}</div>`:''}
    ${p.holdings.length?`<h2>${t('Automatic purchases')}</h2>${p.plans.length?`<div class="sheet">${p.plans.map(x=>`<button class="row" data-w="plan" data-id="${x.id}"><b>${name(x.holding)}</b><span class="amt">${M(x.amount)}</span><span class="sub"><span>${t('Day {d} at {h}',{d:x.day,h:x.time})}</span><span>${t('Next on {date}',{date:day(x.when.slice(0,10))})}</span></span></button>`).join('')}</div>`:`<p class="small mut">${t('Every month, on the day and at the time you choose, the purchase is recorded at the price of that moment.')}</p>`}<div class="acts"><button data-w="newplan">${t('Add automatic purchase')}</button></div>`:''}
    ${gone.length?`<details class="sheet" style="margin-top:14px"><summary>${t('Securities you do not have now')}</summary>${gone.map(h=>`<button class="row" data-w="holding" data-id="${h.id}"><b>${esc(h.name)}</b><span class="amt ${color(h.earned)}">${h.earned?M(h.earned):''}</span></button>`).join('')}</details>`:''}
    ${p.ops.length?`<h2>${t('Movements')}</h2><div class="sheet">${p.ops.slice(0,60).map(o=>`<button class="row" data-w="edit" data-id="${o.id}"><b>${OP()[o.kind]}${o.holding?' '+name(o.holding):''}</b><span class="amt">${M(o.amount)}</span><span class="sub"><span>${[day(o.date),o.units?`${units(o.units)} × ${price(o.fx?o.price/o.fx:o.price)}${o.fx?' '+p.holdings.find(h=>h.id===o.holding)?.quoted:FC?' '+FC:''}`:'',o.home?eur(o.home):'',esc(o.note)].filter(Boolean).join(', ')}</span><span>${o.auto?t('automatic'):''}</span></span></button>`).join('')}</div>`:''}
    <div class="acts"><button data-w="settings">${t('Name and options')}</button></div>`;
  }
  const at=(r,i)=>r.portfolio.holdings.find(h=>h.id===+i);
  async function folioClick(d,r){
    const p=r.portfolio,plan=()=>p.plans.find(x=>x.id===+d.id);
    if(d.w==='cash'||d.w==='settings')edit(r,r.kind,r.shared);
    else if(d.w==='op')opForm(r,d.k);
    else if(d.w==='edit'){const o=p.ops.find(x=>x.id===+d.id);if(o.tied){Own.edit(o.tied);return}opForm(r,o.kind,o)}
    else if(d.w==='holding')holdingView(r,at(r,d.id));
    else if(d.w==='newplan')planForm(r);
    else if(d.w==='plan')planForm(r,plan());
    else if(d.w==='byhand')opForm(r,'buy',null,{holding:plan().holding,date:plan().when.slice(0,10),fee:plan().fee,plan:plan().id});
    else if(d.w==='skip'){try{await api(`/api/wealth/${r.id}/plans/${d.id}`,'PUT',{skip:true});await reload();render()}catch(e){alertBox(e.message)}}
    else if(d.w==='prices'){toast(t('Asking for the prices…'));try{const x=await api('/api/prices','POST',{});await reload();render();toast(x.missing?t('{n} prices not found: write them by hand',{n:x.missing}):t('Prices updated'))}catch(e){alertBox(e.message)}}
  }
  function opForm(r,kind,o,pre={}){
    FC=r.portfolio.currency;
    const p=r.portfolio,x=o??pre,trade=['buy','sell','opening'].includes(kind),hs=p.holdings.filter(h=>kind!=='sell'||h.units||h.id===x.holding),one=hs.length===1?hs[0].id:'';
    const fx=(h,f)=>{if(!h?.quoted)return 1;try{return f.fx?num(f.fx,''):h.rate}catch{return h.rate}},Q=f=>sel(f)?.quoted||own();
    const sel=f=>p.holdings.find(h=>String(h.id)===f.holding),calc=f=>{try{const h=sel(f);return Math.round(num(f.units,'')*num(f.price,'')*(h?.per100?1:100)*fx(h,f))}catch{return null}};
    const F=[];
    if(trade||kind==='income')F.push({k:'holding',l:t('Security'),t:'select',o:hs.map(h=>[String(h.id),h.name]),v:String(x.holding??one)});
    if(trade)F.push({k:'units',l:t('Units, or nominal value for bonds quoted on 100'),t:'text',mode:'decimal',v:raw(x.units),live:f=>{const h=sel(f);return h&&kind==='sell'?t('You have {u}',{u:units(h.units)}):''}},
      {k:'price',l:kind==='opening'?t('Average purchase price'):t('Price'),t:'text',mode:'decimal',v:raw(x.price&&x.fx?+(x.price/x.fx).toFixed(4):x.price),live:f=>{const c=calc(f);return [hs.some(h=>h.quoted)||FC?t('In {c}.',{c:Q(f)}):'',c==null?'':t('Total {a}',{a:M(c)})].filter(Boolean).join(' ')}});
    else F.unshift({k:'amount',cur:FC,l:FC?t('Amount in {c}',{c:FC}):t('Amount'),t:'amount',v:x.amount});
    if(trade&&hs.some(h=>h.quoted))F.push({k:'fx',l:t('Exchange rate (optional)'),t:'text',mode:'decimal',v:raw(x.fx),live:f=>{const h=sel(f);return h?.quoted?fxHint(h.quoted,own())+' '+t('Today {r}.',{r:ratef(h.rate)}):t('Not needed for this security.')}});
    if(FC&&(kind==='deposit'||kind==='withdraw'))F.push({k:'home',l:t('Amount in {c} (optional)',{c:S.currency}),t:'amount',v:x.home||null,opt:1,hint:kind==='deposit'?t('What really left your bank. Leave it empty to use the rate of the day.'):t('What really reached your bank. Leave it empty to use the rate of the day.')});
    if(trade||kind==='income')F.push({k:'fee',l:kind==='buy'||kind==='opening'?t('Fees and accrued interest (optional)'):t('Fees (optional)'),cur:FC,t:'amount',v:x.fee||null,opt:1});
    if(kind==='sell'||kind==='income')F.push({k:'tax',l:t('Taxes withheld (optional)'),cur:FC,t:'amount',v:x.tax||null,opt:1});
    if(!o&&r.shared&&(kind==='deposit'||kind==='withdraw'))F.push({k:'account',l:kind==='deposit'?t('From the account'):t('To the account'),t:'opts',o:[...S.accounts.map(a=>[String(a.id),a.name]),['',t('None of these')]],v:'',hint:t('If you choose one, its balance changes too and the movement appears among the one-offs of the budget.')});
    F.push({k:'date',l:t('Date'),t:'date',v:x.date??W.today,min:'1970-01-01',max:W.today},{k:'note',l:t('Note (optional)'),t:'text',v:x.note});
    const last=r.values.at(-1);
    window.form({title:OP()[kind],intro:kind==='opening'?t('Securities you had before using the app: the cash does not change.'):o?.auto&&kind==='buy'?t('Recorded by itself at the market price: correct it if your broker shows a different one.'):x.date&&x.date<last.date&&!o?t('The cash does not change: you wrote it on {date}, after this movement.',{date:day(last.date)}):'',fields:F,ok:o?t('Save'):t('Add'),
      save:async f=>{if('holding' in f)f.holding=+f.holding;if(trade){f.units=num(f.units,t('Units'));f.price=num(f.price,t('Price'));f.fx=sel({holding:String(f.holding)})?.quoted&&f.fx?num(f.fx,t('Exchange rate (optional)')):null}f.account=f.account?+f.account:undefined;if(pre.plan)f.plan=pre.plan;
        await api(`/api/wealth/${r.id}/ops${o?'/'+o.id:''}`,o?'PUT':'POST',{...f,kind});await reload();return t('Saved')},
      del:o&&(async()=>{await api(`/api/wealth/${r.id}/ops/${o.id}`,'DELETE');await reload();return t('Movement deleted')})});
  }
  function planForm(r,x){
    FC=r.portfolio.currency;
    const p=r.portfolio,src=p.sources[0];
    window.form({title:x?t('Automatic purchase'):t('New automatic purchase'),intro:t('It uses the cash of this account. If the exchange is closed it takes the first price after that.'),fields:[
      {k:'holding',l:t('Security'),t:'select',o:p.holdings.map(h=>[String(h.id),h.name+(h.symbol?'':' ('+t('price by hand')+')')]),v:String(x?.holding??p.holdings[0].id)},
      {k:'amount',l:t('Amount per month'),cur:FC,t:'amount',v:x?.amount,hint:t('Fees included.')},{k:'day',l:t('Day of the purchase'),t:'number',v:x?.day??src?.day??1,hint:src?t('{name} arrives on day {d}',{name:esc(src.name),d:src.day}):''},
      {k:'time',l:t('Time'),t:'time',v:x?.time??'15:00'},{k:'whole',l:t('Only whole units: the rest stays in the cash'),t:'check',v:x?!!x.whole:true},{k:'fee',l:t('Fees per purchase (optional)'),cur:FC,t:'amount',v:x?.fee||null,opt:1}],
      save:async f=>{f.holding=+f.holding;await api(`/api/wealth/${r.id}/plans${x?'/'+x.id:''}`,x?'PUT':'POST',f);await reload();return t('Saved')},
      del:x&&(async()=>{await api(`/api/wealth/${r.id}/plans/${x.id}`,'DELETE');await reload();return t('It will not repeat any more')}),delText:t('Stop')});
  }
  function holdingView(r,h){
    FC=r.portfolio.currency;
    const D=$('dlg'),L=(a,b)=>`<div class="row"><span>${a}</span><span class="amt">${b}</span></div>`;
    D.innerHTML=`<form method="dialog"><h2 id="dt">${esc(h.name)}</h2><p class="mut" style="margin:-8px 0 0">${[CLASS()[h.class],h.isin,h.symbol,h.quoted&&t('quoted in {c}',{c:h.quoted})].filter(Boolean).map(esc).join(', ')}</p>
      <div class="sheet">${h.units?L(h.per100?t('Nominal value'):t('Units'),units(h.units))+L(t('Average price'),pr(h.average))+L(t('Paid, fees included'),M(h.cost))+(h.price?L(t('Price of {date}',{date:day(h.priced)}),pr(h.price)):'')+L(t('Value'),M(h.value))+L(t('Gain'),gain(h.gain,h.cost))+(h.home?L(t('Value in {c}',{c:S.currency}),eur(h.home.value))+L(t('Gain in {c}',{c:S.currency}),`<span class="${color(h.home.gain)}">${plusE(h.home.gain)}</span>`)+(h.home.exchange?L(t('Of which from the exchange rate'),`<span class="${color(h.home.exchange)}">${plusE(h.home.exchange)}</span>`):''):''):''}${h.earned?L(t('Earned by selling'),M(h.earned)):''}${h.income?L(t('Coupons and dividends'),M(h.income)):''}${h.coupon?L(t('Coupon'),rate(h.coupon)+'%'):''}${h.maturity?L(t('Maturity'),day(h.maturity)):''}</div>
      <div class="acts"><button type="button" data-o="buy">${t('Buy')}</button>${h.units?`<button type="button" data-o="sell">${t('Sell')}</button><button type="button" data-o="income">${t('Coupon or dividend')}</button>`:`<button type="button" data-o="opening">${t('Already owned')}</button>`}</div>
      <div class="foot"><button value="x">${t('Close')}</button><button type="button" class="main" data-change>${t('Price and details')}</button></div></form>`;
    D.querySelectorAll('[data-o]').forEach(b=>b.onclick=()=>opForm(r,b.dataset.o,null,{holding:h.id}));
    D.querySelector('[data-change]').onclick=()=>holdingForm(r,h,h);
    if(!D.open)D.showModal();
  }
  /* looking a security up, then what it is, then how much of it there is */
  function pick(){
    const r=item(folio),D=$('dlg');FC=r.portfolio.currency;
    D.innerHTML=`<form method="dialog"><h2 id="dt">${t('Add security')}</h2>${S.online?`<div class="f"><label for="q">${t('ISIN, name or symbol')}</label><div class="find"><input id="q" maxlength="60" autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="IE00B4L5Y983"><button type="button" class="main" data-find>${t('Search')}</button></div><div class="hint">${t('If a bond is not found, write it by hand.')}</div></div>`:''}<div id="hits" role="status"></div><div class="foot"><button value="x">${t('Cancel')}</button><button type="button" data-hand>${t('Write it by hand')}</button></div></form>`;
    D.querySelector('[data-hand]').onclick=()=>{const q=D.querySelector('#q')?.value.trim().toUpperCase()??'';holdingForm(r,null,/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(q)?{isin:q,class:/^IT000/.test(q)?'bonds':'stocks',per100:/^IT000/.test(q)}:{class:'stocks'})};
    const q=D.querySelector('#q'),hits=D.querySelector('#hits');
    const go=async()=>{if(q.value.trim().length<2)return;hits.innerHTML=`<p class="mut">${t('Searching…')}</p>`;
      try{const {found}=await api('/api/securities?q='+encodeURIComponent(q.value.trim())+'&item='+r.id);
        hits.innerHTML=found.length?`<div class="sheet vals">${found.map((x,i)=>`<button type="button" class="row" data-i="${i}" ${x.usable?'':'disabled style="opacity:.55"'}><b>${esc(x.name)}</b><span class="amt">${price(x.price)} ${esc(x.currency)}</span><span class="sub"><span>${esc([x.symbol,x.market].filter(Boolean).join(', '))}</span><span>${!x.usable?t('other currency'):x.currency!==own()?t('converted into {c}',{c:own()}):''}</span></span></button>`).join('')}</div>`:`<p>${t('Nothing found. Try the name or the symbol, or write it by hand.')}</p>`;
        hits.querySelectorAll('[data-i]').forEach(b=>b.onclick=()=>{const x=found[+b.dataset.i];holdingForm(r,null,{...x,quoted:x.currency===own()?null:x.currency})})}
      catch(e){hits.innerHTML=`<p class="neg">${esc(e.message)}</p>`}};
    if(q){D.querySelector('[data-find]').onclick=go;q.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();go()}}}
    D.showModal();q?.focus();
  }
  function holdingForm(r,h,x){
    FC=r.portfolio.currency;const Q=x.quoted||own();
    window.form({title:h?esc(h.name):t('New security'),fields:[{k:'name',l:t('Name'),t:'text',v:x.name},{k:'class',l:t('What is in it?'),t:'opts',o:Object.entries(CLASS()),v:x.class,hint:t('For a fund or ETF choose what it mostly invests in.')},
      ...(h?.used?[]:[{k:'quoted',l:t('Currency it is quoted in'),t:'select',o:[...new Set([Q,own(),S.currency,...CURRENCIES])].map(c=>[c,c]),v:Q,hint:t('If it is not {c}, prices are converted.',{c:own()})}]),
      {k:'price',l:h?.used&&x.quoted?t('Price today in {c} (optional)',{c:Q}):t('Price today (optional)'),t:'text',mode:'decimal',v:h?'':raw(x.price),hint:x.symbol?t('It is updated by itself: write it only to correct it.'):t('Without an exchange symbol you update it by hand.')},
      {k:'per100',l:t('It is quoted on 100, like bonds'),t:'check',v:!!x.per100},{k:'isin',l:t('ISIN (optional)'),t:'text',v:x.isin},{k:'symbol',l:t('Yahoo Finance symbol (optional)'),t:'text',v:x.symbol,hint:t('For example SWDA.MI: it is used to get the prices.')},
      {k:'maturity',l:t('Maturity, for bonds (optional)'),t:'date',v:x.maturity??'',min:'1970-01-01',max:'2199-12-31'},{k:'coupon',l:t('Yearly coupon in %, for bonds (optional)'),t:'text',mode:'decimal',v:raw(x.coupon)}],ok:h?t('Save'):t('Next'),
      save:async f=>{f.price=f.price?num(f.price,t('Price')):null;f.coupon=f.coupon?num(f.coupon,t('Coupon')):null;
        const d=await api(`/api/wealth/${r.id}/holdings${h?'/'+h.id:''}`,h?'PUT':'POST',f);await reload();if(!h)setTimeout(()=>holdingView(item(r.id),at(item(r.id),d.id)),50);return h?t('Saved'):t('Now tell how much of it you have, or buy it')},
      del:h&&(async()=>{await api(`/api/wealth/${r.id}/holdings/${h.id}`,'DELETE');await reload();return t('Security deleted, with its movements')})});
  }
  return me;
})();

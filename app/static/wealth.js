/* Wealth: what you own minus what you owe. Three views: shared, own (only its owner receives it) and both together. */
const Wealth=(()=>{
  let W=null,scope='shared',wait=false;
  const KIND=()=>({home:t('House or property'),mortgage:t('Mortgage'),account:t('Bank account'),deposit:t('Savings or time deposit'),investment:t('Investments'),pension:t('Pension fund or severance pay'),other:t('Something else you own'),debt:t('Loan or other debt')});
  const GROUP=()=>({available:t('Available at once'),invested:t('Invested'),locked:t('Locked'),home:t('House'),other:t('Other')});
  const SCOPE=()=>({shared:t('Shared'),mine:t('Personal'),both:t('Combined')});
  const day=d=>new Intl.DateTimeFormat(LOCALE(),{day:'numeric',month:'long',year:'numeric'}).format(new Date(d+'T12:00'));
  const mon_=m=>LANG==='it'?mname(m).toLowerCase():mname(m);      // months inside a sentence
  const debt=k=>k==='mortgage'||k==='debt',plus=v=>(v>0?'+':'')+eur0(v);
  const pct=()=>W.share+'%',rate=v=>new Intl.NumberFormat(LOCALE(),{maximumFractionDigits:3}).format(v);
  const me={on:false,tabs,view:page,shown,chart,click,form,forget(){W=null;me.on=false;scope='shared'}};

  function tabs(){return `<div class="tabs"><button data-w="off" aria-pressed="${!me.on}">${t('Accounts')}</button><button data-w="on" aria-pressed="${me.on}">${t('Everything')}</button></div>`}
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
    if(scope==='both'&&r.shared)bits.push(t('{p} of {a}',{p:pct(),a:eur0(r.whole)}));
    if(r.note)bits.push(esc(r.note));
    return bits.join(', ');
  }
  function row(r){
    const s=about(r),old=r.dated&&!r.payment&&r.amount?Math.floor((new Date(W.today)-new Date(r.dated))/864e5):0;
    return `<button class="row" ${r.account?`data-acc="${r.account}"`:`data-w="open" data-id="${r.id}"`}><b>${esc(r.name)}${scope==='both'&&r.shared?`<span class="tag">${t('shared')}</span>`:''}</b><span class="amt ${cls(r.amount)}">${eur0(r.amount)}</span>${s||old>60?`<span class="sub"><span>${s}</span><span>${old>60?t('Value of {n} days ago',{n:old}):''}</span></span>`:''}</button>`;
  }
  function page(){
    if(!W)return `<div class="sheet pad mut">${t('Loading…')}</div>`;
    const v=W[scope],G=GROUP(),c=v.change;
    let h=`<div class="seg">${Object.entries(SCOPE()).map(([k,n])=>`<button data-w="scope" data-k="${k}" aria-pressed="${scope===k}">${n}</button>`).join('')}</div>`;
    const what=scope==='shared'?t('House, accounts and investments you have together, counted in full.'):scope==='mine'?t('Only you see these items in the app. They are part of the full copies an administrator can download.'):W.share<100?t('What is yours, plus {p} of what is shared.',{p:pct()}):t('What is yours, plus what is shared.');
    h+=`<section class="sheet day"><div><div class="mut small">${t('Net wealth')}</div><div class="big ${cls(v.net)}">${eur0(v.net)}</div>${scope==='both'?`<div class="mut small">${t('Yours {a}, shared part {b}',{a:eur0(v.own),b:eur0(v.part)})}</div>`:''}</div>
      <div><div class="mut small">${t('Available at once')}</div><div class="mid ${cls(v.groups.available)}">${eur0(v.groups.available)}</div>${v.emergency?`<div class="mut small">${t('Emergency fund {a}',{a:eur0(v.emergency)})}</div>`:''}</div></section>
      <p class="small mut">${what}</p>`;
    if(!v.rows.some(r=>r.id))h+=`<div class="note"><b>${scope==='mine'?t('Nothing personal yet'):scope==='both'?t('So far there are only the accounts'):t('Add the house, the mortgage and the investments')}</b><p class="small" style="margin-bottom:0">${scope==='mine'?t('Here go your own accounts, deposits, investments, pension fund and severance pay.'):t('The accounts of the budget are already here. Use the button below for the rest.')}</p></div>`;
    h+=Object.keys(G).map(g=>{const rs=v.rows.filter(r=>r.group===g);return rs.length?`<h2>${G[g]}</h2><div class="sheet">${rs.map(row).join('')}${rs.length>1?`<div class="row sum"><span>${g==='home'?t('Value minus debt'):t('Total')}</span><span class="amt ${cls(v.groups[g])}">${eur0(v.groups[g])}</span></div>`:''}</div>`:''}).join('');
    if(c)h+=`<h2>${t('Since the end of {month}',{month:mon_(c.since)})}</h2><div class="sheet">${c.why.map(w=>`<div class="row"><span>${w.what==='accounts'?t('Accounts of the budget'):w.what==='new'?t('{name}, added this month',{name:esc(w.name)}):debt(w.kind)?t('{name}: debt paid back',{name:esc(w.name)}):esc(w.name)}</span><span class="amt ${cls(w.amount)}">${plus(w.amount)}</span></div>`).join('')}<div class="row sum"><span>${t('Change in wealth')}</span><span class="amt ${cls(c.amount)}">${plus(c.amount)}</span></div></div>`;
    if(v.history.length>1)h+=`<h2>${t('History')}</h2><figure class="sheet"><figcaption>${t('Net wealth')}</figcaption><div id="w1"></div></figure>
      <details class="sheet"><summary>${t('All the values')}</summary>${[...v.history].reverse().map(m=>`<div class="row"><span>${mname(m.month)}</span><span class="amt ${cls(m.amount)}">${eur0(m.amount)}</span></div>`).join('')}</details>`;
    else if(v.rows.length)h+=`<p class="small mut">${t('The history starts in {month}: from next month you see the trend and what made it change.',{month:mon_(W.month)})}</p>`;
    return h;
  }
  function chart(){
    if(!$('w1')||!W)return;
    const H=W[scope].history.slice(-12);
    plot('w1',{names:H.map(x=>[M3[+x.month.slice(5)-1],mname(x.month)]),lines:[{v:H.map(x=>x.amount),c:'var(--fill)'}],tip:i=>eur0(H[i].amount)});
  }
  const item=i=>W.shared.rows.concat(W.mine.rows).find(r=>r.id===+i);

  /* ------------------------------------------------ one item: its value, its plan and the values written so far */
  function open(r){
    const D=$('dlg'),p=r.plan,L=(a,b)=>`<div class="row"><span>${a}</span><span class="amt">${b}</span></div>`;
    D.innerHTML=`<form method="dialog"><h2 id="dt">${esc(r.name)}</h2><p class="mut" style="margin:-8px 0 0">${KIND()[r.kind]}, ${r.shared?t('shared'):t('personal')}</p>
      <div class="sheet">${L(debt(r.kind)?t('Left to pay today'):t('Value'),eur(Math.abs(r.amount)))}${r.payment?L(t('Instalment'),eur(r.payment))+L(t('Interest rate'),rate(r.rate)+'%'):''}
      ${p?L(t('Next instalment'),day(p.next.date))+L(t('Of which capital'),eur(p.next.capital))+L(t('Of which interest'),eur(p.next.interest))+L(t('Last instalment'),mname(p.end.slice(0,7)))+L(t('Interest still to pay'),eur0(p.interest)):''}</div>
      <div><div class="l mut small" style="margin-bottom:4px">${t('Values written so far')}</div><div class="sheet vals">${[...r.values].reverse().map(v=>`<div class="row"><span>${day(v.date)}<br><b>${eur(v.amount)}</b></span>${r.values.length>1?`<button type="button" class="danger small" data-v="${v.date}">${t('Delete')}</button>`:''}</div>`).join('')}</div></div>
      <div class="err" role="alert"></div><div class="foot"><button value="x">${t('Close')}</button><button type="button" class="main" data-change>${t('Update')}</button></div></form>`;
    D.querySelector('[data-change]').onclick=()=>form(r);
    D.querySelectorAll('[data-v]').forEach(b=>{let armed=0;b.onclick=async()=>{if(!armed){armed=1;b.textContent=t('Tap again to confirm');return}
      try{await api(`/api/wealth/${r.id}/${b.dataset.v}`,'DELETE');W=await api('/api/wealth');render();open(item(r.id));toast(t('Value deleted'))}catch(e){D.querySelector('.err').textContent=e.message}}});
    if(!D.open)D.showModal();
  }
  function form(r){if(r)edit(r,r.kind,r.shared);else choose()}
  function choose(){
    window.form({title:t('New item'),fields:[{k:'kind',l:t('What is it?'),t:'opts',o:Object.entries(KIND())},{k:'whose',l:t('Whose is it?'),t:'opts',o:[['shared',t('Shared')],['mine',t('Only mine')]],v:scope==='mine'?'mine':scope==='shared'?'shared':undefined,hint:t('The others do not see what is only yours. It cannot be changed later.')}],
      ok:t('Next'),save:async o=>{setTimeout(()=>edit(null,o.kind,o.whose==='shared'))}});
  }
  function edit(r,kind,shared){
    const d=debt(kind),hints={home:t('What it would sell for today. Once a year is enough.'),investment:t('The value today, cash included, as your bank or broker shows it.'),pension:t('From the last statement.')};
    window.form({title:r?esc(r.name):KIND()[kind],intro:r?'':shared?t('Shared: everyone in the app sees it.'):t('Only mine: the others do not see it.'),fields:[
      {k:'amount',l:d?t('Left to pay'):t('Value'),t:'amount',v:r?Math.abs(r.whole):null,hint:d?t('The capital left after the last instalment paid, as in the bank\'s plan.'):hints[kind]||''},
      {k:'date',l:t('On the day'),t:'date',v:W.today,min:'1970-01-01',max:W.today,hint:r?t('The values of the earlier dates stay in the history.'):''},
      {k:'name',l:t('Name'),t:'text',v:r?.name??(kind==='home'?t('House'):kind==='mortgage'?t('Mortgage'):'')},
      ...(d?[{k:'payment',l:kind==='mortgage'?t('Monthly instalment'):t('Monthly instalment (optional)'),t:'amount',v:r?.payment||null,opt:kind==='debt'},{k:'rate',l:t('Yearly interest rate in %'),t:'text',v:r?rate(r.rate):'',hint:t('With instalment and rate the debt goes down by itself every month.')},{k:'day',l:t('Day it is charged'),t:'number',v:r?.day??1}]:[]),
      ...(kind==='deposit'?[{k:'until',l:t('Locked until (optional)'),t:'date',v:r?.until??'',min:'1970-01-01',max:'2199-12-31'}]:[]),
      ...(['account','deposit','investment'].includes(kind)?[{k:'emergency',l:t('It is part of the emergency fund'),t:'check',v:r?.emergency}]:[]),
      {k:'note',l:t('Note (optional)'),t:'text',v:r?.note}],ok:r?t('Save'):t('Add'),
      save:async o=>{
        if(d){const n=+String(o.rate).replace('%','').replace(',','.');if(!(n>=0))throw new Error(t('Check: {what}',{what:t('Yearly interest rate in %')}));o.rate=n;o.day=o.payment?o.day:null}
        await api('/api/wealth'+(r?'/'+r.id:''),r?'PUT':'POST',{...o,kind,shared});
        if(!r&&scope!=='both')scope=shared?'shared':'mine';
        W=await api('/api/wealth');return t('Saved')},
      del:r&&(async()=>{await api('/api/wealth/'+r.id,'DELETE');W=await api('/api/wealth');return t('Item deleted, with its history')})});
  }
  function click(d){
    if(d.w==='on'||d.w==='off'){me.on=d.w==='on';render();scrollTo(0,0)}
    else if(d.w==='scope'){scope=d.k;render()}
    else if(d.w==='open')open(item(d.id));
  }
  return me;
})();

/* One's own accounts: income, expenses, transfers (also to and from the shared accounts) and what they add up to. Nobody else receives any of this. */
const Own=(()=>{
  let seg='out',acc='',label='';
  const me={on:false,tabs,view:page,stats,charts:draw,add,addLabel,click,change,edit,open,transfer,common,forget(){me.on=false;acc=label=''}};
  const O=()=>S.own||{accounts:[],moves:[],rules:[],labels:[],notes:[],person:null};
  const mine=i=>O().accounts.find(a=>a.id===i),lab=i=>O().labels.find(l=>l.id===i),cash=()=>O().accounts.filter(a=>a.kind!=='investment');
  const name=x=>mine(x)?.name??'?',side=(p,b)=>p?name(p):b?box(b)?.name??'?':'?';
  const from=x=>side(x.src,x.box_src),to=x=>x.kind==='common'?t('Shared'):side(x.dst,x.box_dst);
  const group=x=>x.kind==='common'?'transfer':x.kind;

  function tabs(){return `<div class="tabs"><button data-o="off" aria-pressed="${!me.on}">${t('Shared ones')}</button><button data-o="on" aria-pressed="${me.on}">${t('Personal ones')}</button></div>`}
  const what=x=>x.kind==='out'?lab(x.label)?.name??t('No label'):x.kind==='in'?t('Income'):x.kind==='common'?t('Shared expense: {name}',{name:x.common?cat(x.common).name:'?'}):t('{a} to {b}',{a:from(x),b:to(x)});
  const where=x=>x.kind==='out'?from(x)+(x.box_src?' ('+t('shared')+')':''):x.kind==='in'?to(x):x.kind==='common'?from(x):'';
  const touches=x=>!acc||x.src===+acc||x.dst===+acc;

  function page(){
    const A=O().accounts;
    if(!A.length)return `<div class="note"><b>${t('Start from your own accounts')}</b><p class="small">${t('Add the accounts you keep for yourself, with the balance of today. The others do not see them.')}</p><button class="main" data-o="account">${t('Add account')}</button></div>`;
    const ms=[...Array(12)].map((_,i)=>S.year+'-'+String(i+1).padStart(2,'0')).filter(m=>m>=S.start&&m<=S.month).reverse();
    if(mon===null||mon!==''&&!ms.includes(mon))mon=ms[0]??'';
    if(acc&&!mine(+acc))acc='';
    if(label&&!lab(+label))label='';
    const L=O().moves.filter(x=>group(x)===seg&&(!mon||x.date.startsWith(mon))&&touches(x)&&(seg!=='out'||!label||x.label===+label)),R=O().rules.filter(r=>r.kind===seg&&touches(r));
    let h=`<div class="sheet">${A.map(a=>`<button class="row" data-o="acc" data-id="${a.id}" aria-pressed="${+acc===a.id}"><b>${esc(a.name)}${a.kind==='investment'?`<span class="tag">${t('cash to invest')}</span>`:''}${+acc===a.id?`<span class="tag">${t('shown below')}</span>`:''}</b><span class="amt ${cls(a.balance)}">${money(a.balance,a.currency)}</span></button>`).join('')}</div>
    <div class="seg" style="margin-top:12px">${[['out',t('Expenses')],['in',t('Income')],['transfer',t('Bank transfers')]].map(([k,n])=>`<button data-o="seg" data-k="${k}" aria-pressed="${seg===k}">${n}</button>`).join('')}</div>
    <div class="two"><select id="fmon" aria-label="${t('Month')}"><option value="">${t('All of {year}',{year:S.year})}</option>${ms.map(m=>`<option value="${m}" ${m===mon?'selected':''}>${mname(m)}</option>`).join('')}</select>
    ${seg==='out'?`<select id="olabel" aria-label="${t('Label')}"><option value="">${t('All labels')}</option>${O().labels.map(l=>`<option value="${l.id}" ${+label===l.id?'selected':''}>${esc(l.name)}</option>`).join('')}</select>`:yearSel()}</div>`;
    if(seg==='transfer')h+=`<p class="small mut">${t('Between your accounts, to your investments, and to or from the shared accounts. Shared expenses you pay yourself are here too.')}</p>`;
    if(R.length)h+=`<h2>${t('They repeat by themselves')}</h2><div class="sheet">${R.map(r=>`<button class="row" data-o="rule" data-id="${r.id}"><b>${esc(r.note||what(r))}</b><span class="amt">${eur(r.amount)}</span><span class="sub"><span>${EVERY().find(([k])=>+k===r.every)?.[1]??t('Every {n} months',{n:r.every})}</span><span>${t('Next on {date}',{date:dshort(r.next)})}</span></span></button>`).join('')}</div><h2>${t('Done')}</h2>`;
    if(!L.length)h+=`<div class="sheet pad" style="margin-top:12px">${t('Nothing here yet. Use the button below to add.')}</div>`;
    else{
      h+=`<div class="sheet" style="margin-top:12px"><div class="row sum"><span>${L.length===1?t('1 movement'):t('{n} movements',{n:L.length})}</span><span class="amt">${eur(sum(L.map(x=>x.amount)))}</span></div></div>`;
      const G=[];for(const x of L){if(G.at(-1)?.[0]!==x.date)G.push([x.date,[]]);G.at(-1)[1].push(x)}
      h+=G.map(([d,xs])=>`<h2>${cap(dlong(d))}</h2><div class="sheet">${xs.map(x=>`<button class="row" data-o="edit" data-id="${x.id}"><b>${esc(x.note||what(x))}</b><span class="amt">${eur(x.amount)}</span><span class="sub"><span>${esc([x.note?what(x):'',where(x)].filter(Boolean).join(', '))}</span><span>${x.auto?t('automatic'):''}</span></span></button>`).join('')}</div>`).join('');
    }
    if(seg==='out')h+=`<details class="sheet" style="margin-top:14px"><summary>${t('Labels')}</summary>${O().labels.filter(l=>!l.archived).map(l=>`<button class="row" data-o="label" data-id="${l.id}"><b>${esc(l.name)}</b></button>`).join('')}<div class="pad"><button data-o="newlabel">${t('Add label')}</button></div></details>`;
    return h;
  }

  /* ------------------------------------------------ forms */
  const opt=(a,k='p')=>[k+a.id,a.name+(k==='s'?' ('+t('shared')+')':'')+(a.currency?' ('+a.currency+')':'')];
  const own=L=>L.map(a=>opt(a)),shared=()=>S.accounts.map(a=>opt(a,'s')),key=(p,b)=>p?'p'+p:b?'s'+b:undefined;
  const last=(k,o)=>{let v=null;try{v=localStorage.getItem('own-'+k)}catch{}return o.some(([x])=>x===v)?v:o.length===1?o[0][0]:undefined},keep=(k,v)=>{try{localStorage.setItem('own-'+k,v)}catch{}};
  const who=x=>O().person?[]:[{k:'person',l:t('Who are you in the budget?'),t:'opts',o:S.people.map(p=>[String(p.id),p.name]),v:x?.person?String(x.person):undefined}];
  const person=o=>{o.person=O().person??(o.person?+o.person:undefined)};
  const often=(x,rule)=>rule?[{k:'every',l:t('Repeat'),t:'select',o:EVERY().slice(1),v:String(x.every)}]:x?[]:[{k:'every',l:t('Repeat'),t:'select',o:EVERY(),v:'0',hint:t('It is recorded by itself on the same day, starting from the date above.')}];
  const day=(x,rule)=>rule?{k:'date',l:t('Next time'),t:'date',v:x.next,min:S.real_today,max:nextYear()}:{...dateField(x),max:x?S.today:nextYear()};
  const after=(k,sign)=>o=>{const v=o[k]||'',a=v[0]==='p'&&mine(+v.slice(1)),amt=parseAmount(o.amount??'');if(!a||a.currency)return'';
    if(o.date&&o.date<a.checked)return t('The balance does not change: you checked it on {date}, after this movement.',{date:dlong(a.checked)});
    return amt?t('Balance from {a} to {b}',{a:eur(a.balance),b:eur(a.balance+sign*amt)}):t('Balance {a}',{a:eur(a.balance)})};
  const pays=o=>o.from?.[0]==='s'?t('In the shared movements it appears only as an extra withdrawal of yours.'):after('from',-1)(o);
  async function put(kind,x,rule,o){
    o.every=+o.every||0;person(o);o.kind=kind;
    if(!rule&&!x&&o.date>S.real_today&&!o.every)throw new Error(t('The date is in the future'));
    await api('/api/own/'+(rule?'rules':'moves')+(x?'/'+x.id:''),x?'PUT':'POST',o);
    seg=kind==='common'?'transfer':kind;return o.every&&!x?t('From now on it repeats by itself'):t('Saved');
  }
  const gone=(x,rule)=>x&&(async()=>{await api(`/api/own/${rule?'rules':'moves'}/${x.id}`,'DELETE');return rule?t('It will not repeat any more'):t('Movement deleted')});
  const show=(title,x,rule,fields,save,intro='')=>form({title,intro:rule?t('The movements already done do not change.'):intro,fields,save,ok:x?t('Save'):t('Add'),del:gone(x,rule),delText:rule?t('Stop'):t('Delete')});

  function outForm(x,rule){
    const o=[...own(cash()),...shared()],ls=O().labels.filter(l=>!l.archived||l.id===x?.label);
    show(x?t('Edit expense'):t('New personal expense'),x,rule,[{k:'amount',l:t('Amount'),t:'amount',v:x?.amount,hint:rule?'':t('For a refund, put a minus in front.')},
      ...(ls.length?[{k:'label',l:t('Label'),t:'opts',o:[...ls.map(l=>[String(l.id),l.name]),['',t('None')]],v:String(x?.label??'')}]:[]),
      {k:'fresh',l:ls.length?t('Or a new label'):t('Label (optional)'),t:'text',hint:ls.length?'':t('For example Lunches, Clothes, Sport: you will see how much goes into each.')},
      {k:'note',l:t('Note (optional)'),t:'text',v:x?.note,list:'own-notes'},day(x,rule),{k:'from',l:t('Paid from'),t:'opts',o,v:x?key(x.src,x.box_src):last('out',o),live:x?null:pays},...who(x),...often(x,rule)],
      async f=>{keep('out',f.from);if(f.fresh)f.label=(await api('/api/own/labels','POST',{name:f.fresh})).id;else f.label=f.label?+f.label:null;
        f.title=t('Extra withdrawal');return put('out',x,rule,f)});
  }
  function inForm(x,rule){
    const o=own(cash());
    show(x?t('Edit income'):t('New income'),x,rule,[{k:'amount',l:t('Amount'),t:'amount',v:x?.amount},{k:'note',l:t('What is it?'),t:'text',v:x?x.note:t('Salary'),list:'own-notes'},day(x,rule),
      {k:'to',l:t('Into'),t:'opts',o,v:x?key(x.dst):last('in',o),live:x?null:after('to',1)},...often(x,rule)],f=>{keep('in',f.to);return put('in',x,rule,f)});
  }
  function trForm(x,rule,pre={}){
    const o=[...own(O().accounts),...shared()],abroad=O().accounts.filter(a=>a.currency),there=x&&(mine(x.dst)?.currency?x.there_in:mine(x.src)?.currency?x.there_out:null);
    show(x?t('Edit transfer'):t('New bank transfer'),x,rule,[{k:'from',l:t('From'),t:'select',o,v:x?key(x.src,x.box_src):pre.from??last('from',o)},
      {k:'to',l:t('To'),t:'select',o,v:x?key(x.dst,x.box_dst):pre.to??last('to',o)??o.find(([v])=>v[0]==='s')?.[0],live:f=>f.from===f.to?t('Choose two different accounts'):f.from?.[0]==='s'&&f.to?.[0]==='s'?t('Between two shared accounts use Movements, Shared'):f.to?.[0]==='s'?t('In the shared movements it appears as a deposit of yours.'):f.from?.[0]==='s'?t('In the shared movements it appears as a withdrawal of yours.'):''},
      {k:'amount',l:t('Amount'),t:'amount',v:x?.amount??pre.amount},
      ...(abroad.length&&!rule?[{k:'there',l:t('Amount in the other currency (optional)'),t:'amount',cur:abroad[0].currency,v:there||null,opt:1,hint:t('Only for {names}: what arrives there or leaves from there. Empty, it uses the rate of the day.',{names:esc(abroad.map(a=>a.name).join(', '))})}]:[]),
      {k:'note',l:t('Note (optional)'),t:'text',v:x?.note,hint:t('With a shared account the others read it too.')},day(x,rule),...who(x),...often(x,rule)],
      f=>{keep('from',f.from);keep('to',f.to);return put('transfer',x,rule,f)});
  }
  function labelForm(l){
    form({title:l?esc(l.name):t('New label'),fields:[{k:'name',l:t('Name'),t:'text',v:l?.name}],save:async o=>{await api('/api/own/labels'+(l?'/'+l.id:''),l?'PUT':'POST',o);return t('Saved')},
      del:l&&(async()=>{const r=await api('/api/own/labels/'+l.id,'DELETE');return r.result==='archived'?t('Label archived: the expenses keep it'):t('Label deleted')})});
  }
  const any=(x,rule)=>x.kind==='in'?inForm(x,rule):x.kind==='out'?outForm(x,rule):x.kind==='common'?txForm({...O().moves.find(m=>m.id===x.id),own:true,cat:x.common}):trForm(x,rule);
  /* from the shared pages: 0 means that it belongs to somebody else */
  function edit(i){const x=i&&O().moves.find(m=>m.id===i);if(x)any(x);else toast(i?t('Choose its year first, in Movements'):t('It comes from a personal account: only who recorded it can change it.'))}
  function open(i){me.on=true;acc=i?String(i):'';view='movements';mon=null;$('dlg').close();render();scrollTo(0,0)}
  function transfer(o){return api('/api/own/moves','POST',{...o,kind:'transfer',person:O().person??o.person})}
  /* a shared expense paid with one's own money */
  function common(x,o){return api('/api/own/moves'+(x?'/'+x.id:''),x?'PUT':'POST',{kind:'common',from:o.account,common:o.cat,amount:o.amount,date:o.date,note:o.note,title:t('Extra deposit'),person:O().person??(o.person?+o.person:undefined)})}
  const FORM={out:outForm,in:inForm,transfer:trForm};
  function add(){if(!O().accounts.length)Wealth.addOwn();else view==='trends'?outForm():FORM[seg]()}
  function addLabel(){return !O().accounts.length?t('Add account'):view==='trends'||seg==='out'?t('Add expense'):seg==='in'?t('Add income'):t('New bank transfer')}
  function click(d){
    if(d.o==='on'||d.o==='off'){me.on=d.o==='on';render();scrollTo(0,0)}
    else if(d.o==='seg'){seg=d.k;render()}
    else if(d.o==='acc'){acc=acc===d.id?'':d.id;render()}
    else if(d.o==='edit')edit(+d.id);
    else if(d.o==='rule')any(O().rules.find(r=>r.id===+d.id),true);
    else if(d.o==='label')labelForm(lab(+d.id));
    else if(d.o==='newlabel')labelForm();
    else if(d.o==='account')Wealth.addOwn();
    else if(d.o==='see'){label=d.id;seg='out';mon='';view='movements';render();scrollTo(0,0)}
  }
  function change(e){if(e.id!=='olabel')return false;label=e.value;return true}

  /* ------------------------------------------------ what they add up to */
  const N=[...Array(12).keys()],at=i=>S.year+'-'+String(i+1).padStart(2,'0'),col=f=>N.map(i=>sum(O().moves.filter(x=>x.date.startsWith(at(i))).map(f)));
  const spent=x=>x.kind==='out'?x.amount:0,got=x=>x.kind==='in'?x.amount:0,given=x=>x.kind==='common'||x.box_dst?x.amount:x.box_src?-x.amount:0;
  const put_=x=>x.kind!=='transfer'?0:(mine(x.dst)?.kind==='investment'?x.amount:0)-(mine(x.src)?.kind==='investment'?x.amount:0);
  function stats(){
    const M=O().moves,row=(n,v)=>R(n,v),s=sum(M.map(spent)),g=sum(M.map(got)),c=sum(M.map(given)),p=sum(M.map(put_)),by={};
    for(const x of M)if(x.kind==='out')by[x.label??'']=(by[x.label??'']||0)+x.amount;
    const B=Object.entries(by).sort((a,b)=>b[1]-a[1]),top=Math.max(...B.map(x=>x[1]),1),ix=N.filter(i=>at(i)>=S.start);
    const tr=(n,v,h)=>`<tr${h?' style="font-weight:700"':''}><td>${esc(n)}</td>${ix.map(i=>`<td>${v[i]?nf.format(v[i]/100):'–'}</td>`).join('')}<td><b>${nf.format(sum(v)/100)}</b></td></tr>`,nm=k=>k?lab(+k)?.name??'?':t('No label');
    return `<div style="max-width:210px;margin-bottom:12px">${yearSel()}</div>${!M.length?`<div class="sheet pad">${t('Record your personal movements: here you will see where the money goes.')}</div>`:`
    <figure class="sheet"><figcaption>${t('Income and personal expenses')}</figcaption><div class="leg"><span><i></i>${t('Income')}</span><span><i class="q" style="background:var(--ochre)"></i>${t('Expenses')}</span></div><div id="o1"></div></figure>
    <h2>${t('{year} so far',{year:S.year})}</h2><div class="sheet">${row(t('Income'),g)}${row(t('Personal expenses'),-s)}${row(t('Paid into the shared account'),-c)}${SUM(t('Left to you'),g-s-c)}${p?R(t('Of which invested'),p):''}</div>
    ${B.length?`<h2>${t('Where it goes')}</h2><div class="sheet">${B.map(([k,v])=>`<button class="row" data-o="see" data-id="${k}"><b>${esc(nm(k))}</b><span class="amt">${eur(v)}</span><div class="bar" aria-hidden="true"><i style="width:${Math.max(0,v/top*100)}%"></i></div><span class="sub"><span>${t('{p}% of personal expenses',{p:nf0.format(s>0?v/s*100:0)})}</span></span></button>`).join('')}</div>`:''}
    <h2>${t('Month by month')}</h2><div class="sheet scroll"><table><thead><tr><th>${t('Spent')}</th>${ix.map(i=>`<th>${cap(M3[i])}</th>`).join('')}<th>${t('Total')}</th></tr></thead><tbody>${B.map(([k])=>tr(nm(k),col(x=>x.kind==='out'&&String(x.label??'')===k?x.amount:0))).join('')}${tr(t('Personal expenses'),col(spent),1)}${tr(t('Income'),col(got),1)}</tbody></table></div>`}`;
  }
  function draw(){
    if(!$('o1'))return;const s=col(spent),g=col(got);
    plot('o1',{bars:{v:s,c:()=>'var(--ochre)'},lines:[{v:g.map((v,i)=>at(i)>=S.start&&at(i)<=S.month?v:null),c:'var(--fill)'}],tip:i=>t('Income')+' '+eur(g[i])+'<br>'+t('Expenses')+' '+eur(s[i])});
  }
  return me;
})();

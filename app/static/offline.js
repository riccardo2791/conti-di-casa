/* Working without a connection: the last figures received stay on the device, and new entries wait here until they can be sent.
   Every entry carries its own code (uid), so the server recognises it if it arrives twice. */
const Offline=(()=>{
  const KINDS=['tx','deposits','extras','transfers','moves'];
  const read=(k,d)=>{try{return JSON.parse(localStorage.getItem(k))??d}catch{return d}};
  const write=(k,v)=>{try{v===null?localStorage.removeItem(k):localStorage.setItem(k,JSON.stringify(v));return true}catch{return false}};
  let off=false,sending=null;
  const supported='serviceWorker' in navigator&&isSecureContext;
  const enabled=()=>supported&&read('offline',true);
  const queue=()=>read('queue',[]);
  const code=()=>[...crypto.getRandomValues(new Uint8Array(16))].map(b=>b.toString(16).padStart(2,'0')).join('');
  const localDay=()=>{const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`};

  function keep(s){if(enabled()&&!s.empty&&!year)write('state',{at:Date.now(),s});else if(s.empty)write('state',null)}
  function last(){const c=enabled()?read('state',null):null;if(!c)return null;
    const day=localDay();c.s.saved=c.at;c.s.real_today=day>c.s.real_today?day:c.s.real_today;c.s.today=c.s.real_today>c.s.today?c.s.real_today:c.s.today;return c.s}
  function forget(){write('state',null);write('queue',null);off=false}
  function setEnabled(v){write('offline',v);if(!v)write('state',null)}

  /* Adds the entries still to be sent to the figures shown, with the same rules as the server. */
  function overlay(s){
    if(s.empty)return s;
    const b=s.balance,A=i=>s.accounts.find(a=>a.id===i),C=i=>s.cats.find(c=>c.id===i);
    const pay=(i,d,q)=>{const a=A(i);if(!a||q.o.date<a.checked)return;a.balance+=a.kind==='debt'?-d:d;b.money+=d};
    for(const q of queue()){
      const o=q.o,m=o.date.slice(0,7),i=+m.slice(5)-1,mine=m.slice(0,4)===String(s.year);
      if(mine)s[q.kind].unshift({...o,id:'q'+q.uid,by_user:q.by||'',pending:q.uid,error:q.error});
      if(q.error)continue;
      const use=(id,a,k)=>{const c=C(id);if(!c)return;c.today-=a;c.end-=a;b.residuals-=a;if(c.core)b.core-=a;
        if(m===s.month&&k==='spent')c.spent+=a;else c.carry-=a;
        if(mine){c.year[k][i]+=k==='spent'?a:-a;for(let n=i;n<12;n++)c.year.left[n]-=a}};
      if(q.kind==='tx'){use(o.cat,o.amount,'spent');pay(o.account,-o.amount,q);if(mine){s.actual.spent+=o.amount;s.actual.net-=o.amount}}
      if(q.kind==='deposits'){b.savings+=o.amount;pay(o.account,o.amount,q);if(mine){s.actual.in+=o.amount;s.actual.net+=o.amount;const p=s.people.find(p=>p.id===o.person);if(p)p.months[i].in+=o.amount}}
      if(q.kind==='extras'){b.savings-=o.amount;pay(o.account,-o.amount,q);if(mine){s.actual.extras+=o.amount;s.actual.net-=o.amount}}
      if(q.kind==='transfers'){use(o.src,o.amount,'moved');use(o.dst,-o.amount,'moved')}
      if(q.kind==='moves'){pay(o.src,-o.amount,q);pay(o.dst,o.amount,q)}
    }
    s.actual.net_pct=s.actual.in?Math.round(s.actual.net/s.actual.in*1e4)/100:null;
    b.total=b.money-b.savings;b.after_fixed=b.total-b.unpaid;b.today=b.after_fixed-b.to_mature;b.check=b.today-b.residuals;
    for(const k of KINDS)s[k].sort((x,y)=>x.date<y.date?1:x.date>y.date?-1:0);
    return s;
  }

  const body=q=>({...q.o,uid:q.uid,written:q.written/1000,ledger:q.ledger});
  /* A new entry: straight to the server if possible, otherwise it waits on the device. */
  async function add(kind,o){
    const q={uid:code(),kind,o,written:Date.now(),by:S.me,ledger:S.ledger};
    if(!off)try{return await api('/api/'+kind,'POST',body(q),false,8000)}catch(e){if(!e.offline||!enabled())throw e}
    if(!write('queue',[...queue(),q]))throw new Error(t('There is no space left on this device.'));
    off=true;return {queued:true};
  }
  function change(uid,o){write('queue',queue().map(q=>q.uid===uid?{...q,o,error:undefined}:q))}
  function remove(uid){write('queue',queue().filter(q=>q.uid!==uid))}
  /* Sends what is waiting, oldest first. An entry the server refuses stays here with the reason, and does not stop the others. */
  function flush(){
    return sending??=(async()=>{let n=0;
      for(const q of queue()){
        if(q.error||!queue().some(x=>x.uid===q.uid))continue;
        try{await api('/api/'+q.kind,'POST',body(q),false,8000);remove(q.uid);n++}
        catch(e){if(e.offline||!e.refused)throw e;write('queue',queue().map(x=>x.uid===q.uid?{...x,error:e.message}:x))}
      }
      return n})().finally(()=>{sending=null});
  }
  function banner(){
    const q=queue(),bad=q.filter(x=>x.error).length,wait=q.length-bad,L=[];
    if(off&&S)L.push(`<b>${t('You are offline.')}</b> ${t('Figures as of {date}.',{date:new Intl.DateTimeFormat(LOCALE(),{day:'numeric',month:'long',hour:'2-digit',minute:'2-digit'}).format(S.saved||Date.now())})}`);
    if(wait)L.push(wait===1?t('1 movement will be sent as soon as there is a connection.'):t('{n} movements will be sent as soon as there is a connection.',{n:wait}));
    if(bad)L.push(`<span class="neg">${bad===1?t('1 movement was refused by the server: open it in Movements.'):t('{n} movements were refused by the server: open them in Movements.',{n:bad})}</span>`);
    $('net').innerHTML=L.length?`<div class="note ${bad?'bad':''}">${L.map(x=>`<div>${x}</div>`).join('')}${off?`<button data-net style="margin-top:8px">${t('Connect')}</button>`:''}</div>`:'';
  }
  if(supported){
    navigator.serviceWorker.register('/sw.js').catch(()=>{});
    navigator.serviceWorker.addEventListener('message',e=>{if(e.data==='updated'&&!$('dlg').open&&!off)location.reload()});
  }
  return {supported,enabled,setEnabled,keep,last,forget,overlay,add,change,remove,flush,banner,queue,get off(){return off},set off(v){off=v}};
})();

/* Guided setup: everything stays in the browser until the last step, then a single request creates the ledger. */
const Setup=(()=>{
  const KEY='setup-draft';
  const fresh=()=>({step:0,start:'',currency:LANG==='it'?'EUR':(Intl.DateTimeFormat().resolvedOptions().timeZone||'').startsWith('Europe/London')?'GBP':'EUR',goal:'20',bonus:'',access:'open',payer:'0',
    people:[person()],fixed:[],accounts:[{name:t('Bank account'),kind:'account',balance:''}],
    categories:[['Groceries',1,0],['Restaurants and bars',1,0],['Transport',0,0],['Home',0,0],['Health and personal care',0,0],['Subscriptions',0,0],['Gifts',0,0],['Leisure',0,0],['Holidays',0,1]].map(([n,core,fund])=>({name:t(n),budget:'',core:!!core,fund:!!fund,opening:''}))});
  const person=()=>({name:'',salary:'',months:'12',share:'100',password:''});
  let W=null,err='';
  const steps=()=>['start','people','fixed','categories','accounts',...(S.managed?[]:['access']),'review'];
  const save=()=>{try{localStorage.setItem(KEY,JSON.stringify({...W,people:W.people.map(p=>({...p,password:''}))}))}catch{}};
  const clear=()=>{W=null;try{localStorage.removeItem(KEY)}catch{}};
  const open=()=>{if(W)return;try{W=JSON.parse(localStorage.getItem(KEY))}catch{}
    if(!W?.people){W=fresh();if(S.managed&&S.users.length)W.people=S.users.map(u=>({...person(),name:cap(u)}))}
    const now=S.real_today.slice(0,7);if(![now,addM(now,1)].includes(W.start))W.start=+S.real_today.slice(8)>20?addM(now,1):now;
    W.step=Math.min(W.step,steps().length-1)};
  const amt=v=>String(v).trim()?parseAmount(v):0;
  const pct=v=>{const n=+String(v).replace(',','.');return Number.isFinite(n)?n:0};

  function figures(){
    const inc=sum(W.people.map(p=>(amt(p.salary)||0)*(+p.months||0))),pot=sum(W.people.map(p=>(amt(p.salary)||0)*pct(p.share)/100*(+p.months||0)))+(amt(W.bonus)||0);
    const fix=sum(W.fixed.map(f=>amt(f.amount)||0)),inv=sum(W.fixed.filter(f=>f.invest).map(f=>amt(f.amount)||0)),cat=sum(W.categories.map(c=>amt(c.budget)||0));
    const left=pot/12-fix-cat,saved=pot-12*(fix+cat-inv);
    const money=sum(W.accounts.map(a=>(a.kind==='debt'?-1:1)*(amt(a.balance)||0))),aside=sum(W.categories.map(c=>amt(c.opening)||0));
    return {inc,pot:pot/12,fix,inv,cat,left,saved,pct:inc?saved/inc*100:0,money,aside,savings:money-aside};
  }
  const inp=(path,v,label,o={})=>`<div class="f"><label for="w-${path}">${label}</label><input id="w-${path}" data-w="${path}" value="${esc(v)}" ${o.num?'inputmode="decimal" class="num" placeholder="0"':''} ${o.type?`type="${o.type}"`:''} ${o.ph?`placeholder="${esc(o.ph)}"`:''} ${o.ac?`autocomplete="${o.ac}"`:'autocomplete="off"'} maxlength="80"></div>`;
  const sel=(path,v,label,opts)=>`<div class="f"><label for="w-${path}">${label}</label><select id="w-${path}" data-w="${path}">${opts.map(([k,n])=>`<option value="${k}" ${String(v)===String(k)?'selected':''}>${esc(n)}</option>`).join('')}</select></div>`;
  const del=(list,i,name)=>`<button class="x" data-del="${list}.${i}" aria-label="${esc(t('Remove {name}',{name:name||''}))}">×</button>`;
  const row=(n,v,c='')=>`<div class="row"><span>${n}</span><span class="amt ${c}">${v}</span></div>`;

  const PAGES={
  start(){const now=S.real_today.slice(0,7);return [t('Set up your budget'),t('A few questions about income, fixed costs and spending. It takes about ten minutes, and everything can be changed later.'),
    `<div class="sheet item">${sel('lang',LANG,t('Language'),Object.entries(LANGS))}${sel('currency',W.currency,t('Currency'),CURRENCIES.map(c=>[c,c]))}
    ${sel('start',W.start,t('First month'),[now,addM(now,1)].map(m=>[m,mname(m)]))}
    <p class="small mut" style="margin:0">${t('The simplest is to begin on the first of a month. If you begin with the current month, record only the expenses from today on.')}</p></div>
    <p class="mut">${t('Already used the app? You can bring back a copy you downloaded.')}</p><button data-act="restore">${t('Restore a copy')}</button>`]},
  people(){return [t('Who contributes?'),t('Everyone who puts money into the shared budget. On your own? Leave just one person.'),
    W.people.map((p,i)=>`<div class="sheet item"><div class="top">${inp(`people.${i}.name`,p.name,t('Name'))}${W.people.length>1?del('people',i,p.name):''}</div>
      <div class="grid">${inp(`people.${i}.salary`,p.salary,t('Net monthly salary'),{num:1})}${sel(`people.${i}.months`,p.months,t('Salaries per year'),[12,13,14,15,16].map(n=>[n,n]))}${inp(`people.${i}.share`,p.share,t('Share in %'),{num:1})}</div>
      <div class="small mut" data-out="quota.${i}"></div></div>`).join('')+`<button data-new="people">${t('Add person')}</button>
    <p class="small mut">${t('The share is how much of the salary goes into the shared budget: with 100% everything, with 80% the remaining 20% stays personal.')}</p>
    <div class="sheet item">${inp('bonus',W.bonus,t('Other income per year'),{num:1})}<p class="small mut" style="margin:0">${t('Refunds, benefits or bonuses that go into the shared budget. Leave empty if there are none.')}</p></div>`]},
  fixed(){const sug=['Rent','Mortgage','Utilities','Insurance','Childcare','Loan','Investment plan'].filter(n=>!W.fixed.some(f=>f.name===t(n)));
    return [t('Fixed costs'),t('Payments that come back every month with the same amount. The app counts them by itself on the day they are charged.'),
    W.fixed.map((f,i)=>`<div class="sheet item"><div class="top">${inp(`fixed.${i}.name`,f.name,t('Name'))}${del('fixed',i,f.name)}</div>
      <div class="grid">${inp(`fixed.${i}.amount`,f.amount,t('Amount per month'),{num:1})}${sel(`fixed.${i}.day`,f.day,t('Day it is charged'),[...Array(31)].map((_,k)=>[k+1,k+1]))}</div>
      <label class="check"><input type="checkbox" data-w="fixed.${i}.invest" ${f.invest?'checked':''}><span>${t('It is an investment: it counts as savings')}</span></label></div>`).join('')
    +`<div class="chips">${sug.map(n=>`<button data-sug="${n}">${t(n)}</button>`).join('')}<button data-new="fixed">${t('Something else')}</button></div>`]},
  categories(){return [t('Spending categories'),t('How much do you want to spend each month? Rename, remove or add categories as you like. For yearly costs, divide by 12.'),
    `<div class="sheet">${W.categories.map((c,i)=>`<div class="line"><input data-w="categories.${i}.name" value="${esc(c.name)}" aria-label="${t('Name')}" maxlength="80"><input class="num" inputmode="decimal" placeholder="0" data-w="categories.${i}.budget" value="${esc(c.budget)}" aria-label="${esc(t('Budget for {name}',{name:c.name}))}">${del('categories',i,c.name)}</div>`).join('')}</div>
    <div class="acts"><button data-new="categories">${t('Add category')}</button></div>
    <div class="sheet item" style="margin-top:14px">${inp('goal',W.goal,t('Savings goal in %'),{num:1})}<p class="small mut" style="margin:0">${t('Of all the salaries. The app tells you if the budget stays above it.')}</p></div>`]},
  accounts(){return [t('Accounts and cash'),W.start===S.real_today.slice(0,7)?t('Write the balances as of today. From then on they follow what you record, and when they differ from the real ones a movement is missing.'):t('Write the balances you expect on the first of the month: you can correct them that day. From then on they follow what you record, and when they differ from the real ones a movement is missing.'),
    W.accounts.map((a,i)=>`<div class="sheet item"><div class="top">${inp(`accounts.${i}.name`,a.name,t('Name'))}${del('accounts',i,a.name)}</div><div class="grid">${sel(`accounts.${i}.kind`,a.kind,t('Type'),KINDS())}${inp(`accounts.${i}.balance`,a.balance,t('Balance'),{num:1})}</div></div>`).join('')
    +`<button data-new="accounts">${t('Add account')}</button>${W.fixed.length&&W.accounts.length?`<div class="sheet item" style="margin-top:14px">${sel('payer',W.accounts[W.payer]?W.payer:'0',t('Fixed costs are paid from'),W.accounts.map((a,i)=>[i,a.name||'…']))}<p class="small mut" style="margin:0">${t('You can set a different account for each one later.')}</p></div>`:''}
    <details class="sheet" style="margin-top:14px" ${W.categories.some(c=>c.opening)?'open':''}><summary>${t('Money already set aside for a category')}</summary><p class="small mut pad" style="margin:0;padding-top:0">${t('For example what you have already saved for holidays. Everything else in the accounts counts as savings.')}</p>
    ${W.categories.map((c,i)=>`<div class="line" style="grid-template-columns:minmax(0,1fr) 128px"><label for="o${i}">${esc(c.name)}</label><input id="o${i}" class="num" inputmode="decimal" placeholder="0" data-w="categories.${i}.opening" value="${esc(c.opening)}"></div>`).join('')}</details>`]},
  access(){return [t('Who can open the app?'),t('It can be changed at any time from Budget.'),
    `<div class="sheet item"><div class="opts">${[['open',t('Without password')],['password',t('With a password each')]].map(([v,n])=>`<label><input type="radio" name="access" data-w="access" data-redraw value="${v}" ${W.access===v?'checked':''}><span>${n}</span></label>`).join('')}</div>
    <p class="small mut" style="margin:0">${W.access==='open'?t('Anyone on your home network can see and change everything, guests on the Wi-Fi included. Never do this if the app can be reached from the internet.'):t('You sign in with your name and your password, at least 6 characters.')}</p>
    ${W.access==='password'?W.people.map((p,i)=>inp(`people.${i}.password`,p.password,esc(t('Password for {name}',{name:p.name})),{type:'password',ac:'new-password'})).join(''):''}</div>`]},
  review(){const f=figures();return [t('Check and start'),t('This is the plan for an average month.'),
    `<div class="sheet">${row(t('Into the shared budget'),eur(f.pot))}${row(t('Fixed costs'),eur(-f.fix))}${row(t('Categories'),eur(-f.cat))}<div class="row sum"><span>${t('Left over each month')}</span><span class="amt ${cls(f.left)}">${eur(f.left)}</span></div>
    ${row(t('Savings in a year, investments included'),eur(f.saved),cls(f.saved))}${row(t('Share of the salaries saved'),nf.format(f.pct)+'%',f.pct<pct(W.goal)?'neg':'')}</div>
    ${f.left<0?`<div class="note bad" style="margin-top:12px">${t('The budget is higher than the income. You can start anyway, but the savings will go down every month.')}</div>`:f.pct<pct(W.goal)?`<div class="note" style="margin-top:12px">${t('You are below your goal of {goal}%.',{goal:nf0.format(pct(W.goal))})}</div>`:''}
    <h2 style="font-size:18px;margin:24px 2px 8px">${t('Starting point, {month}',{month:mname(W.start)})}</h2><div class="sheet">${row(t('In the accounts'),eur(f.money))}${row(t('Already set aside'),eur(-f.aside))}<div class="row sum"><span>${t('Savings')}</span><span class="amt ${cls(f.savings)}">${eur(f.savings)}</span></div></div>`]}
  };
  function live(){
    const f=figures(),k=steps()[W.step];
    W.people.forEach((p,i)=>{const o=document.querySelector(`[data-out="quota.${i}"]`);if(o)o.textContent=t('Puts in {a} for each salary',{a:eur(Math.round((amt(p.salary)||0)*pct(p.share)/100))})});
    const L=document.querySelector('.live');
    const c=k==='people'?[t('Shared budget, average month'),eur0(f.pot)]:k==='fixed'?[t('Left after fixed costs'),eur0(f.pot-f.fix),f.pot<f.fix]:k==='categories'?[t('Left over each month')+', '+t('{p}% saved',{p:nf.format(f.pct)}),eur0(f.left),f.left<0]:k==='accounts'?[t('Savings'),eur0(f.savings),f.savings<0]:null;
    L.hidden=!c;if(c)L.innerHTML=`<span>${c[0]}</span><b class="${c[2]?'neg':''}">${c[1]}</b>`;
  }
  function render(){
    open();const st=steps(),k=st[W.step],[h,lead,html]=PAGES[k]();currency(W.currency);
    $('title').textContent='Conti di casa';$('date').textContent=t('Step {a} of {b}',{a:W.step+1,b:st.length});
    $('view').innerHTML=`<section class="setup"><div class="steps" aria-hidden="true">${st.map((_,i)=>`<i class="${i<=W.step?'on':''}"></i>`).join('')}</div><h2 tabindex="-1">${h}</h2><p class="lead">${lead}</p>${html}<div class="err" role="alert">${esc(err)}</div></section>
    <div class="dock"><div><div class="live"></div><div class="go">${W.step?`<button data-nav="-1">${t('Back')}</button>`:''}<button class="main" data-nav="1">${W.step===st.length-1?t('Create the budget'):t('Continue')}</button></div></div></div>`;
    live();
  }
  function check(k){
    const need=(ok,path,msg)=>{if(!ok){document.querySelector(`[data-w="${path}"]`)?.focus();throw new Error(msg)}};
    const money=(v,path)=>need(!String(v).trim()||parseAmount(v)!==null,path,t('Write a valid amount, for example {ex}.',{ex:nf.format(12.5)}));
    if(k==='people'){W.people.forEach((p,i)=>{need(p.name.trim(),`people.${i}.name`,t('Write a name for everyone.'));need(!p.name.includes(':'),`people.${i}.name`,t('A name cannot contain a colon'));money(p.salary,`people.${i}.salary`);need(pct(p.share)>=0&&pct(p.share)<=100&&/^[\d.,]+$/.test(p.share.trim()),`people.${i}.share`,t('The share goes from 0 to 100.'))});
      need(new Set(W.people.map(p=>p.name.trim().toLowerCase())).size===W.people.length,`people.${W.people.length-1}.name`,t('Two people have the same name.'));money(W.bonus,'bonus')}
    if(k==='fixed')W.fixed.forEach((f,i)=>{need(f.name.trim(),`fixed.${i}.name`,t('Write a name, or remove the item.'));money(f.amount,`fixed.${i}.amount`)});
    if(k==='categories'){need(W.categories.length,'',t('Add at least one category'));W.categories.forEach((c,i)=>{need(c.name.trim(),`categories.${i}.name`,t('Write a name, or remove the item.'));money(c.budget,`categories.${i}.budget`)});need(/^\d{1,3}$/.test(String(W.goal).trim())&&+W.goal<=100,'goal',t('The goal is a whole number from 0 to 100.'))}
    if(k==='accounts'){W.accounts.forEach((a,i)=>{need(a.name.trim(),`accounts.${i}.name`,t('Write a name, or remove the item.'));money(a.balance,`accounts.${i}.balance`)});W.categories.forEach((c,i)=>money(c.opening,`categories.${i}.opening`))}
    if(k==='access'&&W.access==='password')W.people.forEach((p,i)=>need(p.password.length>=6,`people.${i}.password`,t('The password needs at least 6 characters')));
  }
  async function finish(btn){
    btn.disabled=true;
    try{
      await api('/api/setup','POST',{start:W.start,currency:W.currency,goal:+W.goal,bonus:amt(W.bonus),access:W.access,fixed_account:W.accounts.length?(W.accounts[W.payer]?+W.payer:0):null,
        people:W.people.map(p=>({name:p.name,salary:amt(p.salary),months:+p.months,share:pct(p.share),...(W.access==='password'?{password:p.password}:{})})),
        fixed:W.fixed.map(f=>({name:f.name,amount:amt(f.amount),day:+f.day,invest:!!f.invest})),
        categories:W.categories.map(c=>({name:c.name,budget:amt(c.budget),core:c.core,fund:c.fund,opening:amt(c.opening)})),
        accounts:W.accounts.map(a=>({name:a.name,kind:a.kind,balance:amt(a.balance)}))});
      const locked=W.access==='password';clear();view='today';if(locked){location.reload();return}await load();scrollTo(0,0);toast(t('Your budget is ready'));
    }catch(e){err=e.message;render()}
  }
  function input(el){
    if(!el.dataset.w)return false;
    const p=el.dataset.w.split('.'),v=el.type==='checkbox'?el.checked:el.value;
    if(p[0]==='lang'){setLang(v);const d=fresh();W.categories=d.categories;W.accounts=d.accounts;render();return true}
    if(p.length===3)W[p[0]][+p[1]][p[2]]=v;else W[p[0]]=v;
    err='';const box=document.querySelector('.setup .err');if(box)box.textContent='';
    save();if('redraw' in el.dataset||p[0]==='currency')render();else live();
    return true;
  }
  function click(b){
    const d=b.dataset,k=steps()[W.step];
    if(d.nav){err='';
      if(d.nav==='1'){try{check(k)}catch(e){err=e.message;document.querySelector('.setup .err').textContent=err;return}
        if(k==='review'){finish(b);return}}
      W.step+=+d.nav;save();render();scrollTo(0,0);document.querySelector('.setup h2').focus({preventScroll:true})}
    else if(d.del){const [l,i]=d.del.split('.');W[l].splice(+i,1);save();render()}
    else if(d.new||d.sug){const l=d.new||'fixed';
      W[l].push({people:person,fixed:()=>({name:d.sug?t(d.sug):'',amount:'',day:'1',invest:d.sug==='Investment plan'}),categories:()=>({name:'',budget:'',core:false,fund:false,opening:''}),accounts:()=>({name:'',kind:'account',balance:''})}[l]());
      save();render();document.querySelector(`[data-w="${l}.${W[l].length-1}.${d.sug?'amount':'name'}"]`)?.focus()}
  }
  return {render,input,click,clear};
})();

/* Sign-in page: sign in, first access of an account without a password, new account, forgotten password. */
const Login=(()=>{
  let mode='login',who='',mail=false,demo=null,err='',done='',busy=false;
  const F=(k,l,o={})=>`<div class="f"><label for="l-${k}">${l}</label><input id="l-${k}" name="${k}" type="${o.type||'text'}" value="${esc(o.v||'')}" autocomplete="${o.ac||'off'}" autocapitalize="none" spellcheck="false" maxlength="200" ${o.mode?`inputmode="${o.mode}"`:''} required>${o.hint?`<div class="hint">${o.hint}</div>`:''}</div>`;
  const pass=(ac,l=t('Password'),hint='')=>F('password',l,{type:'password',ac,hint})+`<label class="check"><input type="checkbox" data-show><span>${t('Show the password')}</span></label>`;
  const rule=()=>t('At least 8 characters.');
  const link=(m,l)=>`<button type="button" class="link" data-mode="${m}">${l}</button>`;
  const back=()=>link('login',t('Back to sign-in'));
  const PAGES={
    demo:()=>({h:t('Look around'),p:t('A made-up family with made-up numbers. You can add, change and delete whatever you want: every night it goes back to how it was.'),f:`<div class="enter">${demo.map((n,i)=>`<button type="button" class="main" data-enter="${i}">${t('Come in as {name}',{name:esc(n)})}</button>`).join('')}</div><p class="small mut">${t('Each of them has personal items the other does not see: try both.')}</p>`,ok:'',links:''}),
    login:()=>({h:t('Sign in'),f:F('who',t('Name or email'),{v:who,ac:'username'})+pass('current-password'),ok:t('Sign in'),links:link('forgot',t('Forgot your password?'))+link('register',t('Create an account'))}),
    first:()=>({h:t('Welcome, {name}',{name:esc(cap(who))}),p:t('It is your first sign-in: choose your password and the email for getting it back.'),f:`<input type="hidden" name="username" value="${esc(who)}" autocomplete="username">`+F('email',t('Email'),{type:'email',ac:'email'})+pass('new-password',t('New password'),rule()),ok:t('Save and sign in'),links:back()}),
    register:()=>({h:t('Create an account'),p:t('Someone who already uses the app will have to confirm it.'),f:F('name',t('Name'),{v:who.includes('@')?'':who,ac:'username'})+F('email',t('Email'),{type:'email',ac:'email'})+pass('new-password',t('Password'),rule()),ok:t('Create the account'),links:back()}),
    forgot:()=>mail?{h:t('Forgot your password?'),p:t('You get a code by email to choose a new one. The old password cannot be sent: not even the server knows it.'),f:F('who',t('Name or email'),{v:who,ac:'username'}),ok:t('Send the code'),links:link('code',t('I already have a code'))+back()}
      :{h:t('Forgot your password?'),p:t('This server cannot send emails yet. The administrator can create a code for you with this command on the server:'),f:`<code class="cmd">docker exec conti python server.py reset-code ${esc(t('NAME'))}</code>`,ok:'',links:link('code',t('I have a code'))+back()},
    code:()=>({h:t('Choose a new password'),f:F('who',t('Name or email'),{v:who,ac:'username'})+F('code',t('Code'),{ac:'one-time-code',mode:'numeric',hint:mail?t('It arrives by email and is valid for 15 minutes. Look in the spam too.'):''})+pass('new-password',t('New password'),rule()),ok:t('Save and sign in'),links:back()}),
    wait:()=>({h:t('Almost there'),p:t('Your account is ready. Someone who already uses the app has to confirm it, from Budget: then you can sign in.'),f:'',ok:t('Try to sign in'),links:''})
  };
  function render(){
    $('nav').hidden=$('add').hidden=true;$('title').textContent='';$('date').textContent='';$('alert').innerHTML='';if($('dlg').open)$('dlg').close();
    const p=PAGES[mode]();
    $('view').innerHTML=`<section class="door"><img src="/icon.svg" alt="" width="68" height="68"><p class="brand">Conti di casa</p>
      <form class="sheet" novalidate><h2>${p.h}</h2>${p.p?`<p class="mut">${p.p}</p>`:''}${done?`<div class="note" role="status">${esc(done)}</div>`:''}${p.f}<div class="err" role="alert">${esc(err)}</div>${p.ok?`<button class="main">${p.ok}</button>`:''}</form>
      <div class="links">${p.links}</div></section>`;
    const f=$('view').querySelector('form');
    f.onsubmit=e=>{e.preventDefault();submit(f)};
    f.oninput=()=>{f.querySelector('.err').textContent=err=''};
    f.querySelectorAll('[data-show]').forEach(c=>c.onchange=()=>{f.elements.password.type=c.checked?'text':'password'});
    $('view').querySelectorAll('[data-mode]').forEach(b=>b.onclick=()=>{if(f.elements.who)who=f.elements.who.value.trim();go(b.dataset.mode)});
    $('view').querySelectorAll('[data-enter]').forEach(b=>b.onclick=async()=>{try{await api('/api/demo','POST',{who:+b.dataset.enter});view='today';await load()}catch(e){f.querySelector('.err').textContent=e.message}});
    [...f.querySelectorAll('input:not([type=hidden]):not([type=checkbox])')].find(i=>!i.value)?.focus();
  }
  function go(m,note=''){mode=m;err='';done=note;render();scrollTo(0,0)}
  async function submit(f){
    if(busy)return;
    const o=Object.fromEntries([...new FormData(f)].map(([k,v])=>[k,k==='password'?v:v.trim()])),E=f.querySelector('.err');
    const empty=[...f.querySelectorAll('input[required]')].find(i=>!i.value.trim());
    if(empty&&!(mode==='login'&&empty.name==='password')){E.textContent=t('Fill in: {what}',{what:f.querySelector(`label[for="${empty.id}"]`).textContent});empty.focus();return}
    if(o.who)who=o.who;
    busy=true;
    try{
      if(mode==='wait'){go('login');return}
      if(mode==='login'){const r=await api('/api/login','POST',{who,password:o.password||''});if(r.first){who=r.name;go('first');return}if(r.pending){go('wait');return}}
      if(mode==='first'){const r=await api('/api/claim','POST',{name:who,email:o.email,password:o.password});if(r.pending){go('wait');return}}
      if(mode==='register'){const r=await api('/api/register','POST',o);who=o.name;if(r.pending){go('wait');return}}
      if(mode==='forgot'){await api('/api/forgot','POST',{who,lang:LANG});go('code',t('If this account exists, the code is on its way.'));return}
      if(mode==='code')await api('/api/reset-password','POST',{who,code:o.code,password:o.password});
      mode='login';done='';view='today';await load();
    }catch(e){err=e.message;E.textContent=err}finally{busy=false}
  }
  return {open(info){mail=!!info.mail;demo=info.demo;if(!document.querySelector('.door')){mode=demo?'demo':'login';err=done='';render()}}};
})();

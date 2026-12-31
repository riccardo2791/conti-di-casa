/* Keeps a copy of the interface, so that the app opens without a connection. It never touches the data: see offline.js. */
const CACHE='app';
const FILES=['/index.html','/style.css','/i18n.js','/setup.js','/offline.js','/app.js','/manifest.webmanifest','/icon.svg','/icon-192.png','/favicon-32.png'];

/* Downloads everything and replaces the copy only if it is complete: files of two versions are never mixed. */
async function update(){
  const got=await Promise.all(FILES.map(async f=>{const r=await fetch(f,{cache:'no-store'});if(!r.ok)throw new Error(f);return [f,r,await r.arrayBuffer()]}));
  const cache=await caches.open(CACHE);let changed=false;
  for(const [f,r,body] of got){
    const old=await cache.match(f),was=old&&new Uint8Array(await old.arrayBuffer()),is=new Uint8Array(body);
    if(!was||was.length!==is.length||was.some((x,i)=>x!==is[i]))changed=!!was||changed;
    await cache.put(f,new Response(body,{headers:{'Content-Type':r.headers.get('Content-Type')||'','Content-Security-Policy':r.headers.get('Content-Security-Policy')||''}}));
  }
  return changed;
}
self.addEventListener('install',e=>e.waitUntil(update().then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url);
  if(e.request.method!=='GET'||u.origin!==location.origin)return;
  const page=e.request.mode==='navigate'&&(u.pathname==='/'||u.pathname==='/index.html');
  if(!page&&!FILES.includes(u.pathname))return;
  e.respondWith(caches.open(CACHE).then(c=>c.match(page?'/index.html':u.pathname)).then(r=>r||fetch(e.request)));
  if(page)e.waitUntil(update().then(async changed=>{
    if(changed)for(const c of await self.clients.matchAll({type:'window'}))c.postMessage('updated');
  }).catch(()=>{}));
});

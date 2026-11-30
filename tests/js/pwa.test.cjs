const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const source=fs.readFileSync('account_ui/sw.js','utf8');
function worker(fetcher) {
 const events={}, puts=[];
 const offline={offline:true};
 const context={URL,Response,Set,Promise,fetch:fetcher,caches:{open:async()=>({put:async(key,value)=>puts.push(key),match:async()=>offline}),keys:async()=>[],delete:async()=>true},self:{location:{origin:'https://lk.test'},addEventListener:(name,fn)=>events[name]=fn}};
 vm.runInNewContext(source,context);
 return {events,puts,offline};
}
test('installation caches only generic offline page without credentials',async()=>{
 let requested;
 const w=worker(async(url,options)=>{requested={url,options};return {ok:true}});
 let task;w.events.install({waitUntil:p=>task=p});await task;
 assert.equal(requested.url,'/account/assets/pwa.css');assert.equal(requested.options.credentials,'omit');assert.deepEqual(w.puts,['/account/offline','/account/assets/pwa.css']);
});
test('private API, avatar, PDF and POST are never intercepted or cached',()=>{
 const w=worker(()=>{throw Error('must not fetch')});
 for(const [path,method,mode] of [['/api/account/me','GET','cors'],['/api/account/jobs/abc/report','GET','navigate'],['/api/account/profile/avatar','GET','cors'],['/account/assets/account.js','GET','cors'],['/api/account/login','POST','cors'],['/account','POST','navigate'],['/accounting','GET','navigate']]) {
  let intercepted=false;w.events.fetch({request:{url:'https://lk.test'+path,method,mode},respondWith:()=>intercepted=true});assert.equal(intercepted,false,path);
 }
});
test('navigation keeps live response; network failure returns generic offline page, not account HTML',async()=>{
 const live={status:401};const online=worker(async()=>live);let task;
 online.events.fetch({request:{url:'https://lk.test/account',method:'GET',mode:'navigate'},respondWith:p=>task=p});assert.equal(await task,live);assert.deepEqual(online.puts,[]);
 const offline=worker(async()=>{throw Error('offline')});
 offline.events.fetch({request:{url:'https://lk.test/account/login?next=reports',method:'GET',mode:'navigate'},respondWith:p=>task=p});assert.equal(await task,offline.offline);assert.deepEqual(offline.puts,[]);
});

const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {createContext, runInContext} = require('node:vm');

const source = readFileSync(join(__dirname, '../../account_ui/report-download.js'), 'utf8');
const path = '/api/account/jobs/' + 'a'.repeat(32) + '/report';
const origin = 'https://privetek.test';
const bytes = value => new TextEncoder().encode(value);
const flush = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };
function deferred() { let resolve, reject; const promise = new Promise((yes, no) => {resolve=yes; reject=no;}); return {promise, resolve, reject}; }

function response({status=200, type='application/pdf', length=null, chunks=[bytes('%PDF-synthetic')], stalled=null}={}) {
  const stats={reads:0,cancelled:0,released:0};
  const reader={
    read() {
      stats.reads++;
      if (stalled) return stalled.promise;
      return Promise.resolve(chunks.length ? {value:chunks.shift(),done:false} : {done:true});
    },
    cancel() {stats.cancelled++;return Promise.resolve();}, releaseLock() {stats.released++;},
  };
  return {status, stats, headers:{get:name=>({'content-type':type,'content-length':length}[name] ?? null)},
    body:{getReader:()=>reader,cancel:()=>{stats.cancelled++;return Promise.resolve();}}};
}

function harness(fetchImpl, {withDismiss=false}={}) {
  const listeners=new Map(), links=[], downloads=[], objects=[], revoked=[], calls=[], timers=new Map();
  const box={textContent:'',hidden:true,classList:{toggle(){}}};
  const dismiss=withDismiss ? {hidden:true,addEventListener(type,listener){if(type==='click')this.onclick=listener;},click(){this.onclick?.();}} : null;
  let nextTimer=1;
  function emit(type, target, extra={}) {
    const event={type,target,button:0,defaultPrevented:false,preventDefault(){this.defaultPrevented=true;},...extra};
    for (const listener of listeners.get(type)||[]) listener(event);
    return event;
  }
  class Element {
    constructor(tag='a') {this.tagName=tag.toUpperCase();this.attributes=new Map();this.href='';this.hidden=false;this.parentElement=null;
      this.classList={add:()=>{},remove:()=>{}};}
    setAttribute(name,value) {this.attributes.set(name,String(value));}
    getAttribute(name) {return this.attributes.get(name) ?? null;}
    removeAttribute(name) {this.attributes.delete(name);}
    closest() {return this.attributes.has('data-report-download') ? this : this.parentElement?.closest() || null;}
    click() {downloads.push({href:this.href,filename:this.download});emit('click',this);}
    remove() {this.removed=true;}
  }
  class TestURL extends URL {
    static createObjectURL(blob) {const url='blob:synthetic-'+(objects.length+1);objects.push({url,blob});return url;}
    static revokeObjectURL(url) {revoked.push(url);}
  }
  const context=createContext({URL:TestURL,Blob,AbortController,Uint8Array,Error,TypeError,
    location:{origin,href:origin+'/account'},
    document:{getElementById:id=>id==='report-download-message'?box:id==='report-download-dismiss'?dismiss:null,
      querySelectorAll:()=>links,
      createElement:tag=>new Element(tag),body:{append(){}},
      addEventListener:(type,listener)=>{if(!listeners.has(type))listeners.set(type,[]);listeners.get(type).push(listener);}},
    fetch:(url,options)=>{calls.push({url,options});return fetchImpl(url,options);},
    setTimeout:(callback,ms)=>{const id=nextTimer++;timers.set(id,{callback,ms});return id;},
    clearTimeout:id=>timers.delete(id),
  });
  runInContext(source,context,{filename:'report-download.js'});
  const link=(href=origin+path)=>{const element=new Element();element.href=href;element.setAttribute('data-report-download','');links.push(element);return element;};
  const button=(url=origin+path)=>{const element=new Element('button');element.type='button';element.setAttribute('data-report-download','');if(url!==null)element.setAttribute('data-report-url',url);links.push(element);return element;};
  const fireTimers=ms=>{for(const [id,timer] of [...timers])if(timer.ms===ms){timers.delete(id);timer.callback();}};
  return {link,button,emit,calls,downloads,objects,revoked,box,dismiss,timers,fireTimers};
}

test('one bounded request across duplicate links; valid PDF uses one temporary Blob download',async()=>{
  const waiting=deferred();const h=harness(()=>waiting.promise);const first=h.link();const duplicate=h.link();
  const event=h.emit('click',first);h.emit('click',first);h.emit('click',duplicate);
  assert.equal(event.defaultPrevented,true);assert.equal(h.calls.length,1);
  for(const link of [first,duplicate]){assert.equal(link.getAttribute('aria-disabled'),'true');assert.equal(link.getAttribute('aria-busy'),'true');}
  assert.equal(h.calls[0].options.credentials,'same-origin');assert.equal(h.calls[0].options.redirect,'error');
  assert.equal(h.calls[0].options.cache,'no-store');assert.equal(h.calls[0].options.headers.Accept,'application/pdf');
  waiting.resolve(response());await flush();
  assert.equal(h.downloads.length,1);assert.match(h.downloads[0].href,/^blob:/);assert.equal(h.downloads[0].filename,'PriveTek-report.pdf');
  assert.equal(await h.objects[0].blob.text(),'%PDF-synthetic');assert.equal(h.objects[0].blob.type,'application/pdf');
  assert.match(h.box.textContent,/передан браузеру/);assert.doesNotMatch(h.box.textContent,/скачан|сохранён/);
  for(const link of [first,duplicate]){assert.equal(link.getAttribute('aria-disabled'),null);assert.equal(link.getAttribute('aria-busy'),null);}
  assert.equal(h.calls.length,1,'Blob anchor must not re-enter the network handler');
  h.fireTimers(1000);assert.deepEqual(h.revoked,[h.objects[0].url]);assert.equal(h.timers.size,0);
});

test('a keyboard-style click and middle click use same guard and support details PDF',async()=>{
  const waiting=deferred();const h=harness(()=>waiting.promise);const link=h.link(origin+path.replace('/report','/identity/report'));
  h.emit('click',link,{button:0});h.emit('auxclick',link,{button:1});
  assert.equal(h.calls.length,1);waiting.resolve(response());await flush();
  assert.equal(h.downloads[0].filename,'PriveTek-details.pdf');
});

for(const [label,options,pattern] of [
  ['expired session',{status:401},/Сессия завершилась/],
  ['missing report',{status:404},/срок хранения/],
  ['busy service',{status:503},/Не удалось получить PDF/],
  ['rate limited',{status:429},/Слишком много запросов/],
  ['HTML loading page',{type:'text/html',chunks:[bytes('<html>SECRET provider page</html>')]},/пока не вернул PDF/],
  ['wrong PDF signature',{chunks:[bytes('SECRET provider page')]},/не является PDF/],
  ['incomplete PDF',{chunks:[bytes('%PD')]},/неполный PDF/],
  ['declared oversized PDF',{length:String(5*1024*1024+1)},/превышает/],
  ['stream oversized PDF',{chunks:[bytes('%PDF-'),new Uint8Array(5*1024*1024)]},/превышает/],
]) {
  test(`${label} does not create a file or retry`,async()=>{
    const r=response(options);const h=harness(()=>Promise.resolve(r));const link=h.link();h.emit('click',link);await flush();
    assert.equal(h.calls.length,1);assert.equal(h.downloads.length,0);assert.equal(h.objects.length,0);
    assert.match(h.box.textContent,pattern);assert.doesNotMatch(h.box.textContent,/SECRET/);
    assert.equal(link.getAttribute('aria-busy'),null);assert.equal(h.timers.size,0);assert.ok(r.stats.cancelled);
  });
}

test('unknown network errors never expose raw messages and permit only a manual retry',async()=>{
  const h=harness(()=>Promise.reject(new Error('SECRET provider address')));const link=h.link();
  h.emit('click',link);await flush();assert.equal(h.calls.length,1);assert.doesNotMatch(h.box.textContent,/SECRET/);
  assert.match(h.box.textContent,/Проверьте соединение/);h.emit('click',link);await flush();assert.equal(h.calls.length,2);
});

for(const stage of ['headers','body']) {
  test(`30-second timeout bounds waiting for ${stage} without automatic retry`,async()=>{
    const pending=deferred();const r=response({stalled:pending});
    const h=harness(()=>stage==='headers'?pending.promise:Promise.resolve(r));const link=h.link();h.emit('click',link);await flush();
    h.fireTimers(30000);await flush();assert.equal(h.calls[0].options.signal.aborted,true);
    assert.equal(h.calls.length,1);assert.equal(h.downloads.length,0);assert.match(h.box.textContent,/слишком много времени/);
    assert.equal(link.getAttribute('aria-busy'),null);
    pending.resolve(stage==='headers'?response():{done:true});await flush();assert.equal(h.downloads.length,0);
  });
}

test('sign-out aborts in-flight work and ignores late response; a later visit can retry',async()=>{
  const pending=deferred();let first=true;
  const h=harness(()=>{if(first){first=false;return pending.promise;}return Promise.resolve(response());});const link=h.link();
  h.emit('click',link);h.emit('account-signed-out');await flush();assert.equal(h.calls[0].options.signal.aborted,true);
  assert.equal(h.box.textContent,'');assert.equal(link.getAttribute('aria-disabled'),null);
  pending.resolve(response());await flush();assert.equal(h.downloads.length,0);assert.equal(h.box.textContent,'');
  h.emit('click',link);await flush();assert.equal(h.calls.length,2);assert.equal(h.downloads.length,1);
  h.emit('account-signed-out');assert.equal(h.revoked.length,1,'Outstanding Blob URLs are revoked on sign-out');
});

for(const href of ['https://evil.test'+path,origin+path+'?redirect=https://evil.test',origin+path+'#fragment',origin+'/api/account/jobs/invalid/report','javascript:alert(1)']) {
  test(`untrusted report URL is rejected without navigation: ${href}`,async()=>{
    const h=harness(()=>{throw Error('must not fetch');});const event=h.emit('click',h.link(href));await flush();
    assert.equal(event.defaultPrevented,true);assert.equal(h.calls.length,0);assert.equal(h.downloads.length,0);
    assert.match(h.box.textContent,/адрес отчёта/);
  });
}


test('buttons save PDF through an explicit URL and share the guard with legacy anchors',async()=>{
  const pending=deferred();const h=harness(()=>pending.promise);const button=h.button();const anchor=h.link();
  const event=h.emit('click',button);h.emit('click',anchor);h.emit('click',button);
  assert.equal(event.defaultPrevented,true,'A download button cannot submit its surrounding form');
  assert.equal(h.calls.length,1);assert.equal(h.calls[0].url,origin+path);
  assert.equal(button.getAttribute('aria-busy'),'true');assert.equal(anchor.getAttribute('aria-disabled'),'true');
  pending.resolve(response());await flush();assert.equal(h.downloads.length,1);
  assert.equal(button.getAttribute('aria-busy'),null);assert.equal(anchor.getAttribute('aria-disabled'),null);
});

test('explicit data URL has priority over an anchor href',async()=>{
  const h=harness(()=>Promise.resolve(response()));const anchor=h.link('https://evil.test'+path);
  anchor.setAttribute('data-report-url',origin+path.replace('/report','/identity/report'));
  h.emit('click',anchor);await flush();assert.equal(h.calls.length,1);
  assert.equal(h.calls[0].url,origin+path.replace('/report','/identity/report'));
  assert.equal(h.downloads[0].filename,'PriveTek-details.pdf');
});

test('missing, empty or unsafe button data never fetches or falls back to an href',async()=>{
  const h=harness(()=>{throw Error('must not fetch');});
  for(const value of [null,'','https://evil.test'+path,'javascript:alert(1)',origin+path+'?retry=1']){
    const button=h.button(value);button.href=origin+path;
    // Real buttons do not expose an href; only present-but-invalid explicit data must ignore it.
    if(value===null)delete button.href;
    const event=h.emit('click',button);await flush();assert.equal(event.defaultPrevented,true);
    assert.equal(h.calls.length,0);assert.equal(h.downloads.length,0);assert.match(h.box.textContent,/адрес отчёта/);
  }
});


test('completed first click still suppresses native double-click continuation but allows a later manual retry',async()=>{
  const h=harness(()=>Promise.resolve(response()));const button=h.button();
  h.emit('click',button,{detail:1});await flush();assert.equal(h.calls.length,1);assert.equal(h.downloads.length,1);
  const repeated=h.emit('click',button,{detail:2});await flush();
  assert.equal(repeated.defaultPrevented,true);assert.equal(h.calls.length,1);assert.equal(h.downloads.length,1);
  h.emit('click',button,{detail:1});await flush();assert.equal(h.calls.length,2);assert.equal(h.downloads.length,2);
});

test('optional dismiss control hides the download message without sending another request',async()=>{
  const h=harness(()=>Promise.resolve(response()),{withDismiss:true});const button=h.button();
  h.emit('click',button);await flush();assert.equal(h.box.hidden,false);assert.equal(h.dismiss.hidden,false);
  h.dismiss.click();assert.equal(h.box.hidden,true);assert.equal(h.box.textContent,'');assert.equal(h.dismiss.hidden,true);
  assert.equal(h.calls.length,1);assert.equal(h.downloads.length,1);
});

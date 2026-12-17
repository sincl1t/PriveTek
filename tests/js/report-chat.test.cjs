const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

class Element {
  constructor(tag='div', text='') { this.tag=tag; this.children=[]; this._text=text; this.hidden=false; this.value=''; this.attrs={}; this.dataset={}; }
  set textContent(value) { this._text=value; this.children=[]; }
  get textContent() { return this._text+this.children.map(child=>typeof child==='string'?child:child.textContent).join(' '); }
  append(...children) { this.children.push(...children); }
  setAttribute(name,value) { this.attrs[name]=value; }
  focus() {}
}

function apiError(status) { const error=new Error('Synthetic API error');error.status=status;return error; }
const snapshot = revision => ({revision, coverage:{entries:[],counts:{}},findings:[]});
function count(text, needle) { return text.split(needle).length-1; }
function descendants(node, tag) { return [...(node.tag===tag?[node]:[]),...node.children.filter(child=>typeof child!=='string').flatMap(child=>descendants(child,tag))]; }

async function runScenario(job, identity=apiError(404)) {
  const elements=new Map(),timers=[],calls=[],listeners=new Map(),progressStates=[];
  let currentJob=job,currentIdentity=identity;
  const $=id=> { if(!elements.has(id)) elements.set(id,new Element());return elements.get(id); };
  $('dashboard').hidden=false;
  const dispatch=name=>(listeners.get(name)||[]).forEach(fn=>fn());
  const context={ $, AbortController, userEmail:'owner@example.com', document:{addEventListener(name,fn){listeners.set(name,[...(listeners.get(name)||[]),fn]);}},
    textEl:(tag,cls,text)=>new Element(tag,text),message(){},
    clearTimeout(id){const timer=timers.find(item=>item.id===id);if(timer)timer.cancelled=true;},
    setTimeout(callback){const timer={id:timers.length+1,callback,cancelled:false};timers.push(timer);return timer.id;},
    buildReportProgress(state){progressStates.push({...state});return new Element('div','Stage: '+state.status+(state.report_available?' · PDF доступен':''));},
    buildReportOverview(summary){return new Element('section',summary?'Проверки с находками: '+summary.found:'Краткая сводка недоступна');},
    buildFindingNextSteps(item){return new Element('section',item.decision==='not_mine'?'Персональные рекомендации скрыты':item.next_steps?.title||'Сначала проверьте принадлежность');},
    loadJobs:async()=>{},signedOut:()=>{$('dashboard').hidden=true;dispatch('account-signed-out');},openAccountTab(){},openIdentity(){},
    api:async(endpoint,options)=>{
      calls.push(endpoint);
      if(endpoint==='jobs' && options.method==='POST')return {job_id:'a'.repeat(32)};
      let result;
      if(endpoint.endsWith('/status'))result=typeof currentJob==='function'?await currentJob(options):currentJob;
      else if(endpoint.endsWith('/identity'))result=typeof currentIdentity==='function'?await currentIdentity(options):currentIdentity;
      else throw Error('Unexpected API '+endpoint);
      if(result instanceof Error)throw result;
      return result;
    }
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../../account_ui/report-chat.js'),'utf8'),context);
  const click=text=>{const option=$('report-chat-options').children.find(child=>child.textContent===text);assert.ok(option,text);return option.onclick();};
  click('Подготовить проверку');
  $('report-chat-input').value='+12025550123';$('report-chat-form').onsubmit({preventDefault(){}});
  $('report-chat-input').value='control';$('report-chat-form').onsubmit({preventDefault(){}});
  await click('Согласен, проверить мои данные');
  return {elements,$,calls,click,progressStates,dispatch,
    setJob:value=>{currentJob=value;},setIdentity:value=>{currentIdentity=value;},
    pending:()=>timers.filter(timer=>!timer.cancelled).length,
    async next(){const timer=timers.find(item=>!item.cancelled);assert.ok(timer,'Expected a pending poll');timer.cancelled=true;return timer.callback();}
  };
}

test('terminal processing failure is immediate and manual preparation never resubmits', async()=>{
  const state=await runScenario({status:'failed',report_available:false});
  assert.equal(state.pending(),0);
  assert.match(state.$('report-chat-log').textContent,/Не удалось подготовить или сохранить отчёт/);
  assert.equal(state.calls.filter(call=>call==='jobs').length,1);
  assert.equal(state.$('report-chat-form').hidden,true);
  state.click('Подготовить новую проверку');
  assert.equal(state.calls.filter(call=>call==='jobs').length,1);
});

test('uncertain mail exposes stored PDF through guarded downloader without claiming delivery', async()=>{
  const state=await runScenario({status:'delivery_unknown',report_available:true});
  assert.equal(state.pending(),0);
  assert.match(state.$('report-chat-log').textContent,/Результат отправки письма не подтверждён/);
  const buttons=descendants(state.$('report-chat-log'),'button');
  assert.equal(buttons[0].type,'button');
  assert.equal(buttons[0].dataset.reportUrl,'/api/account/jobs/'+'a'.repeat(32)+'/report');
  assert.equal(buttons[0].attrs['data-report-download'],'');
  assert.equal(descendants(state.$('report-chat-log'),'a').length,0);
});

test('provider acceptance without identity retains an honest message', async()=>{
  const state=await runScenario({status:'provider_accepted',report_available:false});
  assert.equal(state.pending(),0);
  assert.match(state.$('report-chat-log').textContent,/получение адресатом не подтверждено/);
});

test('progress follows actual stages and stored result does not stop mail-status polling', async()=>{
  const state=await runScenario({status:'accepted',report_available:false});
  for(const status of ['searching','generating_report']) {state.setJob({status,report_available:false});await state.next();}
  state.setJob({status:'sending',report_available:true});state.setIdentity(snapshot(1));await state.next();
  assert.equal(state.pending(),1,'Mail is not terminal merely because PDF/identity is ready');
  assert.equal(count(state.$('report-chat-log').textContent,'Разбор проверки готов'),1);
  const pdfButton=descendants(state.$('report-chat-log'),'button')[0];
  assert.equal(pdfButton.type,'button');
  assert.equal(pdfButton.attrs['data-report-download'],'');
  assert.equal(pdfButton.dataset.reportUrl,'/api/account/jobs/'+'a'.repeat(32)+'/report');
  assert.equal(pdfButton.href,undefined);
  await state.next();
  assert.equal(count(state.$('report-chat-log').textContent,'Разбор проверки готов'),1,'Polling must not append duplicate summaries');
  state.setJob({status:'provider_accepted',report_available:true});await state.next();
  assert.equal(state.pending(),0);
  assert.deepEqual(state.progressStates.map(row=>row.status),['accepted','searching','generating_report','sending','provider_accepted'],'Repeated statuses must not restart the animation');
  assert.equal(count(state.$('report-chat-log').textContent,'Ход проверки'),1,'One persistent stage bubble');
  assert.equal(count(state.$('report-chat-log').textContent,'Разбор проверки готов'),1);
  assert.doesNotMatch(state.$('report-chat-log').textContent,/письмо доставлено/i);
  state.setIdentity(snapshot(2));await state.click('Обновить разбор после отметок');
  assert.equal(count(state.$('report-chat-log').textContent,'Разбор проверки готов'),2,'Manual refresh may show a new identity revision');
  assert.equal(state.calls.filter(call=>call==='jobs').length,1);
});

test('temporary status failures retry within a bound and do not report processing failure', async()=>{
  const state=await runScenario(apiError(503));
  assert.equal(state.pending(),1);
  assert.match(state.$('report-chat-log').textContent,/Пока не удалось обновить статус/);
  assert.doesNotMatch(state.$('report-chat-log').textContent,/Не удалось подготовить или сохранить/);
  state.setJob({status:'searching',report_available:false});await state.next();
  assert.equal(state.pending(),1);
  assert.equal(state.progressStates.at(-1).status,'searching');
});

test('waiting is bounded and a manual status refresh never creates another order', async()=>{
  const state=await runScenario({status:'searching',report_available:false});
  for(let i=0;i<39;i++)await state.next();
  assert.equal(state.pending(),0);
  assert.match(state.$('report-chat-log').textContent,/Обновление статуса приостановлено/);
  assert.equal(state.calls.filter(call=>call.endsWith('/status')).length,40);
  await state.click('Обновить статус');
  assert.equal(state.pending(),1);
  assert.equal(state.calls.filter(call=>call==='jobs').length,1);
});

test('logout cancels polling and ignores a pending status response', async()=>{
  const state=await runScenario({status:'searching',report_available:false});
  let resolve,signal;state.setJob(options=>new Promise(done=>{resolve=done;signal=options.signal;}));
  const pending=state.next();
  state.dispatch('account-signed-out');
  assert.equal(signal.aborted,true);
  resolve({status:'provider_accepted',report_available:true});await pending;
  assert.equal(state.pending(),0);
  assert.doesNotMatch(state.$('report-chat-log').textContent,/provider_accepted|Разбор проверки готов/);
  assert.equal(state.calls.filter(call=>call==='jobs').length,1);
});

test('manual reset cancels polling and old responses cannot affect the new dialog', async()=>{
  const state=await runScenario({status:'searching',report_available:false});
  let resolve,signal;state.setJob(options=>new Promise(done=>{resolve=done;signal=options.signal;}));
  const pending=state.next();
  state.$('report-chat-restart').onclick();
  assert.equal(signal.aborted,true);
  resolve({status:'failed',report_available:false});await pending;
  assert.equal(state.pending(),0);
  assert.doesNotMatch(state.$('report-chat-log').textContent,/Не удалось подготовить или сохранить/);
});


test('a stalled status read is aborted and remains a bounded read-only retry', async()=>{
  const state=await runScenario({status:'searching',report_available:false});
  let signal;
  state.setJob(options=>new Promise((resolve,reject)=>{
    signal=options.signal;
    signal.addEventListener('abort',()=>{const error=new Error('Timed out');error.name='AbortError';reject(error);});
  }));
  const pending=state.next();
  await state.next(); // Fifteen-second request deadline, without real sleeping.
  await pending;
  assert.equal(signal.aborted,true);
  assert.match(state.$('report-chat-log').textContent,/Пока не удалось обновить статус/);
  assert.equal(state.pending(),1);
  assert.equal(state.calls.filter(call=>call==='jobs').length,1);
});

test('search pauses on lost status and resumes without replacing an unchanged stage', async()=>{
  const state=await runScenario({status:'searching'});
  const body=state.$('report-chat-log').children.at(-1).children[2];
  const initial=body.children[0];
  state.setJob(apiError(503));await state.next();
  assert.equal(body.dataset.paused,'true');
  state.setJob({status:'searching'});await state.next();
  assert.equal(body.dataset.paused,'false');
  assert.equal(body.children[0],initial);
  state.setJob(apiError(404));await state.next();
  assert.equal(body.dataset.paused,'true');
  assert.equal(state.pending(),0);
});

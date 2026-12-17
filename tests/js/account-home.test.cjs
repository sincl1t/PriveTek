const test=require('node:test');const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');const {join}=require('node:path');const {createContext,runInContext}=require('node:vm');
class Element{constructor(tag){this.tag=tag;this.children=[];this.dataset={};this.classList={add:name=>{this.className+=" "+name;}};this.style={setProperty:(name,value)=>{this.style[name]=value;}};this.attrs={};}set textContent(t){this.children=t?[String(t)]:[];}get textContent(){return this.children.map(c=>typeof c==='string'?c:c.textContent).join(' ');}append(...c){this.children.push(...c);}setAttribute(k,v){this.attrs[k]=v;}}
const context=createContext({document:{createElement:tag=>new Element(tag)}});
for(const name of ['report-ui.js','account-home.js'])runInContext(readFileSync(join(__dirname,'../../account_ui',name),'utf8'),context);
function build(state){const calls=[];context.state=state;context.actions={choose:mode=>calls.push(['choose',mode]),identity:(...args)=>calls.push(['identity',...args]),coverage:id=>calls.push(['coverage',id]),security:()=>calls.push(['security']),reports:()=>calls.push(['reports']),retry:()=>calls.push(['retry'])};return {root:runInContext('buildAccountHome(state,actions)',context),calls};}
function nodes(root,tag){return [root,...root.children.filter(x=>typeof x!=='string').flatMap(c=>nodes(c,tag))].filter(x=>x.tag===tag);}
const job={id:'a'.repeat(32),status:'provider_accepted',created_at:'2026-11-29T10:00:00Z',identity_available:true,report_available:true,summary:{found:2,possible:1,not_found:4,unavailable:1,uncertain:0,disabled:1,skipped:0,total:9,omitted:0}};
test('overview shows actual saved counts and uses only the guarded PDF download button',()=>{
 const s=build({state:'ready',job,quickAvailable:true});assert.match(s.root.textContent,/Проверки с находками 2/);assert.doesNotMatch(s.root.textContent,/Письмо доставлено|Риск устранён/);
 const buttons=nodes(s.root,'button');const pdf=buttons.find(b=>b.textContent==='Скачать PDF ↓');assert.equal(pdf.dataset.reportUrl,'/api/account/jobs/'+job.id+'/report');assert.equal(pdf.attrs['data-report-download'],'');assert.equal(pdf.href,undefined);
 buttons.find(b=>b.textContent==='Разобрать находки →').onclick();assert.deepEqual(s.calls,[['identity',job.id]]);
 buttons[0].onclick();assert.deepEqual(s.calls.at(-1),['choose','full']);assert.equal(nodes(s.root,'a')[0].href,'/demo');
});
test('empty, loading and failed history never imply a completed zero-findings search',()=>{
 for(const state of ['loading','ready','error']){const s=build({state,job:null,quickAvailable:false});assert.doesNotMatch(s.root.textContent,/Проверки с находками 0|Скачать PDF|PDF готов/);assert.equal(nodes(s.root,'button')[1].disabled,true);assert.deepEqual(s.calls,[]);if(state==='error'){nodes(s.root,'button').find(b=>b.textContent==='Обновить историю').onclick();assert.deepEqual(s.calls,[['retry']]);}}
});
test('expired and pending reports keep availability separate from processing status',()=>{
 const expired=build({state:'ready',job:{...job,report_available:false,identity_available:false},quickAvailable:true});assert.match(expired.root.textContent,/PDF сейчас недоступен/);assert.equal(nodes(expired.root,'button').some(b=>b.dataset.reportUrl),false);
 const pending=build({state:'ready',job:{...job,status:'sending'},quickAvailable:true});assert.match(pending.root.textContent,/ещё обрабатывается/);assert.equal(nodes(pending.root,'button').filter(b=>b.dataset.reportUrl).length,1);
 const invalid=build({state:'ready',job:{...job,id:'../../bad'},quickAvailable:true});assert.equal(nodes(invalid.root,'button').some(b=>b.dataset.reportUrl),false);
});

function fixture() {
  const advice = completed => ({title:'Проверьте данные',actions:[{completed}]});
  return {
    identifiers:[
      {id:'mail',kind:'email',title:'a***@example.org'},
      {id:'tel',kind:'phone',title:'+*******0000'},
      {id:'nick',kind:'username',title:'blue'},
      {id:'extra',kind:'username',title:'azure'}
    ],
    findings:[
      {id:'first',identifier_id:'nick',kind:'username',source:'GitHub',decision:'mine',next_steps:advice(true)},
      {id:'second',identifier_id:'mail',kind:'breach',source:'LeakCheck',decision:'unreviewed',next_steps:advice(false)},
      {id:'third',identifier_id:'extra',kind:'username',source:'GitLab',decision:'not_mine',evidence:'indirect_signal',next_steps:advice(false)}
    ],
    check_summary:{...job.summary}
  };
}

test('score shows progress, discounts incomplete coverage and reflects security changes',()=>{
  const snapshot = fixture();
  const index = mfa => context.securityIndex(snapshot,mfa);
  assert.equal(index(false).score,27); // 70 * 1/2 * 7/9, excluding "not mine".
  assert.equal(index(true).score,57);
  assert.equal(index(true).tasks,2);
  assert.equal(index(undefined).score,null);
  snapshot.findings[1].next_steps.actions[0].completed = true;
  assert.equal(index(true).score,84);
  const {root} = build({state:'ready',job,snapshot,mfa:true});
  assert.equal(nodes(root,'div').find(el=>el.className==='pulse-ring').style['--score'],'84%');
  assert.match(root.textContent,/Выполнено шагов: 2 из 2/);
  assert.match(root.textContent,/Получено ответов: 7 из 9/);
  assert.match(root.textContent,/Вход · 30 из 30/);
});

test('missing, omitted and inconclusive results cannot yield a reassuring score',()=>{
  const snapshot = fixture();
  const score = () => context.securityIndex(snapshot,true)?.score;
  snapshot.omitted = 1;
  assert.equal(score(),null);
  snapshot.omitted = 0;
  snapshot.findings = [];
  assert.equal(score(),null);
  Object.assign(snapshot.check_summary,{found:0,possible:0,not_found:0,total:2});
  assert.equal(score(),null);
  Object.assign(snapshot.check_summary,{not_found:2,total:4});
  assert.equal(score(),65);
  Object.assign(snapshot.check_summary,{disabled:0,unavailable:0,total:2});
  assert.equal(score(),100);
  snapshot.check_summary.total = 1;
  assert.equal(score(),undefined);
  assert.equal(context.securityIndex(null,false),null);
});

test('map filters by identifier, keeps alternative handles and deep-links to the right card',()=>{
  const snapshot = fixture();
  const {root,calls} = build({state:'ready',job,snapshot,mfa:false});
  const button = regex=>nodes(root,'button').find(el=>regex.test(el.textContent));
  assert.equal(button(/Почта/).attrs['aria-pressed'],'true');
  button(/Телефон/).onclick();
  assert.match(root.textContent,/нет связанных карточек/);
  assert.doesNotMatch(root.textContent,/GitHub/);
  button(/Никнеймы/).onclick();
  assert.equal(button(/Почта/).attrs['aria-pressed'],'false');
  assert.match(root.textContent,/blue.*GitHub.*azure.*GitLab.*Косвенный признак.*Не моё/);
  button(/GitLab/).onclick();
  button(/Проверьте данные/).onclick();
  button(/Что проверено/).onclick();
  button(/Подключить двухфакторную/).onclick();
  assert.deepEqual(calls,[['identity',job.id,'third'],['identity',job.id,'second'],['coverage',job.id],['security']]);
  const restored = build({state:'ready',job,snapshot,mfa:true,group:'username'});
  assert.match(restored.root.textContent,/azure/);
});

test('example is separate from real data and loading errors offer a retry',()=>{
  const empty = build({state:'ready',job:null,mfa:true});
  assert.match(empty.root.textContent,/на вымышленных данных/);
  nodes(empty.root,'button').find(el=>el.textContent.includes('Никнеймы')).onclick();
  assert.match(empty.root.textContent,/Пример профиля/);
  assert.deepEqual(empty.calls,[]);
  const failed = build({state:'ready',job,snapshotError:true,mfa:true});
  assert.doesNotMatch(failed.root.textContent,/на вымышленных данных|Выполнено шагов/);
  nodes(failed.root,'button').find(el=>el.textContent==='Обновить историю').onclick();
  assert.deepEqual(failed.calls,[['retry']]);
});

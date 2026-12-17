const test=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const {createContext,runInContext}=require('node:vm');
class Element {
  constructor(tag){this.tag=tag;this.children=[];this.dataset={};this.attrs={};}
  set textContent(value){this.children=value?[String(value)]:[];}
  get textContent(){return this.children.map(c=>typeof c==='string'?c:c.textContent).join(' ');}
  append(...items){this.children.push(...items);}
  setAttribute(key,value){this.attrs[key]=value;}
}
const ctx=createContext({document:{createElement:tag=>new Element(tag)}});
runInContext(readFileSync(join(__dirname,'../../account_ui/report-ui.js'),'utf8'),ctx);
function progress(job){ctx.job=job;return runInContext('buildReportProgress(job)',ctx);}
function overview(summary, options={}){ctx.summary=summary;ctx.options=options;return runInContext('buildReportOverview(summary,options)',ctx);}
function disclosure(job, expanded){ctx.job=job;ctx.expanded=expanded;return runInContext('buildReportDetails(job,expanded)',ctx);}
function advice(item){ctx.item=item;return runInContext('buildFindingNextSteps(item)',ctx);}
test('actual processing states do not claim that an email arrived',()=>{
  for(const status of ['accepted','searching','generating_report','sending','provider_accepted','delivery_unknown','failed','unknown']){
    const block=progress({status,report_available:false});
    assert.doesNotMatch(block.textContent,/Письмо доставлено|Письмо получено|\d+%/);
    assert.equal(block.children[1].children.length,4);
    const scan=block.children[0].children.find(node=>node.className==='search-scan');
    if(['accepted','searching','generating_report','sending'].includes(status)){
      assert.equal(scan.attrs['data-phase'],status);
      assert.equal(scan.attrs['aria-hidden'],'true');
    } else assert.equal(scan,undefined);
    if(status==='provider_accepted')assert.match(block.textContent,/не подтверждает получение/);
    if(status==='failed')assert.match(block.textContent,/Не удалось завершить/);
    if(status==='unknown'){assert.match(block.textContent,/Нет данных/);assert.doesNotMatch(block.textContent,/Ещё не отправлено/);}
  }
});
test('PDF availability is independent of mail state',()=>{
  assert.match(progress({status:'sending',report_available:true}).textContent,/PDF доступен в кабинете/);
  assert.match(progress({status:'delivery_unknown',report_available:true}).textContent,/PDF доступен в кабинете/);
  const expired=progress({status:'provider_accepted',report_available:false});
  assert.match(expired.textContent,/PDF сейчас недоступен/);
  assert.doesNotMatch(expired.textContent,/PDF доступен в кабинете/);
});
test('history summary is numeric, safe and distinguishes unavailable from not found',()=>{
  const block=overview({found:3,possible:1,not_found:7,unavailable:4,uncertain:1,skipped:1,disabled:1,total:19,omitted:1});
  assert.match(block.textContent,/Проверки с находками 3/);
  assert.match(block.textContent,/Возможные совпадения 1/);
  assert.match(block.textContent,/Недоступные проверки 4/);
  assert.match(block.textContent,/Без находок: 7/);
  assert.match(block.textContent,/Неопределённые ответы: 1/);
  assert.match(block.textContent,/Пропущено: 1 · Отключено: 1/);
  assert.match(block.textContent,/Проверок вне сохранённой сводки: 1/);
  assert.match(block.textContent,/не доказывает владельца/);
  assert.doesNotMatch(overview(null).textContent,/Проверки с находками 0/);
  assert.match(overview(null).textContent,/недоступна/);
  assert.doesNotMatch(overview({found:'<script>',possible:-1}).textContent,/<script>|-1/);
});
test('compact history retains key counts and discloses omitted results without a long audit trail',()=>{
  const summary={found:3,possible:1,not_found:7,unavailable:4,uncertain:2,skipped:1,disabled:1,total:19,omitted:0};
  const compact=overview(summary,{compact:true});
  assert.equal(compact.children[0].children.length,3);
  assert.match(compact.textContent,/Проверки с находками 3/);
  assert.doesNotMatch(compact.textContent,/Без находок:|Неопределённые ответы:/);
  assert.match(overview({...summary,total:21,omitted:2},{compact:true}).textContent,/Частичная сводка/);
  assert.match(overview(null,{compact:true}).textContent,/сводка.*недоступна/);
});
test('missing or contradictory numbers never turn into a zero-findings claim',()=>{
  const valid={found:1,possible:0,not_found:0,unavailable:0,uncertain:0,skipped:0,disabled:0,total:1,omitted:0};
  for(const bad of [{},{found:0},{...valid,total:2},{...valid,possible:undefined},{...valid,omitted:-1}]){
    assert.match(overview(bad).textContent,/сводка.*недоступна/);
    assert.doesNotMatch(overview(bad).textContent,/Проверки с находками 0/);
  }
});
test('completed history is collapsed while active work is expanded; a user choice wins over refresh defaults',()=>{
  const done=disclosure({status:'provider_accepted',report_available:true});
  assert.equal(done.tag,'details');assert.equal(done.open,false);
  assert.equal(done.children[0].tag,'summary');
  assert.match(done.children[0].textContent,/Подробнее о проверке/);
  assert.equal(disclosure({status:'searching'},undefined).open,true);
  assert.equal(disclosure({status:'searching'},false).open,false);
  assert.equal(disclosure({status:'provider_accepted'},true).open,true);
  assert.match(done.textContent,/Ранее созданный исходный PDF сохраняет прежнее оформление/);
});
test('per-finding steps stay text, and excluded findings cannot display personal instructions',()=>{
  const item={decision:'unreviewed',next_steps:{title:'Проверьте профиль',text:'Совпадение не доказывает владельца.',steps:['Откройте профиль.','<script>source()</script>',{}]}};
  const block=advice(item);
  assert.equal(block.tag,'section');assert.match(block.textContent,/Проверьте профиль/);
  assert.equal(block.children.at(-1).tag,'ul');assert.equal(block.children.at(-1).children.length,2);
  assert.ok(block.children.at(-1).children.every(child=>child.tag==='li'));
  const excluded=advice({...item,decision:'not_mine'});
  assert.match(excluded.textContent,/Персональные рекомендации скрыты/);
  assert.doesNotMatch(excluded.textContent,/Откройте профиль|source/);
  assert.match(advice({}).textContent,/Сначала проверьте принадлежность/);
});
test('checklist displays user progress and sends only the selected action',()=>{
  const calls=[];ctx.item={decision:'mine',next_steps:{title:'Защитите профиль',steps:['Проверьте доступ'],actions:[{id:'a'.repeat(24),label:'Проверьте доступ',completed:true},{id:'b'.repeat(24),label:'Смените настройки',completed:false}]}};
  ctx.options={onToggle:(...args)=>calls.push(args),busy:false};
  const block=runInContext('buildFindingNextSteps(item,options)',ctx);
  assert.match(block.textContent,/Выполнено 1 из 2 · отмечено вами/);
  assert.match(block.textContent,/не подтверждают устранение риска/);
  const input=block.children[2].children[0].children[0].children[0];
  assert.equal(input.type,'checkbox');assert.equal(input.checked,true);assert.equal(input.disabled,false);
  input.checked=false;input.onchange();assert.deepEqual(calls,[['a'.repeat(24),false]]);
  ctx.options.busy=true;const frozen=runInContext('buildFindingNextSteps(item,options)',ctx);
  assert.equal(frozen.children[2].children[0].children[0].children[0].disabled,true);
  ctx.item.decision='not_mine';assert.doesNotMatch(runInContext('buildFindingNextSteps(item,options)',ctx).textContent,/Выполнено/);
});

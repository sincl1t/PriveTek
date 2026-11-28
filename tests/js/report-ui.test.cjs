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
function overview(summary){ctx.summary=summary;return runInContext('buildReportOverview(summary)',ctx);}
test('actual processing states do not claim that an email arrived',()=>{
  for(const status of ['accepted','searching','generating_report','sending','provider_accepted','delivery_unknown','failed','unknown']){
    const block=progress({status,report_available:false});
    assert.doesNotMatch(block.textContent,/Письмо доставлено|Письмо получено|\d+%/);
    assert.equal(block.children[1].children.length,4);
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
  assert.match(block.textContent,/С находками 3/);
  assert.match(block.textContent,/Возможные совпадения 1/);
  assert.match(block.textContent,/Недоступные проверки 4/);
  assert.match(block.textContent,/Без находок: 7/);
  assert.match(block.textContent,/Проверок вне сохранённой сводки: 1/);
  assert.match(block.textContent,/не доказывает владельца/);
  assert.doesNotMatch(overview(null).textContent,/С находками 0/);
  assert.match(overview(null).textContent,/недоступна/);
  assert.doesNotMatch(overview({found:'<script>',possible:-1}).textContent,/<script>|-1/);
});

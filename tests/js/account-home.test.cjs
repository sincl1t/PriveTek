const test=require('node:test');const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');const {join}=require('node:path');const {createContext,runInContext}=require('node:vm');
class Element{constructor(tag){this.tag=tag;this.children=[];this.dataset={};this.attrs={};}set textContent(t){this.children=t?[String(t)]:[];}get textContent(){return this.children.map(c=>typeof c==='string'?c:c.textContent).join(' ');}append(...c){this.children.push(...c);}setAttribute(k,v){this.attrs[k]=v;}}
const context=createContext({document:{createElement:tag=>new Element(tag)}});
for(const name of ['report-ui.js','account-home.js'])runInContext(readFileSync(join(__dirname,'../../account_ui',name),'utf8'),context);
function build(state){const calls=[];context.state=state;context.actions={choose:mode=>calls.push(['choose',mode]),identity:id=>calls.push(['identity',id]),reports:()=>calls.push(['reports']),retry:()=>calls.push(['retry'])};return {root:runInContext('buildAccountHome(state,actions)',context),calls};}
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

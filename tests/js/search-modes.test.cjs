const test=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const {createContext,runInContext}=require('node:vm');
function setup(){
 const nodes=new Map();let focused='',tab='';const listeners={};
 const get=id=>{if(!nodes.has(id))nodes.set(id,{id,hidden:false,disabled:false,value:'draft-preserved',dataset:{},attrs:{},setAttribute(k,v){this.attrs[k]=v;},focus(){focused=id;},scrollIntoView(){}});return nodes.get(id);};
 const quick=get('quick-button');quick.dataset.searchMode='quick';const full=get('full-button');full.dataset.searchMode='full';
 const context=createContext({document:{getElementById:get,querySelectorAll:()=>[quick,full],addEventListener:(n,f)=>{listeners[n]=f;}},openAccountTab:name=>{tab=name;},fetch(){throw new Error('Choosing a mode must not send a request');}});
 runInContext(readFileSync(join(__dirname,'../../account_ui/search-modes.js'),'utf8'),context);
 return {get,quick,full,event:(name,detail)=>listeners[name]({detail}),focused:()=>focused,tab:()=>tab};
}
test('no request starts before a mode is selected; each mode displays separately',()=>{
 const s=setup();s.event('account-ready',{profile_search_enabled:true});
 assert.equal(s.get('search-mode-full').hidden,true);assert.equal(s.get('search-mode-quick').hidden,true);
 s.quick.onclick();assert.equal(s.get('search-mode-quick').hidden,false);assert.equal(s.get('search-mode-full').hidden,true);assert.equal(s.quick.attrs['aria-pressed'],'true');
 s.full.onclick();assert.equal(s.get('search-mode-quick').hidden,true);assert.equal(s.get('search-mode-full').hidden,false);assert.equal(s.focused(),'full-mode-title');
 assert.equal(s.get('search-mode-full').value,'draft-preserved');
});
test('disabled quick search is not offered; full report remains available',()=>{
 const s=setup();s.event('account-ready',{profile_search_enabled:false});assert.equal(s.quick.disabled,true);
 s.quick.onclick();assert.equal(s.get('search-mode-quick').hidden,true);
 s.full.onclick();assert.equal(s.get('search-mode-full').hidden,false);
});
test('new-check navigation chooses no mode and logout clears selection',()=>{
 const s=setup();s.event('account-ready',{profile_search_enabled:true});s.full.onclick();
 s.event('account-select-search-mode',{mode:''});assert.equal(s.tab(),'chat');assert.equal(s.get('search-mode-full').hidden,true);assert.equal(s.focused(),'search-mode-title');
 s.event('account-select-search-mode',{mode:'full'});assert.equal(s.get('search-mode-full').hidden,false);
 s.event('account-signed-out');assert.equal(s.get('search-mode-full').hidden,true);assert.equal(s.quick.disabled,true);
});

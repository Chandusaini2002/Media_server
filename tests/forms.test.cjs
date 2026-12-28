// Execute the application's submit handler with browser-like named-property collisions.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync('static/app.js','utf8');
const handlerSource=source.slice(source.indexOf("document.addEventListener('submit'"),source.indexOf("window.addEventListener('popstate'"));
let handler,calls=[],asked=[];
class Fields extends Map{constructor(form){super(Object.entries(form.fields||{}));}append(k,v){this.set(k,v);}}
const context={document:{addEventListener(type,fn){handler=fn;}},FormData:Fields,URL,URLSearchParams,location:{href:'http://localhost/media/example/'},navigate:async(...args)=>calls.push(args),toast:()=>{},askPassword:async action=>{asked.push(action);return 'test-password';}};
vm.createContext(context);vm.runInContext(handlerSource,context);
function form(action,method,fields={}){return {action:{toString:()=> '[object RadioNodeList]'},method:{},fields,hasAttribute:()=>false,getAttribute:key=>({action,method})[key]||null};}
async function submit(f,button){await handler({target:f,submitter:button,preventDefault(){}});}
(async()=>{
 await submit(form('/media/example/action/','post'),{name:'action',value:'publish'});
 assert.equal(calls[0][0],'http://localhost/media/example/action/');assert.equal(calls[0][2].method,'POST');assert.equal(calls[0][2].body.get('action'),'publish');
 await submit(form('/media/example/action/','post'),{name:'action',value:'trash'});
 assert.deepEqual(asked,['trash']);assert.equal(calls[1][2].body.get('password'),'test-password');
 context.askPassword=async()=>null;await submit(form('/media/example/action/','post'),{name:'action',value:'delete'});assert.equal(calls.length,2);
 await submit(form('/library/','get',{q:'m'}));assert.equal(calls[2][0],'http://localhost/library/?q=m');
 console.log('PASS: named action collisions, POST submitter, password confirmation/cancel, and owner search URL.');
})().catch(e=>{console.error(e);process.exitCode=1;});

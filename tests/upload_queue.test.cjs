// Exercise the actual scheduler/upload functions with mocked network and UI.
const fs=require('node:fs'), vm=require('node:vm'), crypto=require('node:crypto'), assert=require('node:assert/strict');
const source=fs.readFileSync('static/app.js','utf8');
const scheduler=source.slice(source.indexOf('function pump(){'),source.indexOf('\ninit();'));
(async()=>{
 let active=0,max=0,finished=0;
 const context={console,setTimeout,Promise,renderUploads(){},activeUploads:0,uploadJobs:[],async api(url,data){
   await new Promise(r=>setTimeout(r,1));
   if(url.endsWith('/start/')){active++;max=Math.max(max,active);return {id:crypto.randomUUID(),chunk_size:4};}
   if(url.includes('/chunk/'))return {offset:Number(new URL('http://x'+url).searchParams.get('offset'))+data.size};
   if(url.includes('/finish/')){active--;finished++;return {id:String(finished),status:'ready',public:Boolean(data&&data.public)};}
   if(url.includes('/cancel/')){active--;return {};}
 }};
 for(let i=0;i<1000;i++)context.uploadJobs.push({file:new Blob(['1234567890']),kind:'photo',folder:'',public:true,state:'waiting',cancelled:false});
 vm.createContext(context);vm.runInContext(scheduler,context);vm.runInContext('pump()',context);
 while(finished<1000)await new Promise(r=>setTimeout(r,10));
 assert.equal(max,2);assert.equal(finished,1000);assert(context.uploadJobs.every(j=>j.state==='done'));
 console.log('PASS: 1000 selected files finish with at most 2 simultaneous uploads.');
 // A failing file releases its slot and the other queued files still complete.
 context.uploadJobs=[{file:new Blob(['x']),kind:'video',state:'waiting',cancelled:false},{file:new Blob(['x']),kind:'video',state:'waiting',cancelled:false}];
 let attempts=0;const goodApi=context.api;context.api=async(url,data)=>{if(url.endsWith('/start/')&&attempts++===0)throw new Error('Invalid file');return goodApi(url,data);};
 vm.runInContext('pump()',context);
 while(context.uploadJobs.some(j=>['waiting','uploading'].includes(j.state)))await new Promise(r=>setTimeout(r,10));
 assert.equal(context.uploadJobs[0].state,'failed');assert.equal(context.uploadJobs[1].state,'done');
 console.log('PASS: one failed file does not stop the upload queue.');
})().catch(e=>{console.error(e);process.exitCode=1;});

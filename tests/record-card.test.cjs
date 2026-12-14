const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
function setup(supported=true){
 const handlers={},events={},status={},button={dataset:{prompt:'Tap',error:'Try again'},addEventListener:(n,f)=>handlers[n]=f};
 let reader,submitted=0;
 const form={elements:{card:{value:''}},querySelector:s=>s==='button'?button:status,requestSubmit:()=>submitted++};
 class Reader{constructor(){reader=this;}async scan(){}}
 vm.runInNewContext(fs.readFileSync('app/static/record-card.js','utf8'),{document:{querySelector:()=>form,addEventListener:(n,f)=>events[n]=f},window:{NDEFReader:supported?Reader:undefined},isSecureContext:true,AbortController,Uint8Array,btoa:s=>Buffer.from(s,'binary').toString('base64'),setTimeout:()=>1,clearTimeout:()=>{},addEventListener:(n,f)=>events[n]=f});
 return {button,status,form,events,click:()=>handlers.click(),reader:()=>reader,submitted:()=>submitted};
}
test('unsupported browser hides NFC action',()=>{assert.equal(setup(false).button.hidden,true);});
test('single card submits for review once and stops reading',async()=>{
 const p=setup();await p.click();assert.equal(p.button.disabled,true);
 const event={message:{records:[{recordType:'mime',mediaType:'application/vnd.oakgate.card',data:new DataView(new ArrayBuffer(150))}]}};
 p.reader().onreading(event);p.reader().onreading(event);
 assert.equal(p.submitted(),1);assert.ok(p.form.elements.card.value);
});
test('invalid record and reading error allow retry without submission',async()=>{
 const p=setup();await p.click();p.reader().onreading({message:{records:[]}});
 assert.equal(p.submitted(),0);assert.equal(p.button.disabled,false);
 await p.click();p.reader().onreadingerror();assert.equal(p.submitted(),0);assert.equal(p.button.disabled,false);
});
test('leaving page ignores late read events',async()=>{
 const p=setup();await p.click();p.events.pagehide();p.reader().onreading({message:{records:[]}});
 assert.equal(p.submitted(),0);assert.equal(p.button.disabled,false);
});

function android(){
 let now=1000;
 const events={},messages=[],handlers={},status={};
 const button={dataset:{android:'Share with Android',prompt:'Tap',error:'Retry'},
   addEventListener:(name,fn)=>handlers[name]=fn};
 let submitted=0;
 const form={elements:{card:{value:''}},querySelector:s=>s==='button'?button:status,
   requestSubmit:()=>submitted++};
 const document={querySelector:()=>form,addEventListener:(name,fn)=>events[name]=fn};
 const window={};window.top=window;
 const location={origin:'https://oakgate.safebox.dev',pathname:'/account/record-shares/example'};
 const context=vm.createContext({Date:{now:()=>now},document,window,location,isSecureContext:true,crypto,atob,btoa,
   addEventListener:(name,fn)=>(events[name]??=[]).push(fn),setTimeout:()=>1,clearTimeout(){}});
 for(const script of ['wallet-nfc','record-card']){
   vm.runInContext(fs.readFileSync('app/static/'+script+'.js','utf8'),context);
 }
 const port={postMessage:m=>messages.push(m),close(){}};
 events.message[0]({origin:'android-app://oakgate.safebox.dev',ports:[port],data:''});
 assert.equal(messages[0],'wallet_probe');
 assert.equal(button.hidden,true);
 port.onmessage({data:'oakgate-wallet-v3'});
 assert.equal(button.textContent,'Share with Android');
 handlers.click();
 const [purpose,id]=messages[1].split(':');
 assert.equal(purpose,'read_record');
 assert.equal(location.href,'intent://scan/'+id+'#Intent;scheme=oakgatereader;package=dev.safebox.oakgate.pilot.live;end');
 const reply=(value,token=id)=>port.onmessage({data:token+':'+value});
 return {events,document,form,button,reply,advance:ms=>now+=ms,submitted:()=>submitted};
}
test('Android record tap waits for visible review and submits once',()=>{
 const a=android(),payload=Buffer.alloc(140,3).toString('base64');
 a.document.hidden=true;a.events.visibilitychange();
 a.reply('card_read:'+payload,'other');
 a.reply('card_read:'+payload);
 assert.equal(a.submitted(),0);
 a.document.hidden=false;a.events.visibilitychange();
 a.reply('card_read:'+payload);
 assert.equal(a.submitted(),1);
 assert.equal(a.form.elements.card.value,payload);
});
test('no record submission after page exit, invalid result or cancellation',()=>{
 for(const result of ['cancelled','card_read:AA==','exit']){
   const a=android();
   if(result==='exit')a.events.pagehide.forEach(fn=>fn());
   a.reply(result==='exit'?'card_read:'+Buffer.alloc(120).toString('base64'):result);
   assert.equal(a.submitted(),0);
   assert.equal(a.button.disabled,false);
 }
});

test('only the immediate native intent can bypass the timed share warning',()=>{
 const a=android();
 assert.equal(a.form.consumeReaderLaunch(),true);
 assert.equal(a.form.consumeReaderLaunch(),false);
 const b=android();b.advance(1800);
 assert.equal(b.form.consumeReaderLaunch(),false);
 const c=android();c.document.hidden=true;c.events.visibilitychange();
 assert.equal(c.form.consumeReaderLaunch(),false);
 const d=android();d.reply('cancelled');
 assert.equal(d.form.consumeReaderLaunch(),false);
});

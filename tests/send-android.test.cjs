const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

function fixture(status=204, monitor=false){
 const events={}, nodes={}, messages=[], calls=[];
 const listen=(target)=>(name,fn)=>(target[name]??=[]).push(fn);
 const fire=(target,name,value)=>target[name]?.forEach(fn=>fn(value));
 const el=id=>nodes[id]??={
   hidden:true, listeners:{}, value:'', disabled:false,
   addEventListener(name,fn){listen(this.listeners)(name,fn);},
   closest(){return el('form');}, querySelector(){return el('submit');}
 };
 const timers=new Map();
 if(monitor){
   el('wallet-reconnect').dataset={route:'send'};
   el('wallet-reconnect').querySelector=s=>s==='button'?el('reconnect'):null;
 }
 el('form').elements={csrf:{value:'original'}};
 const window={};window.top=window;
 if(monitor)window.NDEFReader=class {};
 const location={origin:'https://oakgate.safebox.dev',pathname:'/account/send'};
 const document={getElementById:el,addEventListener:listen(events)};
 const port={postMessage:value=>messages.push(value),close(){}};
 const ctx={window,document,location,addEventListener:listen(events),crypto,isSecureContext:true,
   btoa,atob,URLSearchParams,setTimeout(fn,ms){timers.set(ms,fn);return ms;},clearTimeout(ms){timers.delete(ms);},
   fetch:async(url,options)=>{calls.push([url,options.body.toString()]);return {status};}};
 vm.runInNewContext(fs.readFileSync('app/static/wallet-nfc.js','utf8'),ctx);
 vm.runInNewContext(fs.readFileSync('app/static/send-card.js','utf8'),ctx);
 const connect=(origin='android-app://oakgate.safebox.dev',hello='oakgate-wallet-v3')=>{
   fire(events,'message',{origin,data:'',ports:[port]});
   port.onmessage?.({data:hello});
 };
 const click=id=>fire(el(id).listeners,'click');
 const read=()=>{click('send-card-android');return messages.at(-1).split(':')[1];};
 const deliver=(id,payload)=>port.onmessage({data:id+':card_read:'+payload});
 return {el,connect,click,read,deliver,port,location,calls,document,messages,timers,event:name=>fire(events,name)};
}
const card=Buffer.alloc(160,42).toString('base64');

test('verified channel fills only the existing form after a session check',async()=>{
 const f=fixture();
 f.connect('https://oakgate.safebox.dev');
 assert.equal(f.el('send-card-android').hidden,true);
 f.connect(undefined,'oakgate-nfc-v1');
 assert.equal(f.el('send-card-android').hidden,true);
 f.connect();
 assert.equal(f.el('send-card-android').hidden,false);
 f.el('amount').value='75';
 const id=f.read();
 assert.equal(f.location.href,'intent://scan/'+id+'#Intent;scheme=oakgatereader;package=dev.safebox.oakgate.pilot.live;end');
 f.document.hidden=true;f.event('visibilitychange');
 await f.deliver('wrong',card);
 assert.equal(f.calls.length,0);
 await f.deliver(id,card);
 await f.deliver(id,card);
 assert.deepEqual(f.calls,[['/account/send/card-session','csrf=original']]);
 assert.equal(f.el('send-card-payload').value,card);
 assert.equal(f.el('address').disabled,true);
 assert.equal(f.el('amount').value,'75');
 assert.equal(f.el('submit').disabled,false);
 f.click('send-card-cancel');
 assert.equal(f.el('send-card-payload').value,'');
});
test('expired sessions, cancellation, navigation and malformed cards fail closed',async()=>{
 for(const mode of ['expired','cancel','navigation','bad','during-check']){
   const f=fixture(mode==='expired'?401:204);
   f.connect();
   const id=f.read();
   if(mode==='cancel')f.click('send-card-cancel');
   if(mode==='navigation')f.event('pagehide');
   const done=f.deliver(id,mode==='bad'?'AA==':card);
   if(mode==='during-check')f.click('send-card-cancel');
   await done;
   assert.equal(f.el('send-card-payload').value,'');
   assert.equal(f.el('address').disabled,false);
 }
});

test('Android gift read requires current session and a single valid gift envelope',async()=>{
 for(const status of [204,401]){
  const f=fixture(status);f.connect();
  const raw=Buffer.alloc(100);raw.write('OGG1');
  const payload=raw.toString('base64');
  await f.port.onmessage({data:f.read()+':gift_read:'+payload});
  assert.equal(f.el('send-card-payload').value,status===204?payload:'');
  assert.equal(f.calls.length,1);
  await f.port.onmessage({data:f.read()+':gift_read:'+card});
  assert.equal(f.el('send-card-payload').value,'');
  assert.equal(f.calls.length,1);
 }
});

test('wallet loss restores browser NFC and leaves an unsent form alone',()=>{
 const f=fixture(204,true);
 f.connect();
 f.el('amount').value='75';
 f.timers.get(10000)();
 assert.equal(f.messages.at(-1),'wallet_probe');
 f.timers.get(4000)();
 assert.equal(f.el('send-card-android').hidden,true);
 assert.equal(f.el('send-card-read').hidden,false);
 assert.equal(f.el('wallet-reconnect').hidden,false);
 f.click('reconnect');
 assert.equal(f.location.href,'intent://reconnect/send#Intent;scheme=oakgatereader;package=dev.safebox.oakgate.pilot.live;end');
 assert.equal(f.el('amount').value,'75');
 assert.deepEqual(f.calls,[]);
});

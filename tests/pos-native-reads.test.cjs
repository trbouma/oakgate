const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const raw=Buffer.alloc(188,42);
raw.write('OGC2');raw.writeUInt16BE(27,4);
const card=raw.toString('base64');

async function fixture(){
  const nodes={},events={},calls=[],messages=[];
  const listen=(name,fn)=>(events[name]??=[]).push(fn);
  const fire=(name,event)=>events[name]?.forEach(fn=>fn(event));
  const el=id=>nodes[id]??={
    hidden:true,disabled:false,value:'',textContent:'',listeners:{},options:[],
    addEventListener(k,v){this.listeners[k]=v;},setAttribute(){},removeAttribute(){},
    add(item){this.options.push(item);},append(){},replaceChildren(){},querySelectorAll(){return [];},
    dispatchEvent(){}
  };
  el('receive-form').elements={amount:el('amount'),asset:el('asset'),currency:el('currency'),quoted_rate:{value:''}};
  el('record-type').value='whoami';
  const window={isSecureContext:true};window.top=window;
  const document={hidden:false,getElementById:el,addEventListener:listen,createElement:()=>({}),
    head:{append:script=>script.onload()},createElementNS:()=>({setAttribute(){},append(){}})};
  const port={postMessage:m=>messages.push(m),close(){}};
  const context={document,window,addEventListener:listen,isSecureContext:true,location:{origin:'https://pos.oakgate.safebox.dev'},
    setTimeout:()=>1,clearTimeout(){},setInterval:()=>1,clearInterval(){},Uint8Array,DataView,atob,btoa,AbortController,crypto,
    sessionStorage:{getItem:()=>null,setItem(){},removeItem(){}},Option:function(){this.dataset={};},
    Event:function(){},DOMParser:class {parseFromString(){return {documentElement:{
      localName:'svg',getAttribute:()=> '0 0 100 100',querySelectorAll:()=>[]}};}}};
  vm.createContext(context);
  for(const name of ['cards','card-balance','receiving','records']){
    vm.runInContext(fs.readFileSync('pos/static/'+name+'.js','utf8'),context);
  }
  const signed=async(op,data)=>{
    calls.push({op,data});
    if(op==='receive-config')return {assets:[],currencies:[],cash_enabled:true};
    if(op==='receive')return {state:'pending',request_key:data.request_key,code:'fixture',qr:'svg',amount:42,display_unit:'sats'};
    if(op==='record-start')return {request_id:'proof',qr:'svg',expires:Date.now()/1000+120};
    if(op==='card-pay')return {state:'submitted'};
    if(op==='card-balance')return {sats:123,clear:[]};
    return {state:'pending'};
  };
  await window.startPOSReceiving(signed,'test');
  window.startPOSCardBalance(signed);
  window.startPOSRecords(signed);
  fire('message',{origin:'android-app://pos.oakgate.safebox.dev',ports:[port],data:''});
  const reply=data=>port.onmessage({data});
  await reply('oakgate-pos-nfc-v1');
  assert.equal(window.posNativeNfc,undefined);
  await reply('pos_reads_v1');
  return {el,fire,messages,reply,click:id=>el(id).listeners.click(),calls:op=>calls.filter(c=>c.op===op),
    hide:hidden=>{document.hidden=hidden;fire('visibilitychange');},
    async pay(){el('amount').value='42';el('receive-form').listeners.submit({preventDefault(){}});await flush();
      await el('pay-nfc').listeners.click();return messages.at(-1).split(':')[1];}};
}

test('payment stays bound to a pending receipt and delivers once when visible',async()=>{
  const f=await fixture(),id=await f.pay();
  assert.equal(f.messages.at(-1),'payment:'+id+':42 sats');
  f.hide(true);
  await f.reply(id+':payment:'+card);
  assert.equal(f.calls('card-pay').length,0);
  f.hide(false);await flush();
  await f.reply(id+':payment:'+card);
  assert.equal(f.calls('card-pay').length,1);
  assert.equal(f.calls('card-pay')[0].data.request_key,f.calls('receive')[0].data.request_key);
});
test('wrong purpose, cancellation, logout or replacement never pay',async()=>{
  for(const mode of ['balance','stop','logout','new','malformed']){
    const f=await fixture(),id=await f.pay();
    if(mode==='stop')await f.click('stop-pay-nfc');
    if(mode==='logout')f.fire('pos-session-end');
    if(mode==='new')await f.click('new-request');
    await f.reply(id+':'+(mode==='balance'?'balance':'payment')+':'+(mode==='malformed'?'AA==':card));
    await flush();assert.equal(f.calls('card-pay').length,0);
    assert.equal(f.calls('receive').length,0);
  }
});
test('record proof keeps the request through Android and waits for Show Record',async()=>{
  const f=await fixture();await f.click('record-start');await f.click('record-nfc');
  const [purpose,id,label]=f.messages.at(-1).split(':');
  assert.equal(purpose,'record');assert.equal(label,'whoami');
  f.hide(true);f.hide(false);await f.reply(id+':record:'+card);await flush();
  assert.equal(f.calls('record-nfc')[0].data.request_id,'proof');
  assert.equal(f.calls('record-present').length,0);
  assert.equal(f.el('record-present').hidden,false);
});
test('balance waits for confirmation and ignores a stale read',async()=>{
  const f=await fixture();await f.click('available-balance');
  const old=f.messages.at(-1).split(':')[1];
  await f.click('card-balance-close');await f.click('available-balance');
  const id=f.messages.at(-1).split(':')[1];
  await f.reply(old+':balance:'+card);
  assert.equal(f.el('card-balance-confirm').hidden,true);
  f.hide(true);await f.reply(id+':balance:'+card);f.hide(false);
  assert.equal(f.el('card-balance-confirm').hidden,false);
  assert.equal(f.calls('card-balance').length,0);
  await f.click('card-balance-confirm');
  assert.equal(f.calls('card-balance')[0].data.confirmed,'yes');
});

test('a native gift tap creates one request and pays that same receipt',async()=>{
  const f=await fixture(), id=await f.pay();
  const bytes=Buffer.alloc(100,9);
  bytes.write('OGG1');
  const payload=bytes.toString('base64');
  assert.equal(f.messages.at(-1),'payment:'+id+':42 sats');
  assert.equal(f.calls('receive').length,0);
  assert.equal(f.el('receipt-code').hidden,true);
  await f.reply(id+':payment:'+payload);
  await flush();
  assert.equal(f.calls('card-pay').length,1);
  assert.equal(f.calls('card-pay')[0].data.card_payload,payload);
  assert.equal(f.calls('card-pay')[0].data.request_key,f.calls('receive')[0].data.request_key);
  assert.equal(f.calls('receive').length,1);
});

test('Android gift balance is bound to a confirmed lookup, never a payment',async()=>{
  const f=await fixture(),bytes=Buffer.alloc(100);
  bytes.write('OGG1');
  await f.click('available-balance');
  const id=f.messages.at(-1).split(':')[1];
  await f.reply(id+':balance:'+bytes.toString('base64'));
  assert.equal(f.calls('card-balance').length,0);
  await f.click('card-balance-confirm');
  assert.equal(f.calls('card-balance')[0].data.card_payload,bytes.toString('base64'));
  assert.equal(f.calls('receive').length,0);
  assert.equal(f.calls('card-pay').length,0);
});

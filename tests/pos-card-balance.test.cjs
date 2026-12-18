const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
function fixture(){
 const nodes={},readers=[],calls=[],events={},timers=new Map();let n=0,resolve;
 const el=id=>nodes[id]||={hidden:false,disabled:false,textContent:'',children:[],replaceChildren(){this.children=[];},append(child){this.children.push(child);},listeners:{},addEventListener(e,f){this.listeners[e]=f;}};
 class Reader{constructor(){readers.push(this);}async scan(o){this.options=o;}}
 const ctx={window:{NDEFReader:Reader},isSecureContext:true,AbortController,Uint8Array,btoa,
 document:{createElement:()=>({}),getElementById:el,addEventListener:(e,f)=>events[e]=f},addEventListener:(e,f)=>events[e]=f,
 setTimeout:f=>{timers.set(++n,f);return n;},clearTimeout:n=>timers.delete(n)};
 vm.runInNewContext(fs.readFileSync('pos/static/card-balance.js','utf8'),ctx);
 ctx.window.startPOSCardBalance(async(op,data)=>{calls.push({op,data});return await new Promise(r=>resolve=r);});
 const read=()=>({message:{records:[{recordType:'mime',mediaType:'application/vnd.oakgate.card',data:new DataView(new Uint8Array(180).buffer,10,160)}]}});
 return {el,ctx,readers,calls,events,timers,read,click:id=>el(id).listeners.click(),resolve:r=>resolve(r)};
}
test('card is not sent until confirmation; display local currency and sats and clear on Done',async()=>{
 const f=fixture();await f.click('available-balance');f.readers[0].onreading(f.read());assert.equal(f.calls.length,0);
 const pending=f.click('card-balance-confirm');await f.click('card-balance-confirm');assert.equal(f.calls.length,1);
 assert.equal(f.calls[0].op,'card-balance');assert.equal(Buffer.from(f.calls[0].data.card_payload,'base64').length,160);
 f.resolve({sats:1234,local:{symbol:'$',amount:'1.23',code:'CAD'}});await pending;
 assert.equal(f.el('card-balance-local').textContent,'$1.23 CAD');assert.match(f.el('card-balance-sats').textContent,/1,234 sats/);
 await f.click('card-balance-close');assert.equal(f.el('card-balance-local').textContent,'');
});
test('cancel and visibility changes discard late scans and balance responses',async()=>{
 const f=fixture();await f.click('available-balance');await f.click('card-balance-close');f.readers[0].onreading(f.read());
 await f.click('card-balance-confirm');assert.equal(f.calls.length,0);assert.equal(f.readers[0].options.signal.aborted,true);
 await f.click('available-balance');f.readers[1].onreading(f.read());const pending=f.click('card-balance-confirm');
 f.ctx.document.hidden=true;f.events.visibilitychange();f.resolve({sats:50,local:null});await pending;
 assert.equal(f.el('card-balance-sats').textContent,'');assert.equal(f.el('card-balance-panel').hidden,true);
});
test('wrong MIME, timeout and unsupported hardware cannot query balances',async()=>{
 const f=fixture();await f.click('available-balance');const r=f.read();r.message.records[0].mediaType='text/plain';f.readers[0].onreading(r);
 await f.click('card-balance-confirm');assert.equal(f.calls.length,0);
 await f.click('card-balance-close');await f.click('available-balance');[...f.timers.values()][0]();
 assert.equal(f.readers[1].options.signal.aborted,true);
 await f.click('card-balance-close');f.ctx.window.NDEFReader=undefined;await f.click('available-balance');assert.equal(f.readers.length,2);
});

test('dropdown switches between local cash and friendly Clear units without another card lookup',async()=>{
 const f=fixture();await f.click('available-balance');f.readers[0].onreading(f.read());const pending=f.click('card-balance-confirm');
 f.resolve({sats:500,local:{symbol:'$',amount:'0.50',code:'CAD'},clear:[{display_name:'ClearCare',display_unit:'care credits',amount:'10000',mint:'https://clear.example',unit:'cmu-test'}]});await pending;
 const select=f.el('card-balance-asset');assert.equal(select.children.length,2);assert.equal(select.children[1].textContent,'ClearCare');
 select.value='0';select.listeners.change();assert.equal(f.el('card-balance-local').textContent,'10,000');assert.equal(f.el('card-balance-sats').textContent,'care credits');
 select.value='cash';select.listeners.change();assert.equal(f.el('card-balance-local').textContent,'$0.50 CAD');assert.equal(f.calls.length,1);
 await f.click('card-balance-close');assert.equal(select.children.length,0);
});
test('Clear failure shows cash with a warning, not an empty balance claim',async()=>{
 const f=fixture();await f.click('available-balance');f.readers[0].onreading(f.read());const pending=f.click('card-balance-confirm');
 f.resolve({sats:0,local:null,clear:[],clear_unavailable:true});await pending;
 assert.equal(f.el('card-balance-asset').children.length,1);assert.match(f.el('card-balance-status').textContent,/temporarily unavailable/);assert.match(f.el('card-balance-sats').textContent,/0 sats/);
});

test('gift balances require confirmation, keep expiry visible and clear on dismissal',async()=>{
 const f=fixture();
 const event=f.read(),record=event.message.records[0],bytes=Buffer.alloc(100);
 bytes.write('OGG1');record.mediaType='application/vnd.oakgate.gift';
 record.data=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
 await f.click('available-balance');f.readers[0].onreading(event);
 assert.equal(f.calls.length,0);assert.equal(f.el('card-balance-confirm').hidden,false);
 const pending=f.click('card-balance-confirm');
 assert.equal(f.calls[0].data.card_payload,bytes.toString('base64'));
 f.resolve({gift_status:'active',deadline:Math.floor(Date.now()/1000)+600,sats:98,
   clear:[{display_name:'Aid',display_unit:'credits',amount:'2'}]});await pending;
 assert.equal(f.el('card-balance-local').textContent,'98');
 const select=f.el('card-balance-asset');select.value='0';select.listeners.change();
 assert.equal(f.el('card-balance-local').textContent,'2');
 assert.match(f.el('card-balance-status').textContent,/Active gift.*Expires/);
 await f.click('card-balance-close');assert.equal(f.el('card-balance-status').textContent,'');
 await f.click('available-balance');bytes[0]=0;f.readers[1].onreading(event);
 assert.equal(f.el('card-balance-confirm').hidden,true);
 assert.equal(f.calls.length,1);
});
test('unavailable gift statuses never show an amount',async()=>{
 for(const status of ['inactive','pending','expired','exhausted']){
  const f=fixture();await f.click('available-balance');f.readers[0].onreading(f.read());
  const pending=f.click('card-balance-confirm');f.resolve({gift_status:status,deadline:null});await pending;
  assert.equal(f.el('card-balance-result').hidden,true);
  assert.match(f.el('card-balance-status').textContent,/gift/i);
  assert.equal(f.el('card-balance-close').textContent,'Done');
 }
});

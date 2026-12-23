const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const id = 'abcdefgh12345678'.repeat(2);
const token = 'cashuB' + 'X'.repeat(80);
const hello = 'oakgate-wallet-v3', ready = 'oakgate-refill-v1';

function page(route = 'payment/' + id, userAgent = 'Android') {
  let now=0, serial=0, send, reconnect;
  const events={}, timers=new Map(), messages=[], note={};
  function listen(name,fn) { (events[name]??=[]).push(fn); }
  function fire(name,event={}) { for (const fn of events[name]||[]) fn(event); }
  function advance(ms) {
    const end=now+ms;
    while (true) {
      const next=[...timers.entries()].sort((a,b)=>a[1].at-b[1].at)[0];
      if (!next || next[1].at>end) break;
      timers.delete(next[0]); now=next[1].at; next[1].fn();
    }
    now=end;
  }
  const window={navigator:{userAgent}, addEventListener:listen};
  window.top=window;
  const notice={hidden:true,dataset:{route},querySelector:s=>s==='button'?
    {addEventListener:(_,fn)=>reconnect=fn}:null};
  const button={dataset:{credits:'2'},addEventListener:(_,fn)=>send=fn};
  const box={hidden:true,querySelector:s=>s==='button'?button:note};
  const document={hidden:false,addEventListener:listen,getElementById:()=>notice,
    querySelector:s=>s==='#nearby-refill'?box:{dataset:{receiveCopy:token}}};
  const location={origin:'https://oakgate.safebox.dev',pathname:'/account/send'};
  const context=vm.createContext({window,document,location,isSecureContext:true,addEventListener:listen,
    crypto:{randomUUID:()=> 'request'},clearTimeout:key=>timers.delete(key),
    setTimeout(fn,delay){timers.set(++serial,{at:now+delay,fn});return serial;}});
  for (const file of ['wallet-nfc','nearby-refill'])
    vm.runInContext(fs.readFileSync('app/static/'+file+'.js','utf8'),context);
  function connect(origin='android-app://oakgate.safebox.dev') {
    const port={postMessage:m=>messages.push(m),close(){this.closed=true;}};
    fire('message',{origin,ports:[port],data:''});
    port.reply=data=>port.onmessage?.({data});
    port.reply(hello);
    return port;
  }
  return {advance,connect,document,fire,notice,send,reconnect,box,button,location,messages,note};
}

test('missing Android channel offers only the owner-scoped page, without a token or transfer',()=>{
  const p=page();
  p.connect('https://oakgate.safebox.dev');
  p.advance(5000);
  assert.equal(p.notice.hidden,false);
  assert.equal(p.box.hidden,true);
  p.send(); p.reconnect();
  assert.deepEqual(p.messages,[]);
  assert.equal(p.location.href,'intent://reconnect/payment/'+id+
    '#Intent;scheme=oakgatereader;package=dev.safebox.oakgate.pilot.live;end');
  assert.ok(!p.location.href.includes(token));
  const browser=page(undefined,'Desktop');
  browser.advance(5000);
  assert.equal(browser.notice.hidden,true);
  const invalid=page('payment/'+id+'?token='+token);
  invalid.advance(5000);
  assert.equal(invalid.reconnect,undefined);
});

test('silent death retires the old port and a new channel must prove Bluetooth capability',()=>{
  const p=page(), old=p.connect();
  old.reply(ready);
  p.advance(10000);
  assert.equal(p.messages.at(-1),'refill_probe');
  p.advance(4000);
  assert.equal(old.closed,true);
  assert.equal(p.notice.hidden,false);
  old.reply(ready);
  assert.equal(p.box.hidden,true);
  const fresh=p.connect();
  assert.equal(p.box.hidden,true);
  fresh.reply(ready);
  assert.equal(p.notice.hidden,true);
  assert.equal(p.box.hidden,false);
  assert.ok(p.messages.every(m=>m.endsWith('_probe')));
});

test('background time does not disconnect a healthy wallet or replay a pending send',()=>{
  const p=page(), port=p.connect();
  port.reply(ready);
  p.document.hidden=true; p.fire('visibilitychange'); p.advance(60000);
  assert.equal(port.closed,undefined);
  p.document.hidden=false; p.fire('visibilitychange');
  assert.equal(p.messages.at(-1),'refill_probe');
  port.reply(ready);
  p.send(); p.advance(30000); p.reconnect();
  assert.equal(p.notice.hidden,true);
  assert.equal(p.messages.filter(m=>m.startsWith('refill:')).length,1);
  port.reply('request:stored');
  p.advance(160000); p.send();
  assert.equal(p.button.disabled,true);
  assert.equal(p.messages.filter(m=>m.startsWith('refill:')).length,1);
});

test('an interrupted transfer never resends on timeout or reconnect',()=>{
  const p=page(), port=p.connect();
  port.reply(ready); p.send(); p.advance(165000);
  assert.match(p.note.textContent,/Check SmartThing/);
  assert.equal(p.notice.hidden,false);
  p.reconnect();
  assert.ok(p.location.href.startsWith('intent://reconnect/payment/'));
  assert.equal(p.messages.filter(m=>m.includes(token)).length,1);
});

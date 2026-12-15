const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const payload = Buffer.concat([Buffer.from('OGG1'), Buffer.alloc(96, 17)]).toString('base64');
const path = '/account/cards/gifts';

function fixture(purpose = 'write') {
  const nodes = {}, listeners = {}, sent = [], requests = [];
  function element() {
    return {hidden: true, dataset: {}, events: {}, querySelectorAll: () => [],
      addEventListener(type, cb) {this.events[type] = cb;}, cloneNode: element, append() {}};
  }
  const el = id => nodes[id] ??= element();
  const article = element(), button = element();
  article.dataset = {gift:'a'.repeat(32), generation:purpose === 'write' ? '0' : '1'};
  button.dataset.purpose = purpose;
  button.closest = tag => tag === 'article' ? article : button;
  article.querySelector = () => button;
  el('gift-pilot').dataset.csrf = 'csrf-test';
  const location = {pathname:path, origin:'https://oakgate.safebox.dev'};
  const port = {postMessage: message => sent.push(message), close() {}};
  const window = {};
  window.top = window;
  const context = vm.createContext({window, location, isSecureContext:true, crypto, URLSearchParams,
    document:{getElementById:el, createTextNode:text=>text}, setTimeout:()=>1, clearTimeout(){},
    addEventListener:(name, fn)=>(listeners[name]??=[]).push(fn),
    async fetch(url, options) {
      requests.push([url, Object.fromEntries(options.body)]);
      return {ok:true, async json() {
        if (url.endsWith('/begin')) return {payload, token:'one-time', generation:1};
        return {state:'verified_inactive'};
      }};
    }});
  for (const file of ['wallet-nfc', 'gift-nfc'])
    vm.runInContext(fs.readFileSync('app/static/'+file+'.js','utf8'), context);
  const fire = (name,event) => listeners[name]?.forEach(f=>f(event));
  const reply = data => port.onmessage?.({data});
  function connect(origin='android-app://oakgate.safebox.dev') {
    fire('message',{origin,ports:[port],data:''});
    reply('oakgate-wallet-v3');
  }
  async function launch() {
    connect();
    reply('oakgate-gift-v1');
    el('gift-controls').events.click({target:button});
    await new Promise(resolve=>setImmediate(resolve));
    el('gift-open').events.click();
    return sent.at(-1).split(':')[1];
  }
  return {el, location, sent, requests, connect, reply, launch, fire};
}

test('browser, wrong origin and earlier reader builds cannot offer writing', () => {
  const f = fixture();
  f.connect('https://pos.oakgate.safebox.dev');
  f.reply('oakgate-gift-v1');
  assert.equal(f.el('gift-controls').hidden,true);
  f.connect();
  assert.equal(f.sent.at(-1),'gift_probe');
  assert.equal(f.el('gift-controls').hidden,true);
  assert.deepEqual(f.requests,[]);
});

for (const purpose of ['write','verify']) {
  test(purpose+' sends only the correlation ID in the intent and accepts one matching read-back',async()=>{
    const f=fixture(purpose), id=await f.launch();
    assert.match(id,/^[0-9a-f-]{36}$/);
    assert.equal(f.sent.at(-1),purpose+'_gift:'+id+':'+payload);
    assert.equal(f.location.href,'intent://gift/'+id+'#Intent;scheme=oakgatereader;package=dev.safebox.oakgate.pilot.live;end');
    await f.reply('wrong:gift_read:'+payload);
    assert.equal(f.requests.length,1);
    await f.reply(id+':gift_read:'+payload);
    await f.reply(id+':gift_read:'+payload);
    assert.equal(f.requests.length,2);
    assert.deepEqual(f.requests[1],[path+'/finish',{csrf:'csrf-test',gift:'a'.repeat(32),
      purpose,generation:'1',token:'one-time',payload}]);
    assert.match(f.el('gift-status').textContent,/inactive and unfunded/);
  });
}

test('cancellation and ordinary wallet read events cannot verify gifts',async()=>{
  for (const reason of ['pagehide','card_read:'+payload,'interrupted']) {
    const f=fixture(), id=await f.launch();
    if(reason==='pagehide') f.fire('pagehide');
    else await f.reply(id+':'+reason);
    await f.reply(id+':gift_read:'+payload);
    assert.deepEqual(f.requests.map(r=>r[0]),[path+'/begin',path+'/cancel']);
  }
});

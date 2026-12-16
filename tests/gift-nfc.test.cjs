const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const payload = Buffer.concat([Buffer.from('OGG1'), Buffer.alloc(96, 17)]).toString('base64');
const path = '/account/cards/gifts';

function fixture(purpose = 'write', approve = true) {
  const nodes = {}, listeners = {}, sent = [], requests = [];
  let now = 0, serial = 0;
  const timers = new Map();
  function advance(ms) {
    now += ms;
    for (const [id, timer] of timers) {
      if (timer.at <= now) {
        timers.delete(id);
        timer.callback();
      }
    }
  }
  function element() {
    return {hidden: true, dataset: {}, events: {}, querySelectorAll: () => [],
      addEventListener(type, cb) {this.events[type] = cb;}, cloneNode: element, append() {},
      insertBefore(node, before) { node.parent = this; node.before = before; },
      scrollIntoView(options) { this.scroll = options.block; },
      focus() { this.focused = true; }};
  }
  const el = id => nodes[id] ??= element();
  const article = element(), button = element();
  article.dataset = {gift:'a'.repeat(32), generation:purpose === 'write' ? '0' : '1'};
  button.dataset.purpose = purpose;
  button.closest = tag => tag === 'article' ? article : button;
  article.querySelector = selector => selector === '[data-days]' ? {value:'30'} : button;
  if (purpose === 'fund') el('gift-pilot').dataset.funding = '1';
  article.querySelectorAll = () => [button];
  button.remove = () => { button.removed = true; };
  el('gift-pilot').dataset.csrf = 'csrf-test';
  const location = {reload(){this.reloaded=true;}, pathname:path, origin:'https://oakgate.safebox.dev'};
  const port = {postMessage: message => sent.push(message), close() {}};
  const window = {navigator:{userActivation:{isActive:false}}};
  window.top = window;
  const context = vm.createContext({window, location, isSecureContext:true, crypto, URLSearchParams,
    document:{getElementById:el, createTextNode:text=>text}, Date: class extends Date {static now() {return now;}},
    setTimeout(callback, ms) { timers.set(++serial, {callback, at:now + ms}); return serial; },
    clearTimeout(id) { timers.delete(id); }, confirm:message=>{ el('review').textContent=message; return approve; },
    addEventListener:(name, fn)=>(listeners[name]??=[]).push(fn),
    async fetch(url, options) {
      requests.push([url, Object.fromEntries(options.body)]);
      return {ok:true, async json() {
        if (url.endsWith('/review')) return {payload:'fingerprint',token:'review',generation:1,days:30,
          lines:[{unit:'sat',mint:'mint.invalid',amount:'10',fee:'1',debit:'11',state:'approved'}]};
        if (url.endsWith('/fund')) return {state:'active',deadline:1920000000};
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
  async function begin(trusted = false) {
    connect();
    reply('oakgate-gift-v1');
    el('gift-controls').events.click({target:button, isTrusted:trusted});
    await new Promise(resolve=>setImmediate(resolve));
  }
  async function launch() {
    await begin();
    el('gift-open').events.click();
    return sent.at(-1).split(':')[1];
  }
  return {el, document:context.document, activation:window.navigator.userActivation, begin, article, button, advance, location, sent, requests, connect, reply, launch, fire};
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

for (const purpose of ['write','verify','replace']) {
  test(purpose+' centers the launch controls at the selected gift and expires on time', async () => {
    const f = fixture(purpose);
    await f.begin();
    const panel = f.el('gift-feedback');
    assert.equal(panel.parent, f.article);
    assert.equal(panel.before, f.button);
    assert.equal(panel.scroll, 'center');
    assert.equal(f.el('gift-open').focused, true);
    assert.equal(f.button.hidden, true);
    assert.equal(f.el('gift-countdown').textContent, '15 seconds left to open NFC');
    f.advance(14050);
    assert.equal(f.el('gift-countdown').textContent, '1 second left to open NFC');
    f.advance(950);
    assert.equal(f.el('gift-launch').hidden, true);
    assert.equal(f.button.hidden, false);
    assert.match(f.el('gift-status').textContent, /expired/);
    f.el('gift-open').events.click();
    assert.equal(f.location.href, undefined);
    assert.deepEqual(f.requests.map(r => r[0]), [path+'/begin', path+'/cancel']);
  });
}

test('cancel clears the old timer and opening NFC preserves the native reader window', async () => {
  const f = fixture('verify');
  await f.begin();
  f.advance(5000);
  f.el('gift-cancel').events.click();
  assert.equal(f.button.hidden, false);
  await f.begin();
  f.advance(10000);
  assert.match(f.el('gift-countdown').textContent, /^5 seconds/);
  f.el('gift-open').events.click();
  assert.equal(f.el('gift-countdown').hidden, true);
  f.advance(6000);
  assert.equal(f.el('gift-launch').hidden, false);
  assert.equal(f.requests.length, 3);
  f.advance(29000);
  assert.equal(f.el('gift-launch').hidden, true);
});

for (const purpose of ['write','verify','replace']) {
  test(purpose+' launches directly from a live gesture and accepts a result after returning', async () => {
    const f = fixture(purpose);
    f.activation.isActive = true;
    await f.begin(true);
    const [action,id] = f.sent.at(-1).split(':');
    assert.equal(action, purpose === 'verify' ? 'verify_gift' : 'write_gift');
    assert.ok(f.location.href.startsWith('intent://gift/'+id+'#'));
    f.document.hidden = true;
    f.fire('visibilitychange');
    f.advance(16000);
    f.document.hidden = false;
    f.fire('visibilitychange');
    assert.equal(f.el('gift-open').hidden, true);
    assert.equal(f.requests.length, 1);
    const finish = f.reply(id+':gift_read:'+payload);
    assert.match(f.el('gift-status').textContent, /Confirming with OakGate/);
    await finish;
    assert.match(f.el('gift-status').textContent, /OakGate confirmed/);
  });
}

test('silent launch failure offers a single manual intent retry with no new credential', async () => {
  const f = fixture();
  f.activation.isActive = true;
  await f.begin(true);
  const intent = f.location.href, sent = f.sent.slice();
  assert.equal(f.el('gift-open').hidden, true);
  f.advance(1200);
  assert.equal(f.el('gift-open').hidden, false);
  assert.match(f.el('gift-countdown').textContent, /^14 seconds/);
  f.location.href = '';
  f.el('gift-open').events.click();
  assert.equal(f.location.href, intent);
  assert.deepEqual(f.sent, sent);
  assert.equal(f.requests.length, 1);
  f.advance(15000);
  assert.equal(f.el('gift-open').hidden, true);
  assert.equal(f.requests.length, 1);
});

test('without a trusted active gesture, wait for the inline Open NFC tap', async () => {
  for (const active of [false,true]) {
    const f = fixture();
    f.activation.isActive = active;
    await f.begin(!active);
    assert.equal(f.location.href, undefined);
    assert.equal(f.el('gift-open').hidden, false);
  }
});

test('cancelling during direct launch prevents the fallback reappearing', async () => {
  const f = fixture();
  f.activation.isActive = true;
  await f.begin(true);
  f.el('gift-cancel').events.click();
  f.advance(1500);
  assert.equal(f.el('gift-launch').hidden, true);
  assert.equal(f.el('gift-open').hidden, true);
  assert.equal(f.requests.at(-1)[0], path+'/cancel');
});

test('funding reviews the debit and uses verify only, then submits a single correlated read',async()=>{
  const f=fixture('fund'), id=await f.launch();
  assert.match(f.el('review').textContent,/30 days.*[\s\S]*Fee 1 · Total debit 11/);
  assert.equal(f.sent.at(-1),'verify_gift:'+id+':fingerprint');
  assert.deepEqual(f.requests.map(r=>r[0]),[path+'/review']);
  await f.reply('wrong:gift_read:'+payload);
  assert.equal(f.requests.length,1);
  await f.reply(id+':gift_read:'+payload);
  await f.reply(id+':gift_read:'+payload);
  assert.deepEqual(f.requests.map(r=>r[0]),[path+'/review',path+'/fund']);
  assert.deepEqual(f.requests[1][1],{...f.requests[0][1],days:'30',token:'review',payload});
  assert.equal(f.location.reloaded,true);
});

test('declined funding and a mismatched tag never submit a debit or start a write',async()=>{
  const f=fixture('fund',false);
  await f.begin();
  assert.equal(f.sent.at(-1),'gift_probe');
  const g=fixture('fund'), id=await g.launch();
  await g.reply(id+':mismatch');
  for (const trial of [f,g]) {
    assert.deepEqual(trial.requests.map(r=>r[0]),[path+'/review']);
    assert.ok(!trial.sent.some(message=>message.startsWith('write_gift:')));
  }
});

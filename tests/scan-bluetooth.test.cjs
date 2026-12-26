const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const id = 'd205d86f-81d2-4352-9305-7ee35afeaca1';
const request = 'creqAqGFhAWFkdUNsZWFyIGNyZWRpdCB0cmFuc2ZlcmFpeCAwMDExMjIzMzQ0NTU2Njc3ODg5OWFhYmJjY2RkZWVmZmFtgXgfaHR0cHM6Ly9icmF6aWwtbWludC5zYWZlYm94LmRldmFz9WF0gaNhYXhzbnByb2ZpbGUxcXFzMmFmcnl5dnFybGhjNmpmeGN6eDN3OHY2dWdlNmd2MHBxbWRkY3BjdDYzajczNmVoNWwzZ3ByZm1oeHVlNjl1aGh4dXI0d2ZreGptbjk5ZWVremVuOXZmaGhzdG55djRtcWNmdDU0ZGFngYJhbmIxN2F0ZW5vc3RyYXV0Y211LTAwODA1N2YxMDQ3OTM4M2ZibXD0';

function page() {
  let camera, reply, lost, timeout, submissions = 0;
  const messages = [], location = {}, elements = {};
  class Element {
    events = {};
    hidden = true;
    dataset = {wait:'Scanning', retry:'Retry'};
    value = '';
    addEventListener(k,fn) { (this.events[k] ??= []).push(fn); }
    fire(k) { for (const fn of this.events[k] || []) fn(); }
    querySelector(k) { return document.querySelector(k); }
    requestSubmit() { submissions++; this.fire('submit'); }
  }
  class QrScanner {
    constructor(video,callback) { camera=callback; }
    async start() {}
    stop() {}
  }
  const document = {querySelector: k => elements[k] ??= new Element()};
  const window = {
    isSecureContext:true, addEventListener(){}, setInterval(){},
    connectWalletNfc(open,receive,options) {
      reply = data => receive({data});
      lost = options.disconnected;
      open({postMessage: v => messages.push(v)});
    }
  };
  vm.runInNewContext(fs.readFileSync('app/static/lightning-scan.js','utf8').replace(/^import QrScanner .*$/m,''),{
    window,document,location,crypto:{randomUUID:()=>id},navigator:{mediaDevices:{getUserMedia(){}}},
    QrScanner,TextEncoder,btoa,HTMLElement:Element,HTMLVideoElement:Element,HTMLButtonElement:Element,
    HTMLFormElement:Element,HTMLInputElement:Element,setTimeout(fn){timeout=fn;},clearTimeout(){}
  });
  const get = n => document.querySelector('[data-scanner-'+n+']');
  const button=get('bluetooth');
  const begin=()=>{reply('oakgate-pos-scan-v1');button.fire('click');};
  return {get,button,begin,messages,location,reply,camera,lost,expire:()=>timeout(),count:()=>submissions};
}

test('verified capability, one matching response and normal scan review',()=>{
  const p=page();
  assert.deepEqual(p.messages,['pos_probe']);
  p.reply('oakgate-collect-v1');
  assert.ok(p.button.hidden);
  p.begin();
  assert.equal(p.button.hidden,false);
  assert.equal(p.messages[1],'pos_scan:'+id);
  assert.ok(p.location.href.startsWith('intent://payment-request/'+id+'#Intent;'));
  p.camera({data:'late camera value'});
  p.reply('other:request:'+request);
  assert.equal(p.count(),0);
  p.reply(id+':request:'+request);
  p.reply(id+':request:'+request);
  assert.equal(p.count(),1);
  assert.equal(atob(p.get('payload').value),request);
  assert.equal(p.get('result').value,request);
  assert.equal(p.get('symbology').value,'bluetooth');
});
for (const reason of ['cancelled','timeout','disconnect','request:cashuBinvalid','request:creqAshort','request:https://other.invalid']) {
  test('no payment on '+reason+' and QR remains available',()=>{
    const p=page();
    p.begin();
    if (reason==='timeout') p.expire();
    else if (reason==='disconnect') p.lost();
    else p.reply(id+':'+reason);
    p.reply(id+':request:'+request);
    assert.equal(p.count(),0);
    assert.equal(p.get('paste').disabled,false);
    assert.equal(p.get('start').disabled,false);
    p.get('start').fire('click');
    p.camera({data:'fallback'});
    assert.equal(p.count(),1);
    assert.equal(p.get('result').value,'fallback');
  });
}

const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('app/static/float-receive.js', 'utf8');

for (const amount of [1, 32]) test('collection of ' + amount + ' requires capability, an explicit connect and wallet confirmation', async () => {
  let click, receive, finish;
  const messages = [], location = {}, note = {}, posts = [];
  const button = {addEventListener: (_, fn) => click=fn};
  const box = {hidden:true, dataset:{csrf:'csrf', confirming:'Confirming',received:'Received 1',batch:'Received {count} credits'},querySelector:s => s==='button'?button:note};
  const document = {querySelector:()=>box};
  vm.runInNewContext(source,{window:{connectWalletNfc(ready,handler) {
    ready({postMessage:m => messages.push(m)});
    receive=handler;
  },addEventListener(){}},document,location,crypto:{randomUUID:()=> 'request'},
  URLSearchParams,setTimeout(){},clearTimeout(){},
  fetch:async (path,options) => {
    posts.push(options.body);
    return {ok:true,json:()=>path.endsWith('start')? {ticket:'id',public:'public'}:
      new Promise(resolve=>finish=resolve)};
  }});
  receive({data:'oakgate-wallet-v3'});
  assert.equal(box.hidden,true);
  receive({data:'oakgate-collect-v1'});
  assert.equal(box.hidden,false);
  await click();
  assert.equal(location.href,undefined);
  await click();
  assert.equal(messages[1],'collect:request:public');
  assert.ok(!location.href.includes('public'));
  receive({data:'other:packet:sealed'});
  assert.equal(posts.length,1);
  receive({data:'request:packet:sealed'});
  await new Promise(setImmediate);
  assert.equal(posts[1].get('packet'),'sealed');
  assert.equal(posts[1].get('csrf'),'csrf');
  assert.match(note.textContent,/Confirming/);
  finish({confirmed:true,amount});
  await new Promise(setImmediate);
  assert.equal(messages[2],'collect_done:public');
  assert.equal(note.textContent,amount===1?'Received 1':'Received 32 credits');
});

const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('app/static/nearby-refill.js', 'utf8');

test('only a capable port can deliver the token, never through the intent', () => {
  const messages = [], location = {}, note = {};
  const token = 'cashuB' + 'A'.repeat(240);
  let receive, click;
  const button = {dataset:{credits:'2'}, addEventListener: (_,listener) => click=listener};
  const box = {hidden:true,querySelector:s => s==='button'?button:note};
  const document = {querySelector:s => s==='#nearby-refill'?box:{dataset:{receiveCopy:token}}};
  vm.runInNewContext(source,{window:{},document});
  assert.equal(box.hidden,true);
  vm.runInNewContext(source,{window:{connectWalletNfc(ready,handler) {
    ready({postMessage:m => messages.push(m)});
    receive=handler;
  }},document, location, crypto:{randomUUID:()=> 'request'},setTimeout(){},clearTimeout(){}});
  assert.deepEqual(messages,['refill_probe']);
  receive({data:'oakgate-wallet-v3'});
  assert.equal(box.hidden,true);
  receive({data:'oakgate-refill-v1'});
  assert.equal(box.hidden,false);
  click();
  click();
  assert.deepEqual(messages,['refill_probe','refill:request:2:'+token]);
  assert.equal(location.href.includes(token),false);
  receive({data:'other:stored'});
  assert.equal(note.textContent,undefined);
  receive({data:'request:stored'});
  assert.match(note.textContent,/Saved/);
  assert.equal(button.disabled,true);
});

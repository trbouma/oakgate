const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

test('relay entry adds wss on blur or submit and preserves explicit schemes', () => {
  const events = {};
  const register = (name, handler) => { events[name] = handler; };
  const input = {addEventListener: register, form: {addEventListener: register}};
  vm.runInNewContext(fs.readFileSync('app/static/npub-relay.js', 'utf8'),
    {document: {getElementById: id => id === 'npub-relay' && input}});
  for (const event of ['blur', 'submit']) {
    for (const [raw, expected] of [
      ['  relay.example/path ', 'wss://relay.example/path'],
      ['wss://relay.example', 'wss://relay.example'],
      ['ws://relay.example', 'ws://relay.example'],
      ['https://relay.example', 'https://relay.example'],
      ['  ', '']
    ]) {
      input.value = raw;
      events[event]();
      events.submit();
      assert.equal(input.value, expected);
    }
  }
});

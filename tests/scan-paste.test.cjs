const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

for (const mode of ['success', 'denied', 'empty', 'unavailable']) {
  test('Scan clipboard ' + mode, async () => {
    class Element {
      events = {};
      dataset = {};
      value = '';
      addEventListener(name, handler) { this.events[name] = handler; }
      dispatchEvent(event) { this.events[event.type]?.(); }
      querySelector(selector) { return document.querySelector(selector); }
      focus() { this.focused = true; }
      requestSubmit() { throw Error('Clipboard must not submit automatically'); }
    }
    const elements = {};
    const document = {querySelector: selector => elements[selector] ??= new Element()};
    const get = name => document.querySelector('[data-' + name + ']');
    const button = get('scanner-paste');
    button.dataset = {ready: 'ready', failed: 'failed'};
    const input = get('scanner-result');
    input.value = 'prior';
    get('scanner-payload').value = 'old camera value';
    get('scanner-symbology').value = 'qr_code';
    let scan, stopped = false, reads = 0;
    class QrScanner {
      constructor(video, callback) { scan = callback; }
      stop() { stopped = true; }
      async start() {}
    }
    const clipboard = mode === 'unavailable' ? undefined : {readText: async () => {
      reads++;
      if (mode === 'denied') throw Error('denied');
      return mode === 'empty' ? '' : 'cashuBtest';
    }};
    const source = fs.readFileSync('app/static/lightning-scan.js','utf8').replace(/^import QrScanner .*$/m, '');
    vm.runInNewContext(source, {
      document, QrScanner, Event, HTMLElement: Element, HTMLVideoElement: Element,
      HTMLButtonElement: Element, HTMLInputElement: Element, HTMLFormElement: Element,
      navigator: {clipboard, mediaDevices: {getUserMedia() {}}},
      window: {isSecureContext: true, setInterval() {}, addEventListener() {}}
    });
    assert.equal(reads, 0);
    assert.equal(button.hidden, false);
    await button.events.click();
    assert.ok(stopped);
    scan({data:'late camera value'});
    assert.equal(input.value, mode === 'success' ? 'cashuBtest' : 'prior');
    assert.equal(get('paste-status').textContent, mode === 'success' ? 'ready' : 'failed');
    if (mode === 'success') {
      assert.equal(get('scanner-payload').value, '');
      assert.equal(get('scanner-symbology').value, '');
    } else assert.ok(input.focused);
    assert.equal(button.disabled, false);
  });
}

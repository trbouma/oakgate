'use strict';
(() => {
  const box = document.querySelector('#nearby-refill');
  if (!box || !window.connectWalletNfc) return;
  const button = box.querySelector('button');
  const note = box.querySelector('p');
  let channel, pending, timer;
  function finish(saved) {
    clearTimeout(timer);
    note.textContent = saved ? 'Saved on SmartThing. Do not spend this copy again.' :
      'Delivery not confirmed. Check SmartThing before using or sending this token again.';
    pending = null;
    button.disabled = saved;
  }
  window.connectWalletNfc(port => {
    channel = port;
    port.postMessage('refill_probe');
  }, event => {
    if (event.data === 'oakgate-refill-v1') box.hidden = false;
    if (pending && typeof event.data === 'string' && event.data.startsWith(pending + ':')) {
      finish(event.data === pending + ':stored');
    }
  });
  button.addEventListener('click', () => {
    if (!channel || pending) return;
    pending = crypto.randomUUID();
    button.disabled = true;
    timer = setTimeout(() => finish(false), 155000);
    const token = document.querySelector('[data-receive-copy]').dataset.receiveCopy;
    channel.postMessage('refill:' + pending + ':' + button.dataset.credits + ':' + token);
    location.href = 'intent://refill/' + pending +
      '#Intent;scheme=oakgatereader;package=dev.safebox.oakgate.pilot.live;end';
  });
})();

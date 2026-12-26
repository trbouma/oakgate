'use strict';
(() => {
  const box = document.querySelector('#float-receive');
  if (!box || !window.connectWalletNfc) return;
  const button = box.querySelector('button'), note = box.querySelector('p');
  const receiveLabel = button.textContent;
  let port, ticket, pending, timer;
  async function post(path, data = {}) {
    const result = await fetch('/account/receive/float/' + path, {
      method: 'POST', redirect: 'error', cache: 'no-store',
      body: new URLSearchParams({csrf: box.dataset.csrf, ...data})
    });
    if (path === 'accept' && result.status === 400 && ticket) {
      // A damaged envelope must not trap the phone in cached retries.
      port?.postMessage('collect_done:' + ticket.public);
    }
    if (!result.ok) throw new Error();
    return result.json();
  }
  function reset(message) {
    clearTimeout(timer);
    ticket = pending = null;
    note.textContent = message;
    button.textContent = receiveLabel;
    button.disabled = false;
  }
  async function accept(packet) {
    clearTimeout(timer);
    note.textContent = box.dataset.confirming;
    try {
      const result = await post('accept', {ticket: ticket.ticket, packet});
      if (!result.confirmed) throw new Error();
      port?.postMessage('collect_done:' + ticket.public);
      reset(result.amount > 1 ? box.dataset.batch.replace('{count}', String(result.amount)) : box.dataset.received);
    } catch {
      reset(box.dataset.unconfirmed);
    }
  }
  window.connectWalletNfc(channel => {
    port = channel;
    port.postMessage('collect_probe');
  }, event => {
    if (event.data === 'oakgate-collect-v1') box.hidden = false;
    if (!pending || typeof event.data !== 'string' || !event.data.startsWith(pending + ':')) return;
    const value = event.data.slice(pending.length + 1);
    pending = null;
    if (value.startsWith('packet:')) accept(value.slice(7));
    else reset(box.dataset.interrupted);
  }, {
    probe: 'wallet_probe', ack: 'oakgate-wallet-v3',
    busy: () => button.disabled,
    disconnected() { port = null; box.hidden = true; }
  });
  button.addEventListener('click', async () => {
    if (!port || button.disabled) return;
    button.disabled = true;
    try {
      if (!ticket) {
        ticket = await post('start');
        if (ticket.resume) return accept('');
        note.textContent = box.dataset.exit;
        button.textContent = box.dataset.connect;
        button.disabled = false;
        return;
      }
      pending = crypto.randomUUID();
      timer = setTimeout(() => reset(box.dataset.retry), 155000);
      port.postMessage('collect:' + pending + ':' + ticket.public);
      location.href = 'intent://collect/' + pending +
        '#Intent;scheme=oakgatereader;package=dev.safebox.oakgate.pilot.live;end';
    } catch { reset(box.dataset.unavailable); }
  });
  window.addEventListener('pagehide', () => { port = null; reset(''); box.hidden = true; });
})();

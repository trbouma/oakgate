'use strict';
(() => {
  const path = '/account/cards/gifts';
  if (location.pathname !== path || !window.connectWalletNfc) return;
  const $ = id => document.getElementById('gift-' + id);
  const status = text => { $('status').textContent = text; };
  const funding = $('pilot').dataset.funding === '1';
  if (funding) {
    for (const node of $('controls').querySelectorAll('[data-deadline]')) {
      const end = new Date(Number(node.dataset.deadline) * 1000);
      node.textContent = (end <= Date.now() ? 'Expired ' : 'Active until ') + end.toLocaleString();
    }
  }
  const errors = {
    disabled: 'Turn on NFC and try again.',
    unsupported: 'Use an NFC phone and an NDEF-formatted card.',
    locked: 'This card is read-only.',
    small: 'This card has too little space.',
    occupied: 'This card contains other data. Nothing was overwritten.',
    mismatch: 'The card did not match. Verify the original card or use another blank card.',
    cancelled: 'Cancelled. If you tapped a card, verify it before trying another.',
    timeout: 'The request expired. Verify the card before trying again.',
    interrupted: 'The tap was interrupted. Verify the same card before trying another.'
  };
  // Leave the full native reader window inside the existing 45-second deadline.
  const launchMs = 15000, readerMs = 30000;
  let port, current, busy = false;
  async function post(action, fields) {
    const response = await fetch(path + '/' + action, {
      method: 'POST', cache: 'no-store', credentials: 'same-origin', redirect: 'error',
      body: new URLSearchParams({csrf: $('pilot').dataset.csrf, ...fields})
    });
    if (!response.ok) throw new Error('Gift request failed');
    return response.json();
  }
  function lock(value) {
    busy = value;
    $('controls').querySelectorAll('#gift-prepare,button[data-purpose],input').forEach(e => { e.disabled = value; });
  }
  function countdown(op) {
    if (current !== op || $('open').hidden) return;
    const left = op.launchBy - Date.now();
    if (left <= 0) return cancel('timeout');
    const seconds = Math.ceil(left / 1000);
    $('countdown').textContent = seconds + (seconds === 1 ? ' second' : ' seconds') + ' left to open NFC';
    op.tick = setTimeout(() => countdown(op), left - (seconds - 1) * 1000);
  }
  function clear() {
    const op = current;
    if (!op) return;
    current = null;
    clearTimeout(op.timer);
    clearTimeout(op.fallback);
    clearTimeout(op.tick);
    op.article.querySelectorAll('button[data-purpose]').forEach(b => { b.hidden = false; });
    op.payload = null;
    $('launch').hidden = true;
    try { port.postMessage('cancel:' + op.id); } catch {}
    return op;
  }
  function cancel(reason) {
    const op = clear();
    if (!op) return;
    if (op.fields.purpose !== 'fund') post('cancel', op.fields).catch(() => {});
    status(errors[reason] || errors.interrupted);
    lock(false);
  }
  async function receive(event) {
    if (event.data === 'oakgate-gift-v1' && $('controls').hidden) {
      $('controls').hidden = false;
      status('Android NFC ready. Keep the card away until your phone asks for it.');
      return;
    }
    if (!current?.launched || typeof event.data !== 'string' ||
        !event.data.startsWith(current.id + ':')) return;
    const result = event.data.slice(current.id.length + 1);
    if (Date.now() >= current.expires) return cancel('timeout');
    if (!/^gift_read:[A-Za-z0-9+/]{134}==$/.test(result)) return cancel(result);
    const op = clear();
    try {
      if (op.fields.purpose === 'fund') {
        status('Confirming transfers. Keep this page open…');
        const funded = await post('fund', {...op.fields, payload: result.slice(10)});
        if (funded.state !== 'active') throw new Error();
        op.article.querySelectorAll('button[data-purpose]').forEach(b => b.remove());
        status('Gift funded and active until ' + new Date(funded.deadline * 1000).toLocaleString());
        location.reload();
        return;
      }
      status('Card matched on your phone. Confirming with OakGate…');
      const reply = await post('finish', {...op.fields, payload: result.slice(10)});
      if (reply.state !== 'verified_inactive') throw new Error();
      op.article.querySelectorAll('button[data-purpose]').forEach(b => b.remove());
      if (funding) return location.reload();
      const message = 'OakGate confirmed this card. It remains inactive and unfunded.';
      op.article.append(document.createTextNode(message));
      $('pilot').insertBefore($('feedback'), $('controls'));
      status(message);
    } catch {
      if (op.fields.purpose === 'fund') {
        status('Funding not confirmed. Reload to check this gift before continuing. Do not create a replacement.');
        return;
      }
      status('Verification was not confirmed. Reload to check the gift before retrying.');
    } finally { lock(false); }
  }
  async function begin(article, purpose, trusted) {
    if (!port || busy) return;
    if (purpose === 'replace' && !confirm('Replace this gift’s unfinished credential? The previous one will stop working immediately, even if the new write fails.')) return;
    lock(true);
    const button = article.querySelector('button[data-purpose]');
    article.insertBefore($('feedback'), button);
    status('Getting NFC ready…');
    const fields = {gift: article.dataset.gift, generation: article.dataset.generation, purpose};
    try {
      const fund = purpose === 'fund';
      if (fund) fields.days = article.querySelector('[data-days]').value;
      const reply = await post(fund ? 'review' : 'begin', fields);
      if (fund) {
        const lines = reply.lines.map(q =>
          q.unit + ' · ' + q.mint + '\nGift ' + q.amount + ' · Fee ' + q.fee + ' · Total debit ' + q.debit +
          (q.state === 'approved' ? '' : q.state === 'confirmed' ? ' (already paid)' : ' (reconcile original)'));
        if (!confirm('Gift ' + fields.gift.slice(0, 8) + ' · ' + reply.days + ' days from activation\n\n' +
            lines.join('\n\n') + '\n\nAny unredeemed remainder expires. Automatic returns are pending. Tap the same card to approve funding?')) {
          status('Review cancelled. No new transfer requested.');
          return lock(false);
        }
      }
      if (!port) return;
      fields.generation = article.dataset.generation = String(reply.generation);
      fields.token = reply.token;
      if (purpose === 'write') {
        button.dataset.purpose = 'verify';
        button.textContent = 'Verify same card';
        const replace = button.cloneNode();
        replace.dataset.purpose = 'replace';
        replace.textContent = 'Replace card';
        article.append(replace);
      }
      const launchBy = Date.now() + launchMs;
      current = {article, fields, launchBy, id: crypto.randomUUID(), payload: reply.payload,
        expires: launchBy + readerMs, timer: setTimeout(() => cancel('timeout'), launchMs + readerMs)};
      article.querySelectorAll('button[data-purpose]').forEach(b => { b.hidden = true; });
      $('launch').hidden = false;
      if (trusted && !document.hidden && window.navigator?.userActivation?.isActive) {
        launch(current, true);
      } else showOpen(current);
    } catch {
      status('Could not start. Reload this page to check the gift.');
      lock(false);
    }
  }
  $('controls').addEventListener('click', event => {
    const button = event.target.closest('button[data-purpose]');
    if (button) begin(button.closest('article'), button.dataset.purpose, event.isTrusted);
  });
  function showOpen(op) {
    if (current !== op || document.hidden) return;
    clearTimeout(op.tick);
    $('countdown').hidden = false;
    $('open').hidden = false;
    status('Tap Open NFC. Keep the card away until your phone prompts you.');
    countdown(op);
    if (current !== op) return;
    $('feedback').scrollIntoView({block: 'center', behavior: 'instant'});
    $('open').focus({preventScroll: true});
  }
  function hideOpen(op) {
    clearTimeout(op.tick);
    clearTimeout(op.fallback);
    $('open').hidden = true;
    $('countdown').hidden = true;
  }
  // A successful handoff backgrounds the tab. Never reopen Android on return.
  addEventListener('visibilitychange', () => {
    if (document.hidden && current?.launched) hideOpen(current);
    else if (!document.hidden && current && !current.launched) showOpen(current);
  });
  function launch(op, direct) {
    if (Date.now() >= op.launchBy) return cancel('timeout');
    hideOpen(op);
    status('Opening OakGate NFC… Keep the card away until prompted.');
    if (!op.launched) {
      const action = ['verify', 'fund'].includes(op.fields.purpose) ? 'verify_gift:' : 'write_gift:';
      try { port.postMessage(action + op.id + ':' + op.payload); }
      catch { return cancel('interrupted'); }
      op.payload = null;
      op.launched = true;
    }
    // Chrome can silently ignore an intent after the asynchronous /begin.
    // A manual retry launches only the same ID, never a second credential.
    if (direct) op.fallback = setTimeout(() => showOpen(op), 1200);
    try {
      location.href = 'intent://gift/' + op.id + '#Intent;scheme=oakgatereader;package=dev.safebox.oakgate.pilot.live;end';
    } catch {
      clearTimeout(op.fallback);
      if (direct) showOpen(op);
      else cancel('interrupted');
    }
  }
  $('open').addEventListener('click', () => {
    if (current && !$('open').hidden && !document.hidden) launch(current, false);
  });
  $('cancel').addEventListener('click', () => cancel('cancelled'));
  $('prepare').addEventListener('click', async () => {
    if (busy || !port) return;
    $('pilot').insertBefore($('feedback'), $('controls'));
    const assets = [];
    for (const input of $('controls').querySelectorAll('input')) {
      if (!input.value && input.validity.valid) continue;
      const amount = Number(input.value);
      if (!input.reportValidity() || !Number.isSafeInteger(amount) || amount < 1)
        return status('Check the amounts and limits.');
      const {asset, mint, unit} = input.dataset;
      assets.push(asset === 'cash' ? {asset, amount} : {asset, amount, mint, unit});
    }
    if (!assets.length) return status('Enter at least one amount.');
    lock(true);
    status('Preparing an unfunded gift…');
    try {
      const key = 'oakgate.gift.request';
      const request_key = sessionStorage.getItem(key) || crypto.randomUUID();
      sessionStorage.setItem(key, request_key);
      await post('prepare', {request_key, assets: JSON.stringify(assets)});
      sessionStorage.removeItem(key);
      location.reload();
    } catch {
      status('Preparation did not finish. Check balances and retry with the same amounts.');
      lock(false);
    }
  });
  addEventListener('pagehide', () => {
    cancel('cancelled');
    port = null;
    $('controls').hidden = true;
  });
  window.connectWalletNfc(channel => {
    port = channel;
    channel.postMessage('gift_probe');
  }, receive, {
    probe: 'gift_probe', ack: 'oakgate-gift-v1',
    busy: () => !!(current || busy),
    disconnected() {
      port = null;
      $('controls').hidden = true;
      status('Reconnect OakGate Wallet to use Android NFC.');
    }
  });
})();

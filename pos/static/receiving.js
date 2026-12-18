'use strict';
(() => {
  const $ = id => document.getElementById(id);
  let signed, current, timer, tick, generation = 0, code = '', storageKey, loaded = false, working = false, celebrated = false;
  let nfcController, nfcTimer, nfcBusy = false, receiptState, nfcAttemptKey;
  // A draft is local only. Never store card credentials in sessionStorage.
  let draft = null, limits;
  const nfcSupported = () => !!window.posNativeNfc || (window.isSecureContext && typeof window.NDEFReader === 'function');
  function stopNFC() { if(nfcController)nfcController.abort(); nfcController=null; clearTimeout(nfcTimer); $('stop-pay-nfc').hidden=true; }
  const labels = {pending:'Waiting for payment', unavailable:'Checking payment status', preparing:'Preparing request…',
    detected:'Payment detected — confirming in background', complete:'Received', expired:'Request expired',
    review:'Receipt needs review. Check transactions in OakGate.', unconfirmed:'Preparation could not be confirmed. No new request was created by retrying.'};
  function stop() { generation++; clearTimeout(timer); clearInterval(tick); }
  function remember(value, attempted = false) {
    // Storage is required before submitting: reloads must retain the same idempotency key.
    if (value) sessionStorage.setItem(storageKey, JSON.stringify(attempted ? {request:value, attempted:true} : value));
    else sessionStorage.removeItem(storageKey);
    current = value;
  }
  function confetti() {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const layer = document.createElement('div'); layer.className = 'confetti'; layer.setAttribute('aria-hidden','true');
    for (let i=0;i<36;i++) { const piece=document.createElement('i'); layer.append(piece); }
    document.body.append(layer); setTimeout(() => layer.remove(), 2400);
  }
  function qr(svg) {
    // Accept only the server's QR path geometry; never insert arbitrary markup.
    const parsed = new DOMParser().parseFromString(svg, 'image/svg+xml');
    const root = parsed.documentElement;
    if (root.localName !== 'svg') throw new Error('QR unavailable. Check this request again.');
    const safe = document.createElementNS('http://www.w3.org/2000/svg','svg');
    const view = root.getAttribute('viewBox');
    if (!view || !/^[\d.\s-]+$/.test(view)) throw new Error('QR unavailable.');
    safe.setAttribute('viewBox',view); safe.setAttribute('role','img'); safe.setAttribute('aria-label','Payment request QR code');
    for (const path of root.querySelectorAll('path')) {
      const d = path.getAttribute('d');
      if (!d || !/^[MmLlHhVvZz\d.,\s-]+$/.test(d)) throw new Error('QR unavailable.');
      const el=document.createElementNS(safe.namespaceURI,'path'); el.setAttribute('d',d); el.setAttribute('fill','#000'); safe.append(el);
    }
    $('qr-copy').replaceChildren(safe);
  }
  function display(result) {
    receiptState=result.state;
    $('show-qr').hidden=true;
    $('new-request').className='';
    $('pay-nfc').hidden=!nfcSupported() || !result.code && !code || result.state!=='pending' || nfcBusy || nfcAttemptKey===current?.request_key;
    if(result.state!=='pending')stopNFC();
    $('receive-form').hidden=true; $('receipt').hidden=false;
    $('receipt-status').textContent=labels[result.state] || labels.unavailable;
    if (result.code && result.code !== code) { qr(result.qr); code=result.code; }
    $('receipt-name').textContent=result.display_name || 'Your request';
    $('receipt-amount').textContent=result.amount ? `${Number(result.amount).toLocaleString()} ${result.display_unit}` : '';
    const received=['detected','complete'].includes(result.state);
    if(received) $('pay-nfc-status').textContent='';
    const ended=received || ['review','expired','unconfirmed'].includes(result.state);
    $('receipt-code').hidden=nfcBusy || !code || received || nfcAttemptKey===current?.request_key;
    $('new-request').textContent=ended ? 'New request' : 'Cancel';
    $('cancel-note').hidden=received;
    if (ended) {
      stop(); $('poll-progress').hidden=true;
      $('retry-request').hidden=received || result.state === 'expired';
      if (received && !celebrated) { confetti(); celebrated=true; }
    }
    return ended;
  }
  function polling() {
    stop(); const run=generation, end=Date.now()+120000;
    $('poll-progress').hidden=false; $('retry-request').hidden=true;
    function progress() {
      const remaining=Math.max(0, Math.ceil((end-Date.now())/1000));
      $('poll-bar').value=120-remaining;
      $('poll-note').textContent=`Checking for ${Math.floor(remaining/60)}:${String(remaining%60).padStart(2,'0')} remaining`;
      if (!remaining) { stop(); $('poll-note').textContent='Checking paused. Payments continue to settle in the background.'; $('retry-request').hidden=false; }
    }
    tick=setInterval(progress,250); progress();
    async function poll() {
      try {
        const result=await signed('receipt',{request_key:current.request_key});
        if (run !== generation) return;
        if (display(result)) return;
      } catch (_) {
        if (run !== generation) return;
        $('receipt-status').textContent=labels.unavailable;
      }
      if (run===generation) timer=setTimeout(poll,1000);
    }
    timer=setTimeout(poll,1000);
  }
  async function work(action) {
    if (working) return;
    working=true; $('receive-form').setAttribute('aria-busy','true'); $('error').textContent='';
    const controls=[...$('terminal').querySelectorAll('button,select,input')];
    const prior=controls.map(el=>el.disabled); controls.forEach(el=>el.disabled=true);
    try { await action(); } catch(error) { $('error').textContent=error.message || 'Please try again.'; }
    finally { controls.forEach((el,i)=>el.disabled=prior[i]); $('receive-form').removeAttribute('aria-busy'); working=false; }
  }
  async function options() {
    const config=await signed('receive-config',{});
    limits=config;
    $('asset').replaceChildren(); $('currency').replaceChildren();
    if (config.cash_enabled) { const o=new Option('Cash',''); o.dataset.unit='sats'; $('asset').add(o); }
    for (const a of config.assets) { const o=new Option(`${a.display_name} · ${a.display_unit}`,a.id); o.dataset.unit=a.display_unit; $('asset').add(o); }
    for (const c of config.currencies) { const o=new Option(`${c.code} · ${c.description}`,c.code); o.dataset.symbol=c.symbol; o.dataset.rate=c.fiat_per_btc; $('currency').add(o); }
    const sats=new Option('SATS','SATS'); sats.dataset.symbol='sats'; $('currency').add(sats);
    $('currency').value=config.currencies.some(c=>c.code===config.currency) ? config.currency : 'SATS';
    if (!loaded) {
      await new Promise((resolve,reject)=>{const script=document.createElement('script');script.src='/shared/receive-keypad.js';script.onload=resolve;script.onerror=()=>reject(new Error('Keypad could not load. Reload this page.'));document.head.append(script);});
      loaded=true;
    } else $('asset').dispatchEvent(new Event('change'));
    $('create-request').disabled=!$('asset').options.length;
    if (config.clear_unavailable) $('error').textContent='Clear assets are temporarily unavailable. Refresh to try again.';
  }
  async function submitExisting(choice) {
    stop(); code=''; display({state:'preparing'}); $('receipt-code').hidden=true;
    const run=generation;
    try {
      const result=await signed('receive',current);
      if (run!==generation) return;
      if (choice && result.state==='pending' && (result.request_key!==current.request_key ||
          Number(result.amount)!==choice.units || result.display_unit!==choice.unit || !result.code)) {
        throw new Error('The payment request does not match the displayed sale.');
      }
      if (!display(result)) polling();
      return result;
    } catch(error) {
      if (run!==generation) return;
      if (choice) $('pay-nfc-status').textContent='No card payment sent. Check the request before tapping again.';
      $('receipt-status').textContent='Request not confirmed. Check this request again to safely retry.';
      $('retry-request').hidden=false; $('poll-progress').hidden=true;
      throw error;
    }
  }
  function choosePayment(request) {
    const {amount,asset,currency,quoted_rate}=request;
    const converted=!asset && currency && currency!=='SATS';
    // Same decimal rounding as the shared keypad. The server rechecks the quote.
    const units=converted ? Number(receiveSats(amount,quoted_rate)) : Number(amount);
    const min=asset ? 1 : (limits.cash_min ?? 1);
    const max=asset ? limits.clear_max : limits.cash_max;
    if ((!converted && !/^[1-9][0-9]{0,12}$/.test(amount)) ||
        !Number.isSafeInteger(units) || units<min || units>max) {
      throw new Error('Enter a valid amount within the receiving limits.');
    }
    const selected=asset ? $('asset').selectedOptions[0] : null;
    const unit=asset ? selected.dataset.unit : 'sats';
    draft={request,units,unit};
    receiptState='choosing';
    $('receive-form').hidden=true;
    $('receipt').hidden=false;
    $('receipt-name').textContent=asset ? selected.text : 'Cash';
    $('receipt-amount').textContent=units.toLocaleString()+' '+unit;
    $('receipt-status').textContent=(converted ? amount+' '+currency+' · ' : '')+'How would you like to receive payment?';
    $('receipt-code').hidden=true;
    $('cancel-note').hidden=true;
    $('poll-progress').hidden=true;
    $('retry-request').hidden=true;
    $('show-qr').hidden=false;
    $('pay-nfc').hidden=false;
    $('new-request').textContent='Back to amount';
    $('new-request').className='quiet';
  }
  $('receive-form').addEventListener('submit',event=>{
    event.preventDefault();
    if (draft || current) return;
    work(async()=>{
      const form=$('receive-form');
      const request={request_key:crypto.randomUUID(), amount:form.elements.amount.value,
        asset:form.elements.asset.value, currency:form.elements.currency.value, quoted_rate:form.elements.quoted_rate.value};
      if (nfcSupported()) return choosePayment(request);
      remember(request);
      await submitExisting();
    });
  });
  $('show-qr').addEventListener('click',()=>work(async()=>{
    if (!draft) return;
    stopNFC();
    $('pay-nfc-status').textContent='';
    remember(draft.request);
    draft=null;
    await submitExisting();
  }));
  $('retry-request').addEventListener('click',()=>work(submitExisting));
  $('refresh-options').addEventListener('click',()=>work(options));
  $('new-request').addEventListener('click',()=>{
    if (working) return;
    stopNFC(); $('pay-nfc-status').textContent='';
    if (draft) {
      draft=null;
      $('receipt').hidden=true;
      $('receive-form').hidden=false;
      $('error').textContent='';
      return;
    }
    nfcAttemptKey=null;
    stop(); celebrated=false; remember(null); code=''; $('qr-copy').replaceChildren(); $('receipt').hidden=true; $('receive-form').hidden=false;
    $('amount').value=''; $('amount').dispatchEvent(new Event('input')); $('error').textContent='';
  });
  $('qr-copy').addEventListener('click', async()=>{
    try { await navigator.clipboard.writeText(code); $('copy-note').textContent='Copied.'; }
    catch (_) { $('copy-note').textContent='Copy unavailable. Scan the QR code instead.'; }
  });
  $('pay-nfc').addEventListener('click',async()=>{
    const choice=draft;
    const requestKey=(choice?.request || current)?.request_key;
    if(working || nfcBusy || nfcController || !requestKey || nfcAttemptKey===requestKey ||
       (!choice && receiptState!=='pending'))return;
    if(!nfcSupported()){
      $('pay-nfc-status').textContent='NFC unavailable. Use the QR code instead.';
      return;
    }
    const controller=new AbortController(); nfcController=controller;
    const reader=window.posNativeNfc?.reader('payment',$('receipt-amount').textContent) ?? new window.NDEFReader();
    $('pay-nfc-status').textContent='Tap a card issued by this OakGate home to pay the displayed amount. No PIN is requested.';
    $('stop-pay-nfc').hidden=false;
    nfcTimer=setTimeout(()=>{stopNFC();$('pay-nfc-status').textContent='Card reading timed out.';},30000);
    reader.onreading=event=>{
      if(nfcController!==controller || working || nfcAttemptKey===requestKey)return;
      if(choice ? draft!==choice : current?.request_key!==requestKey || receiptState!=='pending')return;
      const records=event.message?.records, record=records?.[0]; stopNFC();
      if(records?.length!==1 || record.recordType!=='mime' || !['application/vnd.oakgate.card','application/vnd.oakgate.gift'].includes(record.mediaType) || !record.data || record.data.byteLength<100 || record.data.byteLength>400){
        $('pay-nfc-status').textContent='This is not an OakGate payment card.';return;
      }
      const bytes=new Uint8Array(record.data.buffer,record.data.byteOffset,record.data.byteLength);
      // Native reads use the card MIME for either credential. Validate the
      // public framing before requesting an invoice. Only OakGate authenticates it.
      const prefix=String.fromCharCode(...bytes.slice(0,4));
      const originLength=bytes[4]*256+bytes[5];
      const gift=prefix==='OGG1' && bytes.length===100;
      const personal=record.mediaType==='application/vnd.oakgate.card' &&
        ['OGC1','OGC2'].includes(prefix) && originLength>0 && originLength<=200 &&
        bytes.length===98+originLength+(prefix==='OGC2' ? 63 : 0);
      if(!gift && !personal){
        $('pay-nfc-status').textContent='This is not an OakGate payment card.';return;
      }
      const payload=btoa(String.fromCharCode(...bytes));
      nfcBusy=true;
      work(async()=>{
        if (choice) {
          remember(choice.request);
          draft=null;
          $('pay-nfc-status').textContent='Card read. Preparing payment…';
          const receipt=await submitExisting(choice);
          if (receipt?.state!=='pending' || document.hidden) {
            $('pay-nfc-status').textContent='Card not charged. Check the request before continuing.';
            return;
          }
        }
        remember(current,true);
        nfcAttemptKey=requestKey;
        $('pay-nfc').hidden=true;
        $('receipt-code').hidden=true;
        $('pay-nfc-status').textContent='Processing card payment…';
        try {
          const result=await signed('card-pay',{request_key:requestKey,card_payload:payload});
          if(result.state==='no-credits' || result.state==='insufficient-balance') {
            // No attempt was reserved. Keep the original receipt for another card.
            remember(current);
            nfcAttemptKey=null;
            if(receiptState==='pending'){
              const reason=result.state==='no-credits'
                ? 'This card has no credits of this type.'
                : 'This card has insufficient funds for this amount.';
              $('pay-nfc-status').textContent=reason+' No payment was sent. Use another card or cancel to change the request.';
            }else{
              $('pay-nfc-status').textContent='';
            }
          } else if(result.state==='submitted') {
            $('pay-nfc-status').textContent='Payment sent — confirming receipt.';
            polling();
          } else {
            $('pay-nfc-status').textContent=result.state==='processing' ? 'Payment is processing. Do not tap another card.' : 'Payment needs review. Check the paying wallet before another payment.';
          }
        } catch(error) {
          if(error.code==='same-wallet') {
            // This rejection happens before reservation or debit. The original
            // receipt remains usable, so permit a different card without a new invoice.
            remember(current);
            nfcAttemptKey=null;
            $('pay-nfc-status').textContent='This card belongs to the receiving wallet. Use a different card. No payment was sent.';
          } else {
            $('pay-nfc-status').textContent='Card payment could not be confirmed. Check the paying wallet before trying another payment.';
          }
        }
      }).finally(()=>{
        nfcBusy=false;
        if (nfcAttemptKey!==requestKey && receiptState==='pending' && code) {
          $('pay-nfc').hidden=!nfcSupported();
          $('receipt-code').hidden=false;
        }
      });
    };
    reader.onreadingerror=()=>{if(nfcController===controller){stopNFC();$('pay-nfc-status').textContent='Could not read the card. Try tapping again.';}};
    try {await reader.scan({signal:controller.signal});}
    catch(_){if(nfcController===controller){stopNFC();$('pay-nfc-status').textContent='NFC unavailable. Check browser permissions or use QR instead.';}}
  });
  $('stop-pay-nfc').addEventListener('click',()=>{stopNFC();$('pay-nfc-status').textContent='Card reading stopped.';});
  addEventListener('pagehide',()=>{stop();stopNFC();});
  // Stop hardware access when leaving the page or ending the terminal session.
  if(document.addEventListener){
    document.addEventListener('visibilitychange',()=>{if(document.hidden && !window.posNativeNfc?.pending('payment'))stopNFC();});
    document.addEventListener('pos-session-end',()=>{stopNFC();stop();});
  }
  window.startPOSReceiving=async (caller, terminal)=>{
    signed=caller; storageKey='oakgate-pos-request:'+terminal;
    await options();
    const saved=sessionStorage.getItem(storageKey);
    if (saved) {
      const entry=JSON.parse(saved);
      current=entry.request || entry;
      if (entry.attempted) {
        nfcAttemptKey=current.request_key;
        $('pay-nfc-status').textContent='Card payment attempted. Check the receipt before another payment.';
      }
      await work(submitExisting);
    }
  };
})();

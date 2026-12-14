'use strict';
(() => {
  const $=id=>document.getElementById(id);
  let port=null;
  const supported=()=>isSecureContext && (!!port || typeof window.NDEFReader==='function');
  $('issue-card').hidden=!supported();
  const MIME='application/vnd.oakgate.card';
  let signed, storageKey, requestKey, prepared, active, timer, generation=0, busy=false, state='', deadline=0;
  function message(text){$('card-status').textContent=text;}
  function controls(){
    $('card-write').disabled=!supported() || !prepared || !!active || busy || !$('card-overwrite').checked;
    $('card-read').disabled=!supported() || !prepared || !!active || busy;
    $('card-prepare').disabled=busy;
    $('card-cancel').disabled=busy || !!active;
    $('card-refresh').disabled=busy || !!active;
    $('card-stop').hidden=!active;
    // Do not let the generic session controls race hardware verification.
    $('logout').disabled=!!active || busy;
  }
  function stopHardware(text){
    if(!active)return;
    const op=active; active=null;
    if(op.id && port)port.postMessage('cancel:'+op.id);
    clearTimeout(op.timer); op.controller.abort();
    $('card-overwrite').checked=false;
    if(text)message(text);controls();
  }
  function stopPoll(){generation++;clearTimeout(timer);}
  function drawQR(source){
    const root=new DOMParser().parseFromString(source,'image/svg+xml').documentElement;
    const view=root.getAttribute('viewBox');
    if(root.localName!=='svg' || !view || !/^[\d.\s-]+$/.test(view))throw Error('Pairing QR unavailable.');
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox',view);svg.setAttribute('role','img');svg.setAttribute('aria-label','Wallet pairing QR code');
    for(const path of root.querySelectorAll('path')){
      const d=path.getAttribute('d');if(!d || !/^[MmLlHhVvZz\d.,\s-]+$/.test(d))throw Error('Pairing QR unavailable.');
      const el=document.createElementNS(svg.namespaceURI,'path');el.setAttribute('d',d);el.setAttribute('fill','#000');svg.append(el);
    }
    $('card-qr').replaceChildren(svg);
  }
  function render(result){
    state=result.state;deadline=result.expires*1000;
    $('card-pair-code').textContent=result.pair_code || '';
    $('card-wallet').textContent=result.wallet_label ? `Wallet: ${result.wallet_label}` : '';
    $('card-qr').hidden=state!=='waiting';
    $('card-prepare').hidden=state!=='approved';
    $('card-hardware').hidden=state!=='prepared';
    $('card-refresh').hidden=['issued','cancelled','expired','revoked'].includes(state);
    $('card-cancel').textContent=state==='issued'?'Done':'Cancel pairing';
    const labels={waiting:'Scan this code with the OakGate wallet that will own the card. Compare the pairing code and approve.',
      pin_pending:'Waiting for the wallet holder to save their private PIN.',
      approved:'Wallet approved. Check the wallet label, then prepare its card.',prepared:'Card prepared. Confirm the intended card, then write it. If a write was interrupted, read it back first.',
      issued:'Card paired and verified. You can now remove it.',cancelled:'Pairing cancelled.',expired:'Pairing expired. Start a new pairing.',revoked:'Card revoked. Start a new pairing.'};
    message(labels[state] || 'Check pairing status.');
    const link=$('card-approve-here');
    link.hidden=true;
    link.href='';
    if(state==='waiting'){
      drawQR(result.qr);
      if(port && /^https:\/\/oakgate\.safebox\.dev\/account\/cards\/pair#ogpair1\.[a-f0-9]{32}\.[A-Za-z0-9_-]{43}$/.test(result.pair_url)){
        link.href=result.pair_url;
        link.hidden=false;
      }
    }
    prepared=state==='prepared'?result.payload:null;
    if(state==='issued'){sessionStorage.removeItem(storageKey);stopPoll();}
    controls();
  }
  async function operation(op,extra={}){
    return signed(op,{request_key:requestKey,...extra});
  }
  async function work(fn){
    if(busy || active)return;
    busy=true;controls();
    try {await fn();} catch(error){message(error.message || 'Could not confirm pairing. Check status before writing again.');$('card-refresh').hidden=false;}
    finally{busy=false;controls();}
  }
  function poll(){
    stopPoll();const run=generation;
    async function check(){
      if(run!==generation)return;
      if(deadline && Date.now()>=deadline){render({state:'expired'});return;}
      try{
        const result=await operation('card-status');
        if(run!==generation)return;
        render(result);
        if(!['waiting','pin_pending'].includes(result.state))return;
      }catch(_){if(run!==generation)return;message('Checking for wallet approval…');$('card-refresh').hidden=false;}
      timer=setTimeout(check,2000);
    }
    timer=setTimeout(check,2000);
  }
  async function open(){
    $('pos-payments').hidden=true;$('card-issuance').hidden=false;
    if(!supported()){message('Writing needs a compatible NFC-enabled browser over HTTPS, such as Chrome on Android.');$('card-refresh').hidden=true;return;}
    if(!requestKey){const candidate=crypto.randomUUID();sessionStorage.setItem(storageKey,candidate);requestKey=candidate;}
    message('Preparing pairing code…');
    const result=await operation('card-start');render(result);
    if(['waiting','pin_pending'].includes(result.state))poll();
  }
  $('issue-card').addEventListener('click',()=>work(open));
  $('card-prepare').addEventListener('click',()=>work(async()=>{stopPoll();render(await operation('card-prepare'));}));
  $('card-refresh').addEventListener('click',()=>work(async()=>{
    const result=await operation('card-start');render(result);if(['waiting','pin_pending'].includes(result.state))poll();
  }));
  $('card-cancel').addEventListener('click',()=>work(async()=>{
    stopPoll();
    if(requestKey && !['issued','expired','revoked'].includes(state))await operation('card-cancel');
    sessionStorage.removeItem(storageKey);requestKey=null;prepared=null;state='';
    $('card-approve-here').href='';
    $('card-qr').replaceChildren();$('card-issuance').hidden=true;$('pos-payments').hidden=false;
    $('card-overwrite').checked=false;
  }));
  // Chrome hands the verified app a port for this document. A card never
  // travels in the launch intent, which only correlates a foreground action.
  let candidate=null;
  addEventListener('message',event=>{
    if(!isSecureContext || window.top!==window || location.origin!=='https://pos.oakgate.safebox.dev'
       || event.origin!=='android-app://pos.oakgate.safebox.dev'
       || event.ports?.length!==1 || port || (event.data && event.data!=='oakgate-pos-nfc-v1'))return;
    candidate?.close();
    const channel=candidate=event.ports[0];
    channel.onmessage=reply=>{
      if(candidate!==channel || reply.data!=='oakgate-pos-nfc-v1')return;
      connect(channel);
    };
    channel.postMessage('pos_probe');
    setTimeout(()=>{if(candidate===channel)channel.postMessage('pos_probe');},500);
  });
  function connect(channel){
    port=channel;
    candidate=null;
    port.onmessage=onNative;
    port.postMessage('pos_ready');
    $('issue-card').hidden=false;
    $('card-write').textContent='Write with Android';
    $('card-read').textContent='Read back and verify with Android';
    controls();
    if(requestKey && !state && signed && !busy)void work(open);
  }

  function nativeAction(op,action){
    if(Date.now()>=deadline || !prepared || prepared.length>536){
      stopHardware('Check pairing status before continuing.');return;
    }
    op.id=crypto.randomUUID();
    op.action=action;
    op.expected=prepared;
    message(action==='write'?'Confirm the overwrite in OakGate POS, then tap the card.':'Tap the written card again.');
    port.postMessage(action+':'+op.id+':'+op.expected);
    location.href='intent://card/'+op.id+'#Intent;scheme=oakgatepos;package=dev.safebox.oakgate.pos;end';
  }

  // Adapt one purpose-bound native read to the existing Web NFC callbacks.
  // Keep the receipt, proof request and balance approval in their original flows.
  let reading=null;
  function cancelRead(){
    const op=reading;
    if(!op)return;
    reading=null;
    clearTimeout(op.timer);
    op.signal.removeEventListener('abort',op.abort);
    port?.postMessage('cancel:'+op.id);
  }
  function readError(){
    const op=reading;
    cancelRead();
    op?.reader.onreadingerror();
  }
  function deliverRead(){
    const op=reading;
    if(!op?.result || document.hidden)return;
    if(Date.now()>=op.expires || op.signal.aborted)return readError();
    const prefix=op.purpose+':';
    if(!op.result.startsWith(prefix))return readError();
    const encoded=op.result.slice(prefix.length);
    let bytes;
    try{
      if(encoded.length>536)throw Error();
      const raw=atob(encoded);
      if(raw.length<100 || raw.length>400 || btoa(raw)!==encoded)throw Error();
      bytes=Uint8Array.from(raw,c=>c.charCodeAt(0));
    }catch{return readError();}
    cancelRead();
    op.reader.onreading({message:{records:[{recordType:'mime',mediaType:MIME,data:new DataView(bytes.buffer)}]}});
  }
  function installReader(){
    window.posNativeNfc={
      pending:purpose=>reading?.purpose===purpose,
      reader(purpose,label){
        return {scan({signal}){
          if(!port || signal.aborted || reading || active || document.hidden ||
              !['payment','balance','record'].includes(purpose) || !label || label.length>200)throw Error();
          const id=crypto.randomUUID();
          const op={id,purpose,signal,reader:this,expires:Date.now()+30000,abort:cancelRead};
          reading=op;
          signal.addEventListener('abort',op.abort,{once:true});
          op.timer=setTimeout(()=>{if(reading===op)readError();},30000);
          port.postMessage(purpose+':'+id+':'+label);
          location.href='intent://card/'+id+'#Intent;scheme=oakgatepos;package=dev.safebox.oakgate.pos;end';
        }};
      }
    };
    $('pay-nfc').textContent='Pay with Android NFC';
    $('record-nfc').textContent='Request with Android NFC';
    $('available-balance').textContent='Available Balance · Android NFC';
    $('available-balance').hidden=false;
  }

  async function onNative(event){
    if(event.data==='pos_reads_v1' && port){installReader();return;}
    if(reading && typeof event.data==='string' && event.data.startsWith(reading.id+':')){
      if(!reading.result)reading.result=event.data.slice(reading.id.length+1);
      deliverRead();
      return;
    }
    const op=active;
    if(!op?.id || typeof event.data!=='string' || !event.data.startsWith(op.id+':'))return;
    const result=event.data.slice(op.id.length+1);
    if(Date.now()>=op.expires || Date.now()>=deadline || prepared!==op.expected){
      stopHardware('Session expired. Check pairing status before continuing.');return;
    }
    if(op.action==='write' && result==='written'){
      stopHardware('Write completed. Remove the card, then choose Read back and verify with Android and tap it again.');
      return;
    }
    if(op.action==='verify' && result==='verified:'+op.expected){
      const encoded=result.slice('verified:'.length);
      stopHardware('Card read. Confirming pairing…');
      await work(async()=>render(await operation('card-verify',{card_payload:encoded})));
      return;
    }
    const errors={
      disabled:'Enable NFC on this device and try again.',
      unsupported:'Use an NDEF-formatted card such as a writable NTAG215.',
      small:'Not enough space. Use a larger NDEF card.',
      locked:'This card is read-only.',
      mismatch:'This is not the prepared card. Nothing was submitted.',
      cancelled:'NFC cancelled. Read the card before retrying a write.'
    };
    stopHardware(Object.hasOwn(errors,result)?errors[result]:'Operation interrupted. Read the card before retrying a write.');
  }
  function begin(){
    if(!supported() || reading || active || busy || !prepared)return null;
    const op={controller:new AbortController(),expires:Date.now()+30000};active=op;
    op.timer=setTimeout(()=>{if(active===op)stopHardware('NFC timed out. Read the card before retrying a write.');},30000);
    controls();return op;
  }
  $('card-overwrite').addEventListener('change',controls);
  $('card-write').addEventListener('click',async()=>{
    if(!$('card-overwrite').checked)return;
    const op=begin();if(!op)return;
    try{
      if(port)return nativeAction(op,'write');
      const bytes=Uint8Array.from(atob(prepared),c=>c.charCodeAt(0));
      if(bytes.length<100 || bytes.length>400)throw Error('Invalid card payload');
      message('Present the intended card and hold it steady. Its existing contents will be replaced.');
      await new window.NDEFReader().write({records:[{recordType:'mime',mediaType:MIME,data:bytes}]},{overwrite:true,signal:op.controller.signal});
      if(active===op)stopHardware('Write completed. Remove the card, then choose Read back and verify and tap it again.');
    }catch(_){if(active===op)stopHardware('Write was not confirmed. Read the card before retrying; check NFC permission and card capacity.');}
  });
  $('card-read').addEventListener('click',async()=>{
    const op=begin();if(!op)return;
    try{
      if(port)return nativeAction(op,'verify');
      const reader=new window.NDEFReader();
      reader.onreading=async({message:read})=>{
        if(active!==op)return;
        const records=read?.records,record=records?.[0];
        if(records?.length!==1 || record.recordType!=='mime' || record.mediaType!==MIME || !record.data || record.data.byteLength<100 || record.data.byteLength>400){stopHardware('This is not the prepared OakGate card. Nothing was submitted.');return;}
        const bytes=new Uint8Array(record.data.buffer,record.data.byteOffset,record.data.byteLength);
        const encoded=btoa(String.fromCharCode(...bytes));
        if(encoded!==prepared){stopHardware('This card does not match the prepared credential. Nothing was submitted.');return;}
        stopHardware('Card read. Confirming pairing…');
        await work(async()=>render(await operation('card-verify',{card_payload:encoded})));
      };
      reader.onreadingerror=()=>{if(active===op)stopHardware('Card could not be read. Remove it and try again.');};
      message('Tap the written card to read back and verify it.');
      await reader.scan({signal:op.controller.signal});
    }catch(_){if(active===op)stopHardware('NFC reading could not start. Check browser permissions and device support.');}
  });
  $('card-stop').addEventListener('click',()=>stopHardware('NFC cancelled. Read the card before retrying a write.'));
  const suspend=()=>{stopPoll();stopHardware('NFC paused. Read the card before retrying a write.');};
  addEventListener('pagehide',()=>{
    suspend();
    cancelRead();
    delete window.posNativeNfc;
    candidate?.close();
    candidate=null;
    port?.close();
    port=null;
    prepared=null;
    $('card-approve-here').href='';
  });
  document.addEventListener('visibilitychange',()=>{
    if(!document.hidden)deliverRead();
    if(document.hidden){
      if(!active?.id)suspend();
    }else if(requestKey && !busy && !active && ['waiting','pin_pending'].includes(state)){
      poll();
    }
  });
  document.addEventListener('pos-session-end',()=>{cancelRead();suspend();});
  window.refreshPOSCardControls=controls;
  window.startPOSCards=async(call,terminal)=>{
    signed=call;storageKey='oakgate-pos-card:'+terminal;requestKey=sessionStorage.getItem(storageKey);
    if(requestKey && supported())await work(open);
  };
})();

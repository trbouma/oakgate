'use strict';
(() => {
 const form=document.querySelector('[data-record-card]');if(!form)return;
 const button=form.querySelector('button'),status=form.querySelector('[role="status"]');
 button.hidden=!(isSecureContext && typeof window.NDEFReader==='function');
 let active=null,timer,port=null,pending=null;
 // Chrome can dispatch beforeunload for the external reader intent.
 // Exempt only its first navigation, never the whole read or share.
 form.consumeReaderLaunch=()=>{
   if(!pending || !pending.launchUntil)return false;
   const until=pending.launchUntil;
   pending.launchUntil=0;
   return Date.now()<until;
 };
 function cancel(){
   if(!pending)return;
   port.postMessage('cancel:'+pending.id);
   pending=null;
   stop();
 }
 function fail(){cancel();status.textContent=button.dataset.error;}
 function receive(event){
   const request=pending;
   if(!request || typeof event.data!=='string' || !event.data.startsWith(request.id+':'))return;
   const payload=window.walletCardPayload(event.data.slice(request.id.length+1));
   if(!payload || Date.now()>=request.expires)return fail();
   if(document.hidden){request.payload=payload;return;}
   review(request,payload);
 }
 function review(request,payload){
   if(pending!==request || Date.now()>=request.expires)return fail();
   pending=null;
   clearTimeout(timer);
   form.elements.card.value=payload;
   form.requestSubmit();
 }
 function stop(){if(active)active.abort();active=null;clearTimeout(timer);button.disabled=false;}
 button.addEventListener('click',async()=>{
  if(active || pending || button.disabled)return;
  if(port){
   const id=crypto.randomUUID();
   pending={id,expires:Date.now()+30000};
   button.disabled=true;
   status.textContent=button.dataset.prompt;
   timer=setTimeout(fail,30000);
   port.postMessage('read_record:'+id);
   pending.launchUntil=Date.now()+1800;
   try{window.launchWalletNfc(id);}catch{fail();}
   return;
  }
  const controller=new AbortController();active=controller;button.disabled=true;
  status.textContent=button.dataset.prompt;
  timer=setTimeout(()=>{if(active===controller){stop();status.textContent=button.dataset.error;}},30000);
  try {
   const reader=new window.NDEFReader();
   reader.onreading=({message})=>{
    if(active!==controller)return;
    const records=message?.records,r=records?.[0];stop();
    if(records?.length!==1 || r.recordType!=='mime' || r.mediaType!=='application/vnd.oakgate.card' || !r.data || r.data.byteLength<100 || r.data.byteLength>400){status.textContent=button.dataset.error;return;}
    form.elements.card.value=btoa(String.fromCharCode(...new Uint8Array(r.data.buffer,r.data.byteOffset,r.data.byteLength)));
    button.disabled=true;form.requestSubmit();
   };
   reader.onreadingerror=()=>{if(active===controller){stop();status.textContent=button.dataset.error;}};
   await reader.scan({signal:controller.signal});
  } catch(_){if(active===controller){stop();status.textContent=button.dataset.error;}}
 });
 const original=button.textContent;
 addEventListener('pagehide',()=>{
   cancel();stop();port=null;form.elements.card.value='';
   button.textContent=original;
   button.hidden=!(isSecureContext && typeof window.NDEFReader==='function');
 });
 document.addEventListener('visibilitychange',()=>{
   if(pending)pending.launchUntil=0;
   if(document.hidden){if(!pending)stop();}
   else if(pending?.payload)review(pending,pending.payload);
 });
 if(window.connectWalletNfc && /^\/account\/record-shares\/[^/]+$/.test(location.pathname)){
   window.connectWalletNfc(channel=>{
     port=channel;
     button.hidden=false;
     button.textContent=button.dataset.android;
   }, receive, {
     busy:()=>!!(pending || active),
     disconnected(){
       port=null;
       button.textContent=original;
       button.hidden=typeof window.NDEFReader!=='function';
     }
  });
 }
})();

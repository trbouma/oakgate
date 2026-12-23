'use strict';
(() => {
 const $=id=>document.getElementById(id),button=$('send-card-read');if(!button)return;
 button.hidden=!(isSecureContext && typeof window.NDEFReader==='function');
 let active=null,timer,pending=null;
 const status=text=>$('send-card-status').textContent=text;
 function stop(){if(active){active.abort();active=null;}clearTimeout(timer);button.disabled=false;}
 function reset(){stop();$('send-card-payload').value='';$('address').disabled=false;$('address').required=true;$('send-card-cancel').hidden=true;status('');}
 button.addEventListener('click',async()=>{
  if(active)return;reset();
  if(!isSecureContext || typeof window.NDEFReader!=='function'){status('Card reading requires a compatible NFC-enabled browser, such as Chrome on Android. You can still use a payment address.');return;}
  const controller=new AbortController();active=controller;button.disabled=true;$('send-card-cancel').hidden=false;
  timer=setTimeout(()=>{if(active===controller){reset();status('Card reading timed out. Try again.');}},30000);
  const reader=new window.NDEFReader();
  reader.onreading=({message})=>{
   if(active!==controller)return;
   const records=message?.records,r=records?.[0];stop();
   const gift=records?.length===1 && r.recordType==='mime' && r.mediaType==='application/vnd.oakgate.gift'
     && r.data?.byteLength===100 && r.data.getUint32(0)===0x4f474731;
   if(!gift && (records?.length!==1 || r.recordType!=='mime' || r.mediaType!=='application/vnd.oakgate.card' || !r.data || r.data.byteLength<100 || r.data.byteLength>400)){reset();status('This is not an OakGate payment card.');return;}
   const bytes=new Uint8Array(r.data.buffer,r.data.byteOffset,r.data.byteLength);
   $('send-card-payload').value=btoa(String.fromCharCode(...bytes));$('address').disabled=true;$('address').required=false;
   if(gift)return status('Gift card read. Review the expiry and return terms before paying.');
   status('Card read. Enter the amount and choose Review payment to verify the recipient. No payment has been sent.');
  };
  reader.onreadingerror=()=>{if(active===controller){reset();status('Could not read the card. Try again.');}};
  status('Tap the recipient’s OakGate card.');
  try{await reader.scan({signal:controller.signal});}catch(_){if(active===controller){reset();status('NFC reading could not start. Check browser permissions.');}}
 });
 $('send-card-cancel').addEventListener('click',reset);
 button.closest('form').addEventListener('submit',()=>stop());
 addEventListener('pagehide',reset);
 document.addEventListener('visibilitychange',()=>{if(document.hidden && !pending)reset();});
 // Chrome supplies the private port after validating the Android app's association.
 const native=$('send-card-android');
 if(!native || !isSecureContext || window.top!==window ||
    location.origin!=='https://oakgate.safebox.dev' || location.pathname!=='/account/send') return;
 const form=button.closest('form');
 let port=null;
 const errors={
   disabled:'Turn on NFC and try again.',
   unsupported:'This phone does not support NFC.',
   invalid_card:'This is not an OakGate payment card.',
   timeout:'Reader timed out. Try again.',
   cancelled:'Card reading cancelled.'
 };
 function cancelNative(){
   if(!pending)return;
   const request=pending;
   pending=null;
   clearTimeout(request.timeout);
   port.postMessage('cancel:'+request.id);
   native.disabled=false;
   button.disabled=false;
   form.querySelector('[type="submit"]').disabled=false;
 }
 function fail(message){
   cancelNative();
   reset();
   status(message);
 }
 async function receive(event){
   const request=pending;
   if(!request || request.received || typeof event.data!=='string' ||
      !event.data.startsWith(request.id+':'))return;
   request.received=true;
   const data=event.data.slice(request.id.length+1);
   if(Date.now()>=request.expires)return fail(errors.timeout);
   const gift=data.startsWith('gift_read:');
   if(!gift && !data.startsWith('card_read:'))return fail(Object.hasOwn(errors,data)?errors[data]:errors.invalid_card);
   const payload=window.walletCardPayload(gift?'card_read:'+data.slice(10):data);
   if(!payload || (gift && (atob(payload).length!==100 || !atob(payload).startsWith('OGG1'))))return fail(errors.invalid_card);
   // Check the original form's session without sending the card or preparing a payment.
   let valid=false;
   try{
     const response=await fetch('/account/send/card-session',{
       method:'POST',redirect:'error',credentials:'same-origin',cache:'no-store',
       body:new URLSearchParams({csrf:form.elements.csrf.value})
     });
     valid=response.status===204;
   }catch{}
   if(pending!==request)return;
   if(!valid)return fail('Could not verify this session. Reload Send and scan again.');
   if(Date.now()>=request.expires)return fail(errors.timeout);
   cancelNative();
   $('send-card-payload').value=payload;
   $('address').disabled=true;
   $('address').required=false;
   if(gift)return status('Gift card read. Review the expiry and return terms before paying.');
   status('Card read. Choose Review payment to verify the recipient. No payment has been sent.');
 }
 native.addEventListener('click',()=>{
   if(!port || pending)return;
   reset();
   if($('payment-method').value==='lightning')return status('Choose Automatic to read a card.');
   const id=crypto.randomUUID();
   pending={id,expires:Date.now()+30000,timeout:setTimeout(()=>fail(errors.timeout),30000)};
   button.disabled=true;
   native.disabled=true;
   form.querySelector('[type="submit"]').disabled=true;
   $('send-card-cancel').hidden=false;
   status('Tap the card in the Android reader or cancel to return to address entry.');
   port.postMessage('read_card:'+id);
   // Only a correlation ID leaves the page. The result travels exclusively over the port.
   window.launchWalletNfc(id);
 });
 $('send-card-cancel').addEventListener('click',cancelNative);
 form.addEventListener('submit',event=>{if(pending)event.preventDefault();});
 addEventListener('pagehide',()=>{
   cancelNative();
   button.hidden=!(isSecureContext && typeof window.NDEFReader==='function');
   port=null;
   native.hidden=true;
 });
 window.connectWalletNfc?.(channel=>{
   port=channel;
   button.hidden=true;
   native.hidden=false;
 }, receive, {
   busy:()=>!!(pending || active),
   disconnected(){
     port=null;
     native.hidden=true;
     button.hidden=typeof window.NDEFReader!=='function';
   }
  });
})();

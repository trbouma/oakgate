'use strict';
// Chrome transfers a port before the native greeting on some Android versions.
(() => {
 if (!isSecureContext || window.top !== window || location.origin !== 'https://oakgate.safebox.dev') return;
 let candidate, port;
 const hello = 'oakgate-wallet-v3';
 window.connectWalletNfc = (connected, receive) => {
   addEventListener('message', event => {
     if (event.origin !== 'android-app://oakgate.safebox.dev' || port ||
         event.ports?.length !== 1 || (event.data && event.data !== hello)) return;
     candidate?.close();
     const channel = candidate = event.ports[0];
     channel.onmessage = reply => {
       if (candidate !== channel || reply.data !== hello) return;
       candidate = null;
       port = channel;
       channel.onmessage = receive;
       connected(channel);
     };
     channel.postMessage('wallet_probe');
     setTimeout(() => { if (candidate === channel) channel.postMessage('wallet_probe'); }, 500);
   });
   addEventListener('pagehide', () => {
     candidate?.close();
     candidate = null;
     port?.close();
     port = null;
   });
 };
 window.launchWalletNfc = id => {
   location.href = 'intent://scan/'+id+'#Intent;scheme=oakgatereader;package=dev.safebox.oakgate.pilot.live;end';
 };
 window.walletCardPayload = data => {
   if (!data.startsWith('card_read:')) return null;
   const payload = data.slice('card_read:'.length);
   if (!/^[A-Za-z0-9+/]{134,534}={0,2}$/.test(payload)) return null;
   try {
     const bytes = atob(payload);
     if (bytes.length >= 100 && bytes.length <= 400 && btoa(bytes) === payload) return payload;
   } catch {}
   return null;
 };
})();

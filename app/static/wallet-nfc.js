'use strict';
// Chrome transfers a port before the native greeting on some Android versions.
(() => {
 if (!isSecureContext || window.top !== window || location.origin !== 'https://oakgate.safebox.dev') return;
 let candidate, port;
 const hello = 'oakgate-wallet-v3';
 window.connectWalletNfc = (connected, receive, options = {}) => {
   const notice = document.getElementById?.('wallet-reconnect');
   const route = notice?.dataset?.route;
   const enabled = /^(?:send|receive|scan|gifts|asset\/[0-9a-f]{64}|record\/[0-9a-f]{32}|payment\/[A-Za-z0-9_-]{32})$/.test(route);
   const busy = () => options.busy?.() || false;
   const probe = options.probe || 'wallet_probe';
   const ack = options.ack || hello;
   let timer, stopped = false, seen = false;
   // Only a hint for showing the button on subsequent pages in this tab.
   // Never infer channel authority from storage or the browser user agent.
   try { seen = window.sessionStorage.getItem('oakgate-wallet-seen') === '1'; } catch {}
   function schedule(fn, delay) {
     clearTimeout(timer);
     if (enabled && !stopped && !document.hidden) timer = setTimeout(fn, delay);
   }
   function lost() {
     if (stopped || document.hidden) return;
     if (busy()) return schedule(ping, 3000);
     if (port) {
       port.close();
       port = null;
       options.disconnected?.();
     }
     // Keep ordinary browser NFC and QR flows usable without an app.
     if (seen || (/Android/i.test(window.navigator?.userAgent) &&
         (route.startsWith('payment/') || document.referrer?.startsWith('android-app://dev.safebox.oakgate.pilot.live/')))) {
       notice.hidden = false;
     }
   }
   function ping() {
     if (stopped || document.hidden) return;
     if (busy()) return schedule(ping, 3000);
     if (!port) return schedule(lost, 5000);
     schedule(lost, 4000);
     try { port.postMessage(probe); } catch { lost(); }
   }
   if (enabled) {
     const button = notice.querySelector('button');
     button.addEventListener('click', () => {
       if (notice.hidden || busy() || stopped) return;
       notice.querySelector('p[hidden]')?.removeAttribute('hidden');
       location.href = 'intent://reconnect/' + route +
         '#Intent;scheme=oakgatereader;package=dev.safebox.oakgate.pilot.live;end';
     });
     document.addEventListener('visibilitychange', () => {
       clearTimeout(timer);
       if (!document.hidden) ping();
     });
     addEventListener('pageshow', event => {
       if (event.persisted) { stopped = false; ping(); }
     });
     schedule(lost, 5000);
   }
   addEventListener('message', event => {
     if (stopped || event.origin !== 'android-app://oakgate.safebox.dev' || port ||
         event.ports?.length !== 1 || (event.data && event.data !== hello)) return;
     candidate?.close();
     const channel = candidate = event.ports[0];
     channel.onmessage = reply => {
       if (candidate !== channel || reply.data !== hello) return;
       candidate = null;
       port = channel;
       seen = true;
       try { window.sessionStorage.setItem('oakgate-wallet-seen', '1'); } catch {}
       channel.onmessage = event => {
         if (channel !== port || stopped) return;
         if (enabled && event.data === ack) {
           notice.hidden = true;
           schedule(ping, 10000);
           if (ack === hello) return;
         }
         return receive(event);
       };
       if (enabled && ack === hello) {
         notice.hidden = true;
         schedule(ping, 10000);
       } else schedule(lost, 4000);
       connected(channel);
     };
     channel.postMessage('wallet_probe');
     setTimeout(() => { if (candidate === channel) channel.postMessage('wallet_probe'); }, 500);
   });
   addEventListener('pagehide', () => {
     stopped = true;
     clearTimeout(timer);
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

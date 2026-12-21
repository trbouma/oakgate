'use strict';
(() => {
  const relay = document.getElementById('npub-relay');
  if (!relay) return;

  function normalize() {
    const value = relay.value.trim();
    // Leave explicit protocols for the server to validate.
    relay.value = value && !value.includes('://') ? 'wss://' + value : value;
  }
  relay.addEventListener('blur', normalize);
  relay.form.addEventListener('submit', normalize);
})();

/* Installation is optional and never changes authentication or starts a search. */
'use strict';
(() => {
  const status = document.getElementById('pwa-network');
  const install = document.getElementById('pwa-install');
  let promptEvent = null;
  function network() { status.hidden = navigator.onLine; }
  network();
  window.addEventListener('offline', network);
  window.addEventListener('online', network);
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault(); promptEvent = event; install.hidden = false;
  });
  install.addEventListener('click', async () => {
    const event = promptEvent; if (!event) return;
    promptEvent = null; install.hidden = true;
    try { await event.prompt(); await event.userChoice; } catch (_) { /* Browser installation remains optional. */ }
  });
  window.addEventListener('appinstalled', () => { promptEvent = null; install.hidden = true; });
  if ('serviceWorker' in navigator && window.isSecureContext) {
    navigator.serviceWorker.register('/account/sw.js', {scope:'/account', updateViaCache:'none'}).catch(() => {
      /* Regular account access remains available if registration is unsupported. */
    });
  }
})();

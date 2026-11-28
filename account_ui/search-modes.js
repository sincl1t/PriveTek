'use strict';
(() => {
  const quick = document.getElementById('search-mode-quick');
  const full = document.getElementById('search-mode-full');
  const chooser = document.getElementById('search-mode-chooser');
  const controls = [...document.querySelectorAll('[data-search-mode]')];
  const quickButton = controls.find(button => button.dataset.searchMode === 'quick');
  let quickAvailable = false;
  function select(mode, focus = false) {
    if (mode === 'quick' && !quickAvailable) return;
    quick.hidden = mode !== 'quick';
    full.hidden = mode !== 'full';
    controls.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.searchMode === mode)));
    if (focus) {
      const heading = mode === 'quick' ? document.getElementById('quick-mode-title') : mode === 'full' ? document.getElementById('full-mode-title') : document.getElementById('search-mode-title');
      heading.focus();
      heading.scrollIntoView({block: 'nearest'});
    }
  }
  controls.forEach(button => { button.onclick = () => select(button.dataset.searchMode, true); });
  document.addEventListener('account-ready', event => {
    quickAvailable = event.detail.profile_search_enabled === true;
    quickButton.disabled = !quickAvailable;
    document.getElementById('quick-mode-availability').textContent = quickAvailable ? 'Результат в чате · без PDF' : 'Быстрый поиск временно недоступен';
    select('');
  });
  document.addEventListener('account-select-search-mode', event => {
    if (typeof openAccountTab === 'function') openAccountTab('chat');
    select(event.detail?.mode || '', true);
  });
  document.addEventListener('account-signed-out', () => { quickAvailable = false; quickButton.disabled = true; select(''); });
  chooser.hidden = false;
  select('');
})();

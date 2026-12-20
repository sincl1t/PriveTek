'use strict';
const $ = id => document.getElementById(id);
let fallbackDialog = null, dialogReturnFocus = null;
const dialogBackdrop = document.createElement('div');
dialogBackdrop.className = 'dialog-backdrop'; dialogBackdrop.hidden = true;
dialogBackdrop.setAttribute('aria-hidden', 'true'); document.body.append(dialogBackdrop);
function openDialog(id) {
  const dialog = $(id);
  if (typeof dialog.showModal === 'function') { dialog.showModal(); return; }
  if (fallbackDialog) closeDialog(fallbackDialog.id);
  dialogReturnFocus = document.activeElement; fallbackDialog = dialog;
  dialog.classList.add('fallback-dialog'); dialog.setAttribute('open', '');
  dialog.setAttribute('role', 'dialog'); dialog.setAttribute('aria-modal', 'true');
  dialogBackdrop.hidden = false; document.body.classList.add('dialog-open');
  const first = dialog.querySelector('button:not([disabled]), input:not([disabled]), select:not([disabled]), a[href]');
  if (first) first.focus(); else { dialog.tabIndex = -1; dialog.focus(); }
}
function closeDialog(id) {
  const dialog = $(id);
  if (typeof dialog.close === 'function' && !dialog.classList.contains('fallback-dialog')) { dialog.close(); return; }
  dialog.removeAttribute('open'); dialog.removeAttribute('aria-modal');
  if (fallbackDialog !== dialog) return;
  fallbackDialog = null; dialogBackdrop.hidden = true; document.body.classList.remove('dialog-open');
  if (dialogReturnFocus && document.documentElement.contains(dialogReturnFocus)) dialogReturnFocus.focus();
  dialogReturnFocus = null;
}
document.addEventListener('keydown', event => {
  if (!fallbackDialog) return;
  const dialog = fallbackDialog;
  if (event.key === 'Escape') {
    event.preventDefault();
    if (dialog.dispatchEvent(new Event('cancel', {cancelable: true}))) closeDialog(dialog.id);
  } else if (event.key === 'Tab') {
    const focusable = Array.from(dialog.querySelectorAll('button:not([disabled]), input:not([disabled]), select:not([disabled]), a[href], [tabindex="0"]')).filter(el => !el.closest('[hidden]'));
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (!first) { event.preventDefault(); dialog.focus(); }
    else if (event.shiftKey && (document.activeElement === first || !dialog.contains(document.activeElement))) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && (document.activeElement === last || !dialog.contains(document.activeElement))) { event.preventDefault(); first.focus(); }
  }
});
function trackEvent(event) {
  // Only fixed event names; never field values, URLs or error messages.
  fetch('/api/account/analytics/event', {method:'POST', credentials:'same-origin',
    headers:{'Content-Type':'application/json'}, body:JSON.stringify({event}), keepalive:true}).catch(()=>{});
}
let registrationStarted = false;
$('auth-form').addEventListener('input', () => {
  if (mode === 'register' && !registrationStarted) { registrationStarted = true; trackEvent('registration_start'); }
});
let pendingDraft=null, draftInForm=null, draftOffered=false;
let mfaChallenge = '';
let mode = 'login', challenge = '', csrf = '', userEmail = '', offset = 0, loading = false, authBusy = false;
const statusLabels = {accepted:'В очереди', searching:'Проверяем источники', generating_report:'Готовим отчёт', sending:'Отправляем письмо', provider_accepted:'Письмо принято сервисом', failed:'Проверка не завершена', delivery_unknown:'Доставка требует проверки'};
const activeStatuses = new Set(['accepted','searching','generating_report','sending']);
let hasActive = false, generation = 0;
let homeQuickAvailable = false;
let home = {};
let homeMotion;
let pendingHomeMotion = false;
function presentHome() {
  pendingHomeMotion = $('identity-dialog').hasAttribute('open');
  if (pendingHomeMotion) homeMotion.detach();
  else homeMotion.present($('account-home'), home.job?.id);
}
function renderHome() {
  homeMotion ??= createHomeMotion();
  const root = $('account-home');
  const helpOpen = root.querySelector('.pulse-help')?.open;
  const sameReport = home.job && root.dataset.job === home.job.id;
  const openItems = new Set(Array.from(root.querySelectorAll('.plan-item[open]'),el=>el.dataset.item));
  const filter = root.querySelector('.review-card[aria-pressed=true]')?.dataset.group;
  const expanded = root.querySelector('.plan-items.expanded');
  const comparing = root.querySelector('.compare-detail[open]');
  const active = document.activeElement;
  const focusItem = active?.closest?.('.plan-item')?.dataset.item;
  root.dataset.job = home.job?.id || '';
  root.replaceChildren(buildAccountHome({...home, quickAvailable:homeQuickAvailable}, {
    choose:mode=>document.dispatchEvent(new CustomEvent('account-select-search-mode',{detail:{mode}})),
    reports:()=>openAccountTab('reports',true),
    security:()=>openAccountTab('security',true),
    identity:openIdentity, mark:savePlanAction,
    coverage:openCoverage,
    selectGroup:kind=>{ home.group = kind; },
    retry:()=>loadJobs(true)
  }));
  if (helpOpen) root.querySelector('.pulse-help').open = true;
  if (sameReport) {
    for (const card of root.querySelectorAll('.review-card')) {
      if (filter === card.dataset.group && !card.disabled) card.click();
    }
    const more = root.querySelector('.plan-more');
    if (expanded && more && !more.hidden) more.click();
    const detail = root.querySelector('.compare-detail');
    if (comparing && detail) detail.open = true;
    for (const row of root.querySelectorAll('.plan-item')) {
      row.open = openItems.has(row.dataset.item);
      if (row.dataset.item === focusItem && active.dataset.actionId) {
        Array.from(row.querySelectorAll('input')).find(el=>el.dataset.actionId === active.dataset.actionId)?.focus({preventScroll:true});
      }
    }
  }
  if (home.state !== 'ready') homeMotion.reset();
  else if (!home.job?.identity_available || home.snapshot || home.snapshotError) presentHome();
  else homeMotion.detach();
}

async function updateHome(items) {
  const valid = items.filter(job=>/^[0-9a-f]{32}$/.test(job.id));
  const [latest, previousJob] = valid.filter(job=>job.identity_available);
  const job = latest || valid[0] || null;
  const changed = home.job?.id !== job?.id;
  const newerJob = Boolean(valid[0] && valid[0]!==job);
  const current = {state:'ready', job, previousJob, newerJob,
    mfa:home.mfa, group:changed ? null : home.group, saving:!changed && home.saving};
  if (!changed && latest) {
    current.snapshot = home.snapshot;
    current.planNotice = home.planNotice;
    if (home.previousJob?.id === previousJob?.id) current.previous = home.previous;
  }
  home = current;
  if (!latest) return renderHome();
  if (changed) renderHome();
  // Only saved snapshots belonging to this account. No provider requests.
  async function load(report, key) {
    try {
      const data = await api('jobs/'+report.id+'/identity?catalogue=false');
      if (home !== current || current[key]?.revision > data.revision) return;
      if (!Array.isArray(data.findings) || !Array.isArray(data.identifiers)) throw new Error();
      current[key] = data;
    } catch (error) {
      if (home !== current) return;
      if (error.status === 401) return signedOut('Сессия завершилась. Войдите снова.');
      current[key] = null;
      current[key+'Error'] = true;
    }
  }
  // A new report may poll every few seconds. Keep the saved pair until it changes.
  if (newerJob && activeStatuses.has(valid[0].status) && current.snapshot && (!previousJob || current.previous)) {
    return renderHome();
  }
  await Promise.all([load(job,'snapshot'), previousJob && load(previousJob,'previous')]);
  if (home === current) renderHome();
}

function updateHomeFinding(jobId, snapshot) {
  const key = home.job?.id === jobId ? 'snapshot' : home.previousJob?.id === jobId ? 'previous' : null;
  if (!key || home[key]?.revision >= snapshot.revision) return;
  home[key] = snapshot;
  home[key+'Error'] = false;
  home.planNotice = '';
  renderHome();
}

async function savePlanAction(jobId, itemId, actionId, completed, revision) {
  if (home.saving || home.job?.id !== jobId) return renderHome();
  const ticket = generation;
  home.saving = true;
  const plan = $('account-home');
  const notice = plan.querySelector('.plan-notice');
  notice.textContent = 'Сохраняем отметку…';
  // Keep the focused checkbox in place until the server confirms the change.
  plan.querySelectorAll('.plan-item input').forEach(el=>{if(el!==document.activeElement)el.disabled=true;});
  try {
    const data = await api('jobs/'+jobId+'/actions',{method:'PUT',
      body:JSON.stringify({revision,item_id:itemId,action_id:actionId,completed})});
    if (ticket !== generation || home.job?.id !== jobId) return;
    if (!home.snapshot || home.snapshot.revision <= data.revision) home.snapshot = data;
    home.planNotice = completed ? 'Шаг отмечен как выполненный.' : 'Отметка снята.';
  } catch (error) {
    if (ticket !== generation || home.job?.id !== jobId) return;
    if (error.status===401) return signedOut('Сессия завершилась. Войдите снова.');
    home.planNotice = 'Не удалось сохранить отметку. ' + error.message;
    if ([404,409].includes(error.status)) loadJobs(true);
  } finally {
    if (ticket===generation && home.job?.id===jobId) {
      home.saving = false;
      renderHome();
    }
  }
}

function message(id, text, error = false) { const el = $(id); el.textContent = text; el.classList.toggle('error',error); el.hidden = !text; }
async function api(path, options = {}) {
  const response = await fetch('/api/account/' + path, {credentials:'same-origin', cache:'no-store', ...options, headers:{'Content-Type':'application/json', ...(csrf ? {'X-CSRF-Token':csrf} : {}), ...options.headers}});
  let data = {}; try { data = await response.json(); } catch (_) {}
  if (!response.ok) { const error = new Error(typeof data.detail === 'string' ? data.detail : 'Не удалось выполнить действие. Попробуйте позже.'); error.status = response.status; throw error; }
  return data;
}
function switchMode(next, notice = '') {
  mode = next;
  if(['login','register'].includes(mode)) history.replaceState(null,'', '/account/'+mode);
  message('auth-message',notice); $('auth-tabs').hidden = !['login','register'].includes(mode);
  $('login-tab').classList.toggle('active',mode==='login'); $('login-tab').setAttribute('aria-current',mode==='login'?'page':'false');
  $('register-tab').classList.toggle('active',mode==='register'); $('register-tab').setAttribute('aria-current',mode==='register'?'page':'false');
  const config = {login:['С возвращением','Войдите, чтобы открыть ваши проверки.','Войти в кабинет →'],register:['Создать аккаунт','Подтвердите email, чтобы получать отчёты в личном кабинете.','Создать аккаунт →'],verify:['Подтвердите email','Введите код из письма. Он действует 10 минут.','Подтвердить email →'],forgot:['Восстановить доступ','Укажите email, использованный при регистрации.','Получить код →'],mfa:['Подтвердите вход','Введите код приложения или одноразовый резервный код.','Подтвердить вход →'],reset:['Новый пароль','Введите код из письма и придумайте новый пароль.','Сохранить пароль →']}[mode];
  $('auth-title').textContent = config[0]; $('auth-caption').textContent = config[1]; $('auth-submit').textContent = config[2];
  $('email-field').hidden = ['verify','reset','mfa'].includes(mode); $('email').required = !['verify','reset','mfa'].includes(mode);
  $('password-field').hidden = ['verify','forgot','mfa'].includes(mode); $('password').required = !['verify','forgot','mfa'].includes(mode);
  $('password').minLength = ['register','reset'].includes(mode) ? 15 : 1; $('password').autocomplete = ['register','reset'].includes(mode) ? 'new-password' : 'current-password';
  $('password-hint').hidden = !['register','reset'].includes(mode); $('password').value = ''; $('password').type = 'password'; $('show-password').textContent = 'Показать'; $('show-password').setAttribute('aria-label','Показать пароль');
  $('code-field').hidden = !['verify','reset'].includes(mode); $('code').required = ['verify','reset'].includes(mode); $('code').value = '';
  $('login-mfa-field').hidden = mode !== 'mfa'; $('login-mfa-code').required = mode === 'mfa'; $('login-mfa-code').value = '';
  if (mode !== 'mfa') mfaChallenge = '';
  $('forgot').hidden = mode !== 'login'; $('back-login').hidden = ['login','register'].includes(mode);
  $('auth-note').textContent = mode === 'mfa' ? 'Для входа также подойдёт один из сохранённых резервных кодов.' : ['verify','reset'].includes(mode) ? 'Не пришло письмо? Проверьте «Спам». Для нового кода вернитесь и повторите запрос.' : 'При регистрации нужно подтвердить email кодом из письма.';
}
$('login-tab').onclick = event => { event.preventDefault(); if (!authBusy) switchMode('login'); };
$('register-tab').onclick = event => { event.preventDefault(); if (!authBusy) switchMode('register'); };
$('forgot').onclick = () => { if (!authBusy) switchMode('forgot'); };
$('back-login').onclick = () => { if (!authBusy) switchMode('login'); };
$('show-password').onclick = () => { const hidden = $('password').type === 'password'; $('password').type = hidden ? 'text' : 'password'; $('show-password').textContent = hidden ? 'Скрыть' : 'Показать'; $('show-password').setAttribute('aria-label',hidden ? 'Скрыть пароль' : 'Показать пароль'); };
$('auth-form').onsubmit = async event => {
  event.preventDefault(); if (authBusy || $('auth-view').hasAttribute('inert')) return; authBusy = true; $('auth-submit').disabled = true; message('auth-message','');
  const current = mode;
  try {
    const path = {login:'login',register:'register',verify:'verify',forgot:'forgot-password',reset:'reset-password',mfa:'mfa-verify'}[current];
    const payload = ['verify','reset'].includes(current) ? {challenge_id:challenge,code:$('code').value} : {email:$('email').value};
    if (current === 'mfa') { payload.challenge_id = mfaChallenge; payload.code = $('login-mfa-code').value.trim(); delete payload.email; }
    if (['login','register','reset'].includes(current)) payload.password = $('password').value;
    const data = await api('auth/' + path,{method:'POST',body:JSON.stringify(payload)});
    if (current === 'login' && data.mfa_required) {
      switchMode('mfa');
      mfaChallenge = data.challenge_id;
      $('login-mfa-hint').textContent = data.method === 'email'
        ? 'Код отправлен на подтверждённый email и действует 5 минут. Проверьте «Спам», если письма нет.'
        : 'Введите свежий код из приложения-аутентификатора.';
      if (data.method === 'email') $('auth-caption').textContent = 'Введите код из письма или одноразовый резервный код.';
      $('login-mfa-code').focus();
    } else if (current==='login' || current==='mfa') { $('password').value=''; $('login-mfa-code').value=''; mfaChallenge=''; await openDashboard(); }
    else if (current==='register' || current==='forgot') { challenge=data.challenge_id; switchMode(current==='register'?'verify':'reset',data.message); $('code').focus(); }
    else { challenge=''; switchMode('login',data.message); $('password').focus(); }
  } catch (error) { message('auth-message',error.message,true); }
  finally { authBusy=false; $('auth-submit').disabled=false; }
};
function signedOut(notice='') { homeQuickAvailable=false; home={}; pendingHomeMotion=false; homeMotion?.reset(); $('account-home').textContent=''; document.body.classList.remove('account-ready'); clearProfileSearch(); document.dispatchEvent(new Event('account-signed-out')); $('counterparty-form').reset(); $('link-check-form').reset(); $('link-check-result').textContent=''; closeCoverage(); resetExtraUsernames(); trackEvent('form_open'); clearMonitor(); closeIdentity(); clearMfaSecrets(); generation++; loading=false; challenge=''; csrf=''; userEmail=''; $('check-form').reset(); $('check-email').value=''; $('dashboard').hidden=true; $('auth-view').hidden=false; $('logout').hidden=true; $('jobs-list').textContent = ''; closeDialog('check-dialog'); switchMode(location.pathname==='/account/register'?'register':'login',notice); updateDraftNotice(); }

function assessLink(value) {
  const address = value.trim();
  const authority = /^https?:\/\/([^/?#]+)/i.exec(address);
  if (!authority || /[\s\\\u0000-\u001f\u007f\u200b-\u200f\u202a-\u202e\u2066-\u2069]/.test(address)) {
    return {error: 'Введите полный адрес HTTP или HTTPS без пробелов и скрытых символов.'};
  }
  let url;
  try {
    url = new URL(address);
  } catch {
    return {error: 'Не удалось разобрать адрес. Проверьте скопированную ссылку.'};
  }

  const signals = [];
  if (url.protocol === 'http:') signals.push('HTTP не шифрует соединение.');
  if (authority[1].includes('@')) signals.push('Символ @ в начале адреса может скрывать фактический домен.');
  if (url.port) signals.push('Адрес использует нестандартный порт.');
  if (url.hostname.split('.').some(label => label.startsWith('xn--'))) {
    signals.push('В доменном имени есть международные символы. Сверьте его с официальным адресом сайта.');
  }
  if (/^(?:\[|\d+(?:\.\d+){3}$)/.test(url.hostname)) {
    signals.push('Вместо доменного имени указан IP-адрес.');
  }
  return {hostname: url.hostname, signals};
}

$('link-check-url').addEventListener('input', () => { $('link-check-result').textContent = ''; });
$('link-check-form').onsubmit = event => {
  event.preventDefault();
  if ($('dashboard').hidden) return;
  const result = $('link-check-result');
  const {error, hostname, signals} = assessLink($('link-check-url').value);
  result.textContent = '';
  if (error) {
    result.append(textEl('p', 'message error', error));
    return;
  }
  result.append(textEl('p', 'link-check-host', 'Хост: ' + hostname));
  if (!signals.length) {
    result.append(textEl('p', '', 'В адресе не обнаружены проверяемые признаки риска. Безопасность сайта не подтверждена.'));
    return;
  }
  const list = textEl('ul', '', '');
  for (const signal of signals) list.append(textEl('li', '', signal));
  result.append(textEl('p', '', 'Перед переходом проверьте адрес сайта:'), list);
};
let counterpartyRequest = null;
$('counterparty-form').addEventListener('reset', () => {
  counterpartyRequest = null;
  $('counterparty-result').textContent = '';
  $('counterparty-submit').disabled = false;
});
$('counterparty-identifier').addEventListener('input', () => {
  $('counterparty-result').textContent = '';
});
$('counterparty-form').onsubmit = async event => {
  event.preventDefault();
  if ($('dashboard').hidden || counterpartyRequest) return;
  const button = $('counterparty-submit');
  const input = $('counterparty-identifier');
  const result = $('counterparty-result');
  const identifier = input.value;
  const request = {};
  counterpartyRequest = request;
  button.disabled = true;
  result.textContent = 'Проверяем сведения о компании…';
  try {
    const data = await api('counterparty', {
      method: 'POST', body: JSON.stringify({identifier})
    });
    if (counterpartyRequest !== request || input.value !== identifier) return;
    result.textContent = '';
    result.append(textEl('h3', '', data.status));
    const source = textEl('a', '', data.source);
    source.href = 'https://dadata.ru/api/find-party/';
    const check = textEl('p', 'small', '');
    check.append(source, ' · Проверено ' + new Date(data.checked_at).toLocaleString('ru-RU'));
    const signals = textEl('ul', '', '');
    for (const signal of data.signals) signals.append(textEl('li', '', signal));
    if (data.signals.length) result.append(signals);
    else result.append(textEl('p', '', data.outcome === 'found'
      ? 'По регистрационному статусу признаки риска не выявлены.'
      : 'Недостаточно данных для оценки.'));
    result.append(check);
  } catch (error) {
    if (counterpartyRequest !== request) return;
    if (error.status === 401) signedOut('Сессия завершилась. Войдите снова.');
    else if (input.value === identifier) result.textContent = error.message;
  } finally {
    if (counterpartyRequest === request) {
      counterpartyRequest = null;
      button.disabled = false;
    }
  }
};

async function openDashboard() {
  const ticket=++generation; let user;
  try { user = await api('me'); } catch(error) { if(ticket!==generation)return; throw error; }
  if(ticket!==generation)return; loading=false; homeQuickAvailable=user.profile_search_enabled===true; home={state:'loading'}; renderHome(); csrf=user.csrf_token; userEmail=user.email;
  $('account-email').textContent=userEmail; $('check-email').value=userEmail; $('auth-view').hidden=true; $('dashboard').hidden=false; document.body.classList.add('account-ready'); document.dispatchEvent(new CustomEvent('account-ready', {detail:{email:userEmail,profile_search_enabled:user.profile_search_enabled===true}})); $('logout').hidden=false; offset=0; await Promise.all([loadJobs(true), loadSecurity(), loadMonitor(), loadProfileSearch(user.profile_search_enabled)]); updateDraftNotice();
  if(pendingDraft && userEmail.toLowerCase()===pendingDraft.email.toLowerCase() && !draftOffered) {draftOffered=true; openDraftCheck();}
}
function textEl(tag, cls, text) { const el=document.createElement(tag); el.className=cls; el.textContent=text; return el; }
function clearProfileSearch() {
  $('profile-search').hidden = true;
  $('profile-search-form').hidden = true;
  $('profile-search-form').reset();
  $('profile-search-log').textContent = '';
}
function profileBubble(text, role = 'bot', existing = null) {
  const log = $('profile-search-log');
  const bubble = existing || textEl('article', 'profile-chat-bubble ' + role, '');
  bubble.textContent = '';
  bubble.append(textEl('div', 'profile-chat-author', role === 'user' ? 'Вы' : 'PriveTek'));
  bubble.append(textEl('p', '', text));
  if (!existing) log.append(bubble);
  log.scrollTop = log.scrollHeight;
  return bubble;
}
function renderProfileSearch(state) {
  $('profile-search-access').textContent = 'Поиск доступен';
  $('profile-search-form').hidden = false;
  $('profile-search-submit').disabled = state.busy;
}
function showProfileResults(results, bubble, previous = false) {
  const counts = {found: 0, not_found: 0, unavailable: 0, skipped: 0};
  const found = textEl('ul', 'profile-chat-results', '');
  const other = textEl('ul', 'profile-chat-results', '');
  const labels = {found: 'Найден профиль', not_found: 'Совпадений не найдено', unavailable: 'Проверка недоступна', skipped: 'Формат имени не подходит'};
  for (const row of results) {
    counts[row.status]++;
    const item = textEl('li', '', row.site + ' — ' + labels[row.status]);
    if (row.status === 'found' && row.url) {
      const link = textEl('a', '', 'Открыть профиль ↗');
      link.href = row.url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      item.append(' ', link);
    }
    (row.status === 'found' ? found : other).append(item);
  }
  let heading = previous ? 'Последний сохранённый результат.' : 'Поиск завершён.';
  if (!counts.found) {
    heading = counts.not_found
      ? 'Совпадений не найдено среди успешно выполненных проверок.'
      : 'Не удалось завершить проверки.';
  }
  const reply = profileBubble(heading, 'bot', bubble);
  if (!previous) reply.className += ' search-answer';
  reply.append(textEl('p', 'small', `Найдено: ${counts.found} · Проверено без находок: ${counts.not_found} · Недоступно: ${counts.unavailable} · Пропущено: ${counts.skipped}`));
  if (counts.found) reply.append(found);
  if (results.length > counts.found) {
    const details = textEl('details', 'profile-chat-details', '');
    details.append(textEl('summary', '', 'Подробнее по источникам'), other);
    reply.append(details);
  }
  if (counts.found) reply.append(textEl('p', 'small', 'Совпадение username не подтверждает владельца профиля.'));
  const log = $('profile-search-log');
  log.scrollTop = log.scrollHeight;
}
async function loadProfileSearch(enabled) {
  clearProfileSearch();
  if (!enabled) return;
  const ticket = generation;
  $('profile-search').hidden = false;
  $('profile-search-access').textContent = '';
  profileBubble('Отправьте свой username. Я проверю публичные профили на 17 площадках, включая GitHub, Bluesky, OpenStreetMap и RubyGems. Для Bluesky поддерживаются имена в зоне bsky.social.');
  try {
    const state = await api('profile-search');
    if (ticket !== generation) return;
    renderProfileSearch(state);
    if (state.results.length) showProfileResults(state.results, null, true);
    if (state.busy) profileBubble('Поиск ещё выполняется. Обновите страницу через минуту.');
    // Start a new visit at the greeting. Keyboard users can scroll the conversation.
    $('profile-search-log').scrollTop = 0;
  } catch (error) {
    if (ticket === generation) profileBubble(error.message);
  }
}
$('profile-search-form').onsubmit = async event => {
  event.preventDefault();
  const button = $('profile-search-submit');
  if (button.disabled) return;
  const input = $('profile-search-name');
  const username = input.value.trim();
  if (!username) {
    input.focus();
    return;
  }
  const ticket = generation;
  button.disabled = true;
  profileBubble(username, 'user');
  const reply = profileBubble('Проверяю публичные профили…');
  reply.append(buildSearchScan('searching'));
  const log = $('profile-search-log');
  log.scrollTop = log.scrollHeight;
  try {
    const state = await api('profile-search', {method: 'POST', body: JSON.stringify({
      username, consent: $('profile-search-consent').checked
    })});
    if (ticket !== generation) return;
    $('profile-search-form').reset();
    renderProfileSearch(state);
    showProfileResults(state.results, reply);
    input.focus();
  } catch (error) {
    if (ticket !== generation) return;
    if (error.status === 401) {
      signedOut('Сессия завершилась. Войдите снова.');
      return;
    }
    button.disabled = error.status === 409;
    profileBubble(error.message, 'bot', reply);
  }
};
function renderJob(job, expanded) {
  if (!/^[0-9a-f]{32}$/.test(job.id)) return null;
  const row=textEl('article','job',''); row.dataset.id=job.id;
  row.append(textEl('div','job-icon','PDF'));
  const details=textEl('div','job-content',''); const stamp=new Date(job.created_at); const date=Number.isNaN(stamp.getTime()) ? 'Дата не указана' : new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'long',year:'numeric',hour:'2-digit',minute:'2-digit'}).format(stamp);
  details.append(textEl('h3','', 'Проверка цифрового следа'));
  const meta=textEl('div','job-meta',''); meta.append(textEl('span','',date)); const pending=activeStatuses.has(job.status); hasActive = hasActive || pending;
  meta.append(textEl('span','badge'+(pending?' pending':['failed','delivery_unknown'].includes(job.status)?' failed':''),statusLabels[job.status]||'Статус уточняется'));
  details.append(meta);
  if(job.summary || !pending) details.append(buildReportOverview(job.summary,{compact:true}));
  else details.append(textEl('p','small','Сводка появится после сохранения результатов.'));
  const actions=textEl('div','job-actions','');
  const disclosure=buildReportDetails(job,expanded);
  const secondary=textEl('div','job-detail-actions','');
  if (job.report_available) {
    const link=textEl('button','button secondary','Скачать PDF ↓'); link.type='button'; link.dataset.reportUrl='/api/account/jobs/'+job.id+'/report'; link.setAttribute('data-report-download',''); actions.append(link);
    const remove=textEl('button','text-button','Удалить сохранённый PDF'); remove.type='button'; remove.onclick=async()=>{ if(!confirm('Удалить сохранённую копию отчёта из кабинета? Письмо с отчётом останется у вас.')) return; remove.disabled=true; try {await api('jobs/'+job.id+'/report',{method:'DELETE'}); await loadJobs(true);} catch(error){handleDashboardError(error); remove.disabled=false;} }; secondary.append(remove);
  } else actions.append(textEl('span','report-unavailable',pending?'Отчёт готовится':'PDF недоступен'));
  if(job.identity_available) { const coverage=textEl('button','text-button','Что проверено'); coverage.type='button'; coverage.onclick=()=>openCoverage(job.id); secondary.prepend(coverage); }
  if(job.identity_available) { const review=textEl('button','button secondary','Находки и действия'); review.type='button'; review.onclick=()=>openIdentity(job.id); actions.append(review); }
  disclosure.append(secondary);
  details.append(actions,disclosure);
  row.append(details); return row;
}
function handleDashboardError(error) { if(error.status===401) signedOut('Сессия завершилась. Войдите снова.'); else message('dashboard-message',error.message,true); }
async function loadJobs(reset=false) {
  if(loading) return; const ticket=generation; loading=true; $('refresh').disabled=true; $('load-more').disabled=true; message('dashboard-message','');
  try {
    const nextOffset=reset?0:offset; const data=await api('jobs?offset='+nextOffset);
    if(ticket!==generation)return;
    if(reset)updateHome(data.items);
    const expanded=new Map(Array.from($('jobs-list').querySelectorAll('.job')).map(row=>[row.dataset.id,row.querySelector('.job-details')?.open]));
    if(reset){$('jobs-list').textContent = ''; hasActive=false;}
    data.items.forEach(job=>{if(!/^[0-9a-f]{32}$/.test(job.id))return; if(!$('jobs-list').querySelector('[data-id="'+job.id+'"]')){const row=renderJob(job,expanded.get(job.id)); if(row) $('jobs-list').append(row);}});
    offset=nextOffset+data.items.length; $('empty').hidden=offset>0; $('load-more').hidden=!data.has_more;
  }catch(error){if(ticket===generation){if(reset && error.status!==401){home={state:'error',mfa:home.mfa};renderHome();}handleDashboardError(error);}}finally{if(ticket===generation){loading=false; $('refresh').disabled=false; $('load-more').disabled=false;}}
}
$('refresh').onclick=()=>loadJobs(true); $('load-more').onclick=()=>loadJobs(false);
$('logout').onclick=async()=>{ document.dispatchEvent(new Event('profile-menu-close')); $('logout').disabled=true; try{await api('auth/logout',{method:'POST',body:'{}'}); signedOut('Вы вышли из кабинета.');}catch(error){handleDashboardError(error);}finally{$('logout').disabled=false;} };
function openCheck(){openAccountTab('reports');draftInForm=null; trackEvent('report_form_open'); message('check-message',''); openDialog('check-dialog'); $('check-dialog').scrollTop=0;}
$('new-check').onclick=()=>{document.dispatchEvent(new CustomEvent('account-select-search-mode',{detail:{mode:''}}));}; $('empty-check').onclick=()=>{document.dispatchEvent(new CustomEvent('account-select-search-mode',{detail:{mode:'full'}}));}; $('full-check-form').onclick=openCheck; $('close-check').onclick=()=>closeDialog('check-dialog');
$('check-form').onsubmit=async event=>{
  event.preventDefault(); if (!validateCheckForm()) { $('check-form').reportValidity(); return; } $('check-submit').disabled=true; message('check-message','');
  try{const data=await api('jobs',{method:'POST',body:JSON.stringify(checkPayload())}); closeDialog('check-dialog'); if(draftInForm) {pendingDraft=null; draftInForm=null; updateDraftNotice();} $('check-form').reset(); resetExtraUsernames(); $('check-email').value=userEmail; await loadJobs(true); message('dashboard-message',data.duplicate?'Эта проверка уже есть в истории.':'Проверка запущена. Статус обновится автоматически.');}
  catch(error){if(error.status===401)signedOut('Сессия завершилась. Войдите снова.');else message('check-message',error.message,true);}finally{$('check-submit').disabled=false;}
};
setInterval(()=>{if(!$('dashboard').hidden && !document.hidden && hasActive && offset<=20)loadJobs(true);},15000);
let securityBusy = false, securityGeneration = 0;
function clearMfaSecrets() {
  securityGeneration++;
  ['mfa-password','mfa-factor','mfa-confirm-code','mfa-secret'].forEach(id => $(id).value='');
  $('mfa-qr').removeAttribute('src'); $('mfa-enrollment').hidden=true;
  $('mfa-codes-text').textContent=''; $('mfa-recovery-codes').hidden=true;
}
function showRecovery(codes) {
  $('mfa-codes-text').textContent=codes.join('\n'); $('mfa-recovery-codes').hidden=!codes.length;
  if(codes.length) openAccountTab('security');
  if(codes.length) $('mfa-recovery-codes').scrollIntoView({block:'nearest'});
}
async function loadSecurity() {
  const ticket=generation;
  try {
    const data=await api('security'); if(ticket!==generation)return;
    home.mfa = data.enabled;
    renderHome();
    $('mfa-status').textContent=data.enabled?'2FA включена':'2FA не подключена';
    $('mfa-status').className='badge'+(data.enabled?'':' pending');
    $('mfa-setup-button').hidden=data.enabled;
    $('mfa-email-button').hidden=data.method==='email';
    $('mfa-email-button').disabled=false;
    $('mfa-email-button').textContent=data.enabled?'Перейти на код по email':'Подключить код по email';
    $('mfa-factor-label').textContent=data.method==='email'?'Резервный код':'Свежий код приложения или резервный код';
    if(data.method==='email') $('mfa-status').textContent='2FA по email';
    $('mfa-recovery-button').hidden=!data.enabled; $('mfa-disable-button').hidden=!data.enabled;
    $('mfa-factor-field').hidden=!data.enabled; $('mfa-setup-button').disabled=false;
  } catch(error) {if(ticket===generation) message('mfa-message','Не удалось загрузить настройки защиты. Обновите страницу.',true);}
}
async function changeSecurity(name) {
  if(securityBusy)return; securityBusy=true; const ticket=generation;
  const secretTicket=++securityGeneration;
  $('mfa-form').querySelectorAll('button').forEach(b=>b.disabled=true);
  message('mfa-message','');
  try {
    const payload=name==='confirm'?{code:$('mfa-confirm-code').value.trim()}:{password:$('mfa-password').value,code:$('mfa-factor').value.trim()};
    const data=await api('security/'+name,{method:'POST',body:JSON.stringify(payload)});
    if(ticket!==generation || secretTicket!==securityGeneration)return;
    clearMfaSecrets();
    if(name==='setup') {
      $('mfa-qr').src=data.qr_data; $('mfa-secret').value=data.secret; $('mfa-enrollment').hidden=false;
      $('mfa-confirm-code').focus();
    } else {
      await loadSecurity(); if(ticket!==generation)return;
      showRecovery(data.recovery_codes||[]);
      message('mfa-message',name==='disable'?'2FA отключена. Другие сессии завершены.':(name==='confirm'||name==='enable-email')?'2FA подключена. Другие сессии завершены. Сохраните резервные коды.':'Прежние резервные коды отменены. Сохраните новые.');
    }
  } catch(error) {if(ticket===generation) message('mfa-message',error.message,true);}
  finally {securityBusy=false; $('mfa-form').querySelectorAll('button').forEach(b=>b.disabled=false); $('mfa-password').value=''; $('mfa-factor').value='';}
}
$('mfa-form').onsubmit=event=>event.preventDefault();
$('mfa-email-button').onclick=()=>{
  if(!$('mfa-factor-field').hidden && !confirm('Перейти на коды по email? Прежние резервные коды будут заменены.'))return;
  changeSecurity('enable-email');
};
$('mfa-setup-button').onclick=()=>changeSecurity('setup');
$('mfa-recovery-button').onclick=()=>{if(confirm('Создать новые резервные коды? Все прежние коды перестанут работать.'))changeSecurity('recovery');};
$('mfa-disable-button').onclick=()=>{if(confirm('Отключить второй фактор для вашего аккаунта?'))changeSecurity('disable');};
$('mfa-confirm-form').onsubmit=event=>{event.preventDefault();changeSecurity('confirm');};
$('mfa-cancel').onclick=()=>clearMfaSecrets();
$('mfa-codes-saved').onclick=()=>{ $('mfa-codes-text').textContent=''; $('mfa-recovery-codes').hidden=true; };
window.addEventListener('beforeunload',event=>{if(!$('mfa-recovery-codes').hidden){event.preventDefault();event.returnValue='';}});
let identityJob='', identitySnapshot=null, identityBusy=false, identityGeneration=0;
function closeIdentity() {
  identityGeneration++; identityJob=''; identitySnapshot=null;
  $('identity-items').textContent = ''; $('identity-summary').textContent='';
  delete $('identity-download').dataset.reportUrl; $('identity-download').disabled=true; closeDialog('identity-dialog');
  if (pendingHomeMotion) presentHome();
}
function renderIdentity() {
  const snapshot=identitySnapshot; if(!snapshot)return;
  $('identity-summary').textContent='Ваши отметки: «Моё» — '+snapshot.summary.mine+' · «Не моё» — '+snapshot.summary.not_mine+' · Без отметки — '+snapshot.summary.unreviewed+'. Это отметки идентификаторов и находок, а не число проверок источников.';
  $('identity-items').textContent = '';
  const labels={}; snapshot.identifiers.forEach(item=>labels[item.id]=item.title);
  const groupOrder={mine:0,unreviewed:1,not_mine:2}; let lastGroup='';
  for(const item of [...snapshot.identifiers,...snapshot.findings].sort((a,b)=>groupOrder[a.decision]-groupOrder[b.decision])) {
    if(item.decision!==lastGroup){$('identity-items').append(textEl('h3','identity-group',{mine:'Моё — отмечено вами',unreviewed:'Требует вашей проверки',not_mine:'Не моё — исключено вами'}[item.decision]));lastGroup=item.decision;}
    const row=textEl('div','identity-item',''); const label=textEl('label','',item.title);
    const select=document.createElement('select'); select.id='identity-'+item.id; label.htmlFor=select.id;
    for(const [value,title] of [['unreviewed','Не уверен / не проверено'],['mine','Моё'],['not_mine','Не моё']]) {const option=document.createElement('option');option.value=value;option.textContent=title;select.append(option);}
    select.value=item.decision; select.disabled=identityBusy;
    select.onchange=()=>saveIdentity(item.id,select.value);
    row.append(label);
    if(item.identifier_id) row.append(textEl('p','small','Найдено по '+(labels[item.identifier_id]||'идентификатору')+'. '+(item.evidence==='indirect_signal'?'Косвенный признак регистрации.':'Совпадение источника не подтверждает владельца.')));
    if(item.profile_url) {const link=textEl('a','identity-profile','Открыть профиль ↗');link.href=item.profile_url;link.target='_blank';link.rel='noopener noreferrer';row.append(link);}
    for (const entry of item.catalogue || []) {
      const metadata = textEl('p', 'small', (entry.title || entry.name) + ' · ');
      const source = textEl('a', '', entry.source);
      source.href = entry.source_url; source.target = '_blank'; source.rel = 'noopener noreferrer';
      metadata.append(source);
      if (entry.status === 'available') {
        metadata.append(' · Дата утечки: ' + entry.breach_date + ' · Обновлено: ' + new Date(entry.refreshed_at).toLocaleString('ru-RU'));
        const license = textEl('a', '', 'CC BY 4.0');
        license.href = entry.license_url; license.target = '_blank'; license.rel = 'noopener noreferrer';
        metadata.append(' · ', license);
      } else {
        metadata.append(entry.status === 'not_found' ? ' · Записи сейчас нет в публичном каталоге.' : ' · Метаданные сейчас недоступны.');
      }
      row.append(metadata);
    }
    if (item.catalogue_omitted) row.append(textEl('p', 'small', 'Другие найденные утечки перечислены в исходном PDF.'));
    if(item.identifier_id) row.append(buildFindingNextSteps(item,{busy:identityBusy,onToggle:(actionId,completed)=>saveIdentity(item.id,null,actionId,completed)}));
    row.append(select); $('identity-items').append(row);
  }
  if(snapshot.omitted) $('identity-items').append(textEl('p','small','Часть находок не включена из-за ограничения размера. Смотрите исходный PDF.'));
}
async function openIdentity(jobId, itemId) {
  closeIdentity(); identityJob=jobId; const ticket=identityGeneration;
  message('identity-message','Загружаем карточку…'); openDialog('identity-dialog');
  try {const snapshot=await api('jobs/'+jobId+'/identity');if(ticket!==identityGeneration)return;
    identitySnapshot=snapshot; $('identity-download').dataset.reportUrl='/api/account/jobs/'+jobId+'/identity/report'; $('identity-download').disabled=false;renderIdentity();message('identity-message','');
    if (itemId) {
      const field = $('identity-'+itemId);
      field?.focus({preventScroll:true});
      field?.closest('.identity-item')?.scrollIntoView({block:'center'});
    }
    updateHomeFinding(jobId, snapshot);
  } catch(error) {if(ticket===identityGeneration){if(error.status===401)signedOut('Сессия завершилась. Войдите снова.');else message('identity-message',error.message,true);}}
}
async function saveIdentity(itemId,decision,actionId,completed) {
  if(identityBusy||!identitySnapshot)return;identityBusy=true;const ticket=identityGeneration;
  $('identity-items').querySelectorAll('select,input').forEach(el=>el.disabled=true);message('identity-message','Сохраняем отметку…');
  const jobId = identityJob;
  const payload={revision:identitySnapshot.revision,item_id:itemId};
  if(actionId){payload.action_id=actionId;payload.completed=completed;}else payload.decision=decision;
  try {const snapshot=await api('jobs/'+identityJob+(actionId?'/actions':'/identity'),{method:'PUT',body:JSON.stringify(payload)});
    updateHomeFinding(jobId, snapshot);
    if(ticket!==identityGeneration)return;
    const previous = new Map(identitySnapshot.findings.map(item => [item.id, item]));
    for (const item of snapshot.findings) {
      const old = previous.get(item.id);
      if (old && old.catalogue) {
        item.catalogue = old.catalogue;
        item.catalogue_omitted = old.catalogue_omitted;
      }
    }
    identitySnapshot=snapshot;message('identity-message',actionId?'Действие сохранено. Выполнение отмечено вами.':'Отметка сохранена. Принадлежность указана вами.');
  } catch(error) {if(ticket===identityGeneration){if(error.status===401)signedOut('Сессия завершилась. Войдите снова.');else message('identity-message',error.message,true);}}
  finally {
    identityBusy = false;
    if (ticket === identityGeneration) {
      renderIdentity();
      if (actionId) {
        const row = $('identity-'+itemId)?.closest('.identity-item');
        const input = Array.from(row?.querySelectorAll('input') || []).find(el => el.dataset.actionId === actionId);
        if (input?.checked && completed) input.classList.add('just-completed');
        input?.focus({preventScroll:true});
      }
    }
  }
}
$('identity-close').onclick=closeIdentity;
$('identity-dialog').addEventListener('cancel',event=>{event.preventDefault();closeIdentity();});
let monitorBusy=false, monitorSettings=null, monitorHistory=[], monitorOffset=0, monitorAvailable=false;
const monitorLabels={completed:'Проверка выполнена',partial:'Часть источников недоступна',unavailable:'Проверка недоступна',running:'Проверяем',interrupted:'Проверка прервана',cancelled:'Отменена'};
const monitorMailLabels={none:'Письмо не требуется',pending:'Уведомление в очереди',sending:'Отправка начата',provider_accepted:'Провайдер принял письмо',delivery_unknown:'Статус отправки не подтверждён',cancelled:'Уведомление отменено'};
function monitorDate(value){if(!value)return 'ещё нет';const date=new Date(value);return Number.isNaN(date.getTime())?'неизвестно':new Intl.DateTimeFormat('ru-RU',{dateStyle:'short',timeStyle:'short'}).format(date);}
function clearMonitor(){monitorSettings=null;monitorHistory=[];monitorOffset=0; $('monitor-form').reset();$('monitor-history').textContent = '';$('monitor-exclusions').textContent = '';$('monitor-dates').textContent='';}
function renderMonitor(data){
  const settings=data.settings;monitorSettings=settings;monitorAvailable=data.available;
  $('monitor-status').textContent={off:'Выключен',active:'Включён · раз в неделю',paused:'На паузе'}[settings.state]||'Статус неизвестен';
  $('monitor-username').value=settings.username||'';$('monitor-use-reviews').checked=settings.use_profile_reviews!==false;
  $('monitor-enable').textContent=settings.state==='off'?'Включить мониторинг':'Сохранить и создать новый исходный снимок';
  $('monitor-enable').disabled=!data.available;
  $('monitor-pause').hidden=settings.state!=='active';$('monitor-resume').hidden=settings.state!=='paused';$('monitor-resume').disabled=!data.available;
  $('monitor-delete').hidden=settings.state==='off';
  $('monitor-dates').textContent='Последняя проверка: '+monitorDate(settings.last_checked_at)+'. Следующая: '+(settings.state==='active'?monitorDate(settings.next_run_at):'не назначена')+'. Пилот до '+monitorDate(settings.pilot_ends_at)+'.';
  $('monitor-exclusions').textContent = '';
  if(settings.exclusions.length){$('monitor-exclusions').append(textEl('h3','','Исключения из уведомлений'));for(const item of settings.exclusions){const row=textEl('div','monitor-item',item.source+(item.breach_name?' · '+item.breach_name:''));const restore=textEl('button','text-button','Снова учитывать');restore.type='button';restore.onclick=()=>monitorReview(item.id,'restore');row.append(restore);$('monitor-exclusions').append(row);}}
  $('monitor-history').textContent = '';
  if(!data.history.length){$('monitor-history').append(textEl('p','muted',settings.state==='off'?'Мониторинг включается только по вашему согласию.':'История появится после планового запуска.'));return;}
  $('monitor-history').append(textEl('h3','','История мониторинга'));
  for(const run of data.history){
    const row=textEl('article','monitor-run','');row.append(textEl('h4','',monitorDate(run.started_at)+' · '+(monitorLabels[run.state]||'Статус уточняется')));
    row.append(textEl('p','small','Новых находок для уведомления: '+run.new_count+'. '+(monitorMailLabels[run.mail_state]||'Статус письма уточняется')+'.'));
    const changes=run.changes;
    if(changes){
      if((changes.status_updates||[]).length)row.append(textEl('p','small','Обновлений статуса ранее известных находок: '+changes.status_updates.length+'. Они не считаются новыми находками.'));
      if(changes.baseline_only||changes.baseline_items.length)row.append(textEl('p','small','Создан исходный снимок для впервые проверенных источников. Эти находки не вызывают письмо.'));
      if(changes.unavailable.length)row.append(textEl('p','small','Недоступные или неопределённые источники: '+changes.unavailable.join(', ')+'. Предыдущие находки сохранены.'));
      const items=[...changes.items,...changes.baseline_items];
      if(items.length){const details=document.createElement('details');details.append(textEl('summary','','Находки и исходный снимок ('+items.length+')'));for(const item of items){
        const excluded=(settings.included||[]).includes(item.id)?false:settings.exclusions.some(ex=>ex.id===item.id)||item.excluded;
        const entry=textEl('div','monitor-item',item.source+' · '+({username:'публичный профиль',breach:'сведения об утечке',avatar:'публичный аватар',email:'возможная регистрация'}[item.kind]||'находка')+(item.breach_name?' · '+item.breach_name:''));
        if(item.profile_url){const link=textEl('a','identity-profile','Открыть профиль ↗');link.href=item.profile_url;link.target='_blank';link.rel='noopener noreferrer';entry.append(link);}
        const review=textEl('button','text-button',excluded?'Снова учитывать':'Не моё — не уведомлять');review.type='button';review.onclick=()=>monitorReview(item.id,excluded?'restore':'exclude');entry.append(review);details.append(entry);
      }row.append(details);}
    }$('monitor-history').append(row);
  }
}
async function loadMonitor(reset=true){const ticket=generation;try{const data=await api('monitor?offset='+(reset?0:monitorOffset));if(ticket!==generation)return;if(reset)monitorHistory=[];monitorHistory.push(...data.history);monitorOffset=monitorHistory.length;$('monitor-load-more').hidden=!data.has_more;renderMonitor({...data,history:monitorHistory});if(!data.available)message('monitor-message','Плановые запуски пока не подключены. Включение будет доступно после настройки.');}catch(error){if(ticket===generation)message('monitor-message',error.message,true);}}
async function monitorChange(action){
  if(monitorBusy)return;
  if(action==='enable'&&!$('monitor-consent').checked){message('monitor-message','Подтвердите согласие на мониторинг.',true);return;}
  if(action==='delete'&&!confirm('Выключить мониторинг и удалить его настройки, снимки и историю? Это не удалит обычные отчёты.'))return;
  monitorBusy=true;const ticket=generation;$('monitor-form').querySelectorAll('button').forEach(b=>b.disabled=true);
  try{await api('monitor',{method:'POST',body:JSON.stringify({action,username:$('monitor-username').value,use_profile_reviews:$('monitor-use-reviews').checked,consent:$('monitor-consent').checked})});if(ticket!==generation)return;$('monitor-consent').checked=false;await loadMonitor();message('monitor-message',action==='delete'?'Мониторинг выключен, его данные удалены.':action==='pause'?'Мониторинг на паузе.':'Настройки сохранены. Ожидаем плановый запуск.');}
  catch(error){if(ticket===generation){if(error.status===401)signedOut('Сессия завершилась. Войдите снова.');else message('monitor-message',error.message,true);}}
  finally{monitorBusy=false;$('monitor-form').querySelectorAll('button').forEach(b=>b.disabled=false);$('monitor-enable').disabled=!monitorAvailable;$('monitor-resume').disabled=!monitorAvailable;}
}
async function monitorReview(itemId,action){if(monitorBusy)return;monitorBusy=true;const ticket=generation;try{await api('monitor/exclusions',{method:'POST',body:JSON.stringify({item_id:itemId,action})});if(ticket===generation){await loadMonitor();message('monitor-message','Настройка уведомлений сохранена.');}}catch(error){if(ticket===generation)message('monitor-message',error.message,true);}finally{monitorBusy=false;}}
$('monitor-form').onsubmit=event=>{event.preventDefault();monitorChange('enable');};
$('monitor-pause').onclick=()=>monitorChange('pause');$('monitor-resume').onclick=()=>monitorChange('resume');$('monitor-delete').onclick=()=>monitorChange('delete');$('monitor-refresh').onclick=()=>loadMonitor();$('monitor-load-more').onclick=()=>loadMonitor(false);
function usernameFields() { return [$('username'), $('username-extra-1'), $('username-extra-2')]; }
function resetExtraUsernames() {
  for (const index of [1,2]) { $('username-extra-'+index).value=''; $('username-extra-'+index).setCustomValidity(''); $('username-extra-row-'+index).hidden=true; }
  $('username').setCustomValidity(''); $('phone').setCustomValidity(''); $('add-username').hidden=false; $('username-duplicates').hidden=true;
}
$('add-username').onclick=()=>{
  for (const index of [1,2]) { const row=$('username-extra-row-'+index); if(row.hidden) { row.hidden=false; $('username-extra-'+index).focus(); break; } }
  $('add-username').hidden=[1,2].every(index=>!$('username-extra-row-'+index).hidden);
};
for (const index of [1,2]) $('remove-username-'+index).onclick=()=>{
  $('username-extra-'+index).value=''; $('username-extra-'+index).setCustomValidity(''); $('username-extra-row-'+index).hidden=true; $('add-username').hidden=false; $('add-username').focus(); checkPayload();
};
function validateCheckForm() {
  let valid=true;
  for(const field of usernameFields()) {
    const name=field.value.trim().replace(/^@/,'');
    const error=name && !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(name) ? 'Введите имя без ссылки: до 64 латинских букв, цифр, точек, дефисов и подчёркиваний.' : '';
    field.setCustomValidity(error); if(error)valid=false;
  }
  const phone=$('phone').value.trim(), digits=phone.replace(/\D/g,'');
  const error=(!phone || !/^\+[0-9\s().-]+$/.test(phone) || digits.length<7 || digits.length>15) ? 'Укажите номер с кодом страны, например +7 912 345-67-89.' : '';
  $('phone').setCustomValidity(error); return valid && !error;
}
for(const field of [...usernameFields(),$('phone')]) field.addEventListener('input',()=>{validateCheckForm();checkPayload();});
function checkPayload() {
  const seen=new Set(), names=[]; let duplicates=0;
  for(const field of usernameFields()) {
    const name=field.value.trim().replace(/^@/,'');
    if(!name)continue;
    if(seen.has(name)) { duplicates++; continue; }
    seen.add(name); names.push(name);
  }
  $('username-duplicates').textContent=duplicates ? 'Повторяющиеся username проверяются один раз.' : '';
  $('username-duplicates').hidden=!duplicates;
  const payload={username:names[0]||'', additional_usernames:names.slice(1), phone:$('phone').value.trim(), consent:$('consent').checked};
  if(draftInForm)payload.draft_id=draftInForm.id;
  return payload;
}
let coverageGeneration=0;
function closeCoverage() { coverageGeneration++; closeDialog('coverage-dialog'); $('coverage-content').textContent=''; message('coverage-message',''); }
$('close-coverage').onclick=closeCoverage;
$('coverage-dialog').addEventListener('cancel',event=>{event.preventDefault();closeCoverage();});
async function openCoverage(jobId) {
  closeCoverage(); const ticket=coverageGeneration; openDialog('coverage-dialog'); $('coverage-dialog').scrollTop=0; message('coverage-message','Загружаем результаты…');
  try {
    const snapshot=await api('jobs/'+jobId+'/identity?catalogue=false'); if(ticket!==coverageGeneration)return;
    const coverage=snapshot.coverage;
    if(!coverage || !Array.isArray(coverage.entries)) { message('coverage-message','Для этого отчёта детализация доступна только в исходном PDF.'); return; }
    $('coverage-content').append(buildReportOverview(snapshot.check_summary));
    const states={found:'Найдены сведения',possible:'Косвенный признак — требует проверки',not_found:'Находок в источнике нет',unknown:'Ответ неопределённый',skipped:'Пропущено',unavailable:'Недоступно',disabled:'Отключено'};
    const kinds={email:'email',phone:'телефон',username:'username',breach:'утечки по email',avatar:'аватар по email'};
    for(const check of coverage.entries) {
      const item=textEl('div','coverage-item','');
      item.append(textEl('h3','',check.source+' · '+(kinds[check.kind]||'проверка')+(check.query_username?' · '+check.query_username:'')));
      item.append(textEl('p','',states[check.status]||'Ответ неопределённый'));
      if(check.reason)item.append(textEl('p','small',check.reason));
      $('coverage-content').append(item);
    }
    if(coverage.omitted)$('coverage-content').append(textEl('p','small','Часть проверок показана только в PDF.'));
    message('coverage-message','');
  }catch(error){ if(ticket!==coverageGeneration)return; if(error.status===401)signedOut('Сессия завершилась. Войдите снова.');else message('coverage-message',error.message,true); }
}
function updateDraftNotice() {
  document.body.classList.toggle('has-draft',!!pendingDraft);
  $('draft-banner').hidden=!pendingDraft; if(!pendingDraft){$('draft-notice').textContent='';return;}
  const same=userEmail && userEmail.toLowerCase()===pendingDraft.email.toLowerCase();
  $('draft-notice').textContent=userEmail && !same ? 'Заявка подготовлена для другого email. Выйдите и войдите с email заявки либо измените данные. Поиск ещё не запущен.' : 'Данные сохранены на один час'+(pendingDraft.name?' · '+pendingDraft.name:'')+'. '+(userEmail?'Проверьте поля и подтвердите запуск.':'Подтвердите email при создании аккаунта или войдите, если аккаунт уже есть. Поиск ещё не запущен.');
  $('continue-draft').hidden=!same;
}
function openDraftCheck() {
  if(!pendingDraft || userEmail.toLowerCase()!==pendingDraft.email.toLowerCase())return;
  $('check-form').reset(); resetExtraUsernames(); openCheck(); draftInForm=pendingDraft;
  $('check-email').value=userEmail; $('username').value=pendingDraft.username; $('phone').value=pendingDraft.phone;
  pendingDraft.additional_usernames.forEach((name,index)=>{$('username-extra-row-'+(index+1)).hidden=false;$('username-extra-'+(index+1)).value=name;});
  $('add-username').hidden=pendingDraft.additional_usernames.length===2; validateCheckForm(); checkPayload();
}
$('continue-draft').onclick=openDraftCheck;
$('discard-draft').onclick=async()=>{
  try {await api('draft',{method:'DELETE'});if(draftInForm){$('check-form').reset();resetExtraUsernames();$('check-email').value=userEmail;} pendingDraft=null;draftInForm=null; $('email').readOnly=false;if(!userEmail)$('email').value='';updateDraftNotice();}
  catch(error){message('draft-notice',error.message,true);}
};
async function bootstrap() {
  try {const data=await api('draft');pendingDraft=data.draft;}catch(error){pendingDraft=null;}
  if(pendingDraft){$('email').value=pendingDraft.email;$('email').readOnly=true;}
  const entry=location.pathname==='/account/register'?'register':'login';
  try {await openDashboard();} catch(error) {switchMode(entry);signedOut();if(error.status!==401)message('auth-message',error.message,true);}
}
bootstrap().then(() => {
  $('auth-view').removeAttribute('inert');
  $('auth-view').removeAttribute('aria-busy');
  $('auth-submit').disabled = false;
});

'use strict';

function homeButton(label, className, onClick) {
  const button = reportUiText('button', className, label);
  button.type = 'button';
  button.onclick = onClick;
  return button;
}

// The index measures progress on protection steps, not the likelihood of an incident.
function securityIndex(snapshot, mfa) {
  const counts = snapshot?.check_summary;
  if (!counts || !Array.isArray(snapshot.findings) || !Array.isArray(snapshot.identifiers)) return null;
  const keys = ['found', 'possible', 'not_found', 'uncertain', 'unavailable', 'skipped', 'disabled', 'omitted'];
  if (!keys.every(key => Number.isSafeInteger(counts[key]) && counts[key] >= 0)
      || keys.reduce((sum,key) => sum + counts[key], 0) !== counts.total) return null;
  const checked = counts.found + counts.possible + counts.not_found;
  const active = snapshot.findings.filter(item => item.decision !== 'not_mine');
  const tasks = active.flatMap(item => item.next_steps?.actions || []);
  const done = tasks.filter(task => task.completed === true).length;
  const result = {checked, total:counts.total, done, tasks:tasks.length, score:null};
  if (!checked || typeof mfa !== 'boolean' || snapshot.omitted || counts.omitted
      || (counts.found + counts.possible > 0 && !snapshot.findings.length)
      || active.some(item => !item.next_steps?.actions?.length)) return result;

  const progress = tasks.length ? done / tasks.length : 1;
  result.loginPoints = mfa ? 30 : 0;
  result.actionPoints = Math.round(70 * progress * checked / counts.total);
  result.score = result.loginPoints + result.actionPoints;
  return result;
}

// The accessible value is always final. Only the decorative ring counts up.
function animateRing(ring, from, to, motion) {
  const number = ring.querySelector('strong');
  const duration = from == null ? 860 : 520;
  const start = from ?? 0;
  let frame, started;
  function paint(value) {
    number.textContent = String(Math.round(value));
    ring.style.setProperty('--score', value + '%');
  }
  function finish() {
    cancelAnimationFrame(frame);
    paint(to);
    motion.removeEventListener?.('change', finish);
  }
  function tick(time) {
    if (started == null) started = time;
    const t = Math.min(1, (time - started) / duration);
    if (t >= 1 || !motion.matches || !ring.isConnected) return finish();
    paint(to + (start - to) * (1 - t) ** 3);
    frame = requestAnimationFrame(tick);
  }
  if (from != null && to > from) {
    const gain = reportUiText('b', 'pulse-gain', '+' + (to - from));
    // A hidden tab cancels its animations. Don't replay an old gain on return.
    function clearGain() {
      gain.remove();
      ring.classList.remove('pulse-improved');
    }
    gain.addEventListener('animationend', clearGain, {once:true});
    gain.addEventListener('animationcancel', clearGain, {once:true});
    ring.append(gain);
    ring.classList.add('pulse-improved');
  }
  paint(start);
  motion.addEventListener?.('change', finish);
  frame = requestAnimationFrame(tick);
  return finish;
}

// Wait for the overview to be visible, especially after closing a finding on mobile.
function createHomeMotion() {
  const motion = window.matchMedia('(prefers-reduced-motion: no-preference)');
  let lastJob, lastScore, entered = false, mapped = false, observer, finish;
  function detach() {
    observer?.disconnect();
    observer = null;
    finish?.();
    finish = null;
  }
  function reset() {
    detach();
    lastJob = lastScore = null;
    entered = mapped = false;
  }
  function present(root, jobId) {
    detach();
    if (lastJob !== jobId) {
      lastJob = jobId;
      lastScore = null;
      mapped = false;
    }
    const overview = root.querySelector('.home-overview');
    if (!overview) return;
    const ring = root.querySelector('.pulse-ring');
    const stage = root.querySelector('.footprint-stage');
    const score = ring?.dataset.score == null ? null : Number(ring.dataset.score);
    if (!motion.matches) {
      lastScore = score;
      entered = true;
      mapped = Boolean(stage);
      return;
    }
    if (!entered) {
      overview.classList.add('home-arrive');
      entered = true;
    }
    const targets = new Map();
    if (score == null) lastScore = null;
    else if (score !== lastScore) targets.set(ring, () => {
      if (motion.matches && (score !== 0 || lastScore != null)) {
        finish = animateRing(ring, lastScore, score, motion);
      }
      lastScore = score;
    });
    if (stage && !mapped) targets.set(stage, () => {
      if (motion.matches) stage.classList.add('map-arrive');
      mapped = true;
    });
    if (!targets.size) return;
    if (!window.IntersectionObserver) {
      targets.forEach(play => play());
      return;
    }
    observer = new IntersectionObserver((entries, current) => {
      if (current !== observer) return;
      for (const entry of entries) {
        if (!entry.isIntersecting || entry.intersectionRatio < .2) continue;
        current.unobserve(entry.target);
        targets.get(entry.target)?.();
        targets.delete(entry.target);
      }
    }, {threshold:.2});
    targets.forEach((play, target) => observer.observe(target));
  }
  return {present,reset,detach};
}

function scoreCard(index, mfa, notice) {
  const text = reportUiText;
  const card = text('section', 'pulse-score', '');
  const ring = text('div', 'pulse-ring', '');
  const score = index?.score;
  ring.setAttribute('aria-hidden','true');
  if (score != null) {
    ring.dataset.score = String(score);
    ring.style.setProperty('--score', score + '%');
  }
  ring.append(text('strong','',score == null ? '—' : String(score)), text('span','','из 100'));
  const info = text('div','pulse-copy','');
  info.append(text('h2','','Индекс безопасности'));
  if (score != null) {
    info.append(text('span','pulse-reader',score + ' из 100'));
    info.append(text('p','',index.tasks ? 'Выполнено шагов: ' + index.done + ' из ' + index.tasks : 'Активных рекомендаций нет.'));
    info.append(text('p','','Получено ответов: ' + index.checked + ' из ' + index.total));
  } else {
    info.append(text('p','',notice || (typeof mfa !== 'boolean'
      ? 'Для оценки нужен статус двухфакторной защиты.'
      : 'В отчёте недостаточно данных для оценки.')));
  }
  const help = text('details','pulse-help','');
  help.append(text('summary','','Как считается индекс'));
  const explanation = text('div','','');
  explanation.append(text('p','','До 30 баллов за вход с двухфакторной защитой в PriveTek и до 70 за действия по последнему отчёту.'),
    text('p','','Долю отмеченных шагов умножаем на 70 и на долю проверок с ответом. «Не моё» исключаем. Если шагов нет, учитываем только охват и защиту входа.'),
    text('p','','Индекс отражает выполнение рекомендаций. Даже 100 баллов не гарантируют отсутствие утечек.'));
  if (score != null) explanation.append(text('p','pulse-total','Вход · ' + index.loginPoints + ' из 30     Действия · ' + index.actionPoints + ' из 70'));
  help.append(explanation);
  info.append(help);
  card.append(ring,info);
  return card;
}

function homeSteps({snapshot, job, mfa, quickAvailable}, actions) {
  const text = reportUiText;
  const card = text('section','pulse-steps','');
  card.append(text('h2','','Следующие шаги'));
  function step(label, hint, icon, click) {
    const row = homeButton('', 'pulse-step', click);
    const copy = text('span','','');
    copy.append(text('strong','',label),text('small','',hint));
    const badge = text('span','pulse-symbol',icon);
    badge.setAttribute('aria-hidden','true');
    row.append(badge,copy,text('span','pulse-arrow','›'));
    card.append(row);
    return row;
  }
  if (!snapshot) {
    step('Разбор цифрового следа','Email, телефон и никнеймы · PDF','＋',()=>actions.choose('full'));
    const quick = step('Найти публичные профили',quickAvailable ? 'По никнейму · в чате' : 'Поиск временно недоступен','@',()=>actions.choose('quick'));
    quick.disabled = !quickAvailable;
  } else {
    const remaining = snapshot.findings.filter(item => item.decision !== 'not_mine'
      && item.next_steps?.actions?.some(task => !task.completed));
    const priority = remaining.find(item => item.kind === 'breach') || remaining[0];
    if (priority) {
      step(priority.next_steps.title, priority.source, priority.kind === 'breach' ? '!' : '↗',
        ()=>actions.identity(job.id, priority.id));
    } else {
      step('Сверить результаты','Охват и ограничения проверки','↗',()=>actions.coverage(job.id));
    }
  }
  if (typeof mfa === 'boolean') {
    step(mfa ? 'Защита входа включена' : 'Подключить двухфакторную защиту',
      mfa ? 'Настроить второй фактор' : 'Дополнительная проверка при входе',
      mfa ? '✓' : '◇', actions.security);
  } else step('Безопасность входа','Проверить настройки','◇',actions.security);
  return card;
}

function footprintMap(snapshot, actions, selected) {
  const text = reportUiText;
  const map = text('section','footprint','');
  const heading = text('div','footprint-heading','');
  heading.append(text('h2','','Карта цифрового следа'));
  if (actions.coverage) heading.append(homeButton('Что проверено ↗','text-button',actions.coverage));
  const body = text('div','footprint-body','');
  const stage = text('div','footprint-stage','');
  const prism = text('div','light-prism','');
  prism.setAttribute('aria-hidden','true');
  prism.append(text('i','',''), text('i','',''), text('i','',''));
  stage.append(prism);
  const panel = text('div','footprint-panel','');
  panel.setAttribute('role','region');
  panel.setAttribute('aria-label','Связанные находки');
  panel.setAttribute('aria-live','polite');
  const groups = [];
  for (const [kind,label,icon] of [['email','Почта','@'],['phone','Телефон','＋'],['username','Никнеймы','#']]) {
    const ids = snapshot.identifiers.filter(item => item.kind === kind);
    if (!ids.length) continue;
    const items = snapshot.findings.filter(item => ids.some(id => id.id === item.identifier_id));
    const node = homeButton('', 'footprint-node node-'+kind, ()=>show(kind));
    node.append(text('span','node-icon',icon),text('span','',label),text('strong','',String(items.length)));
    node.setAttribute('aria-label',label + ', карточек: ' + items.length);
    const beam = text('span','beam beam-'+kind,'');
    stage.append(beam,node);
    groups.push({kind,ids,items,node,beam});
  }
  let activeKind;
  function show(kind) {
    if (activeKind === kind) return;
    if (activeKind) {
      panel.className = 'footprint-panel map-switched';
      stage.classList.add('map-selected');
    }
    activeKind = kind;
    const current = groups.find(group => group.kind === kind);
    for (const group of groups) {
      group.node.setAttribute('aria-pressed',String(group === current));
      group.beam.className = 'beam beam-' + group.kind + (group === current ? ' is-active' : '');
    }
    actions.selectGroup?.(kind);
    panel.textContent = '';
    for (const id of current.ids) {
      const title = text('h3','',id.title);
      panel.append(title);
      const matches = current.items.filter(item => item.identifier_id === id.id);
      if (!matches.length) panel.append(text('p','','В отчёте нет связанных карточек. Проверьте охват источников.'));
      for (const item of matches) {
        const row = actions.finding ? homeButton('','footprint-row',()=>actions.finding(item.id)) : text('div','footprint-row','');
        const type = item.kind === 'breach' ? 'Утечки' : item.kind === 'username' ? 'Профиль'
          : item.kind === 'avatar' ? 'Аватар' : 'Регистрация';
        const decision = {mine:'Моё',not_mine:'Не моё'}[item.decision] || 'Без отметки';
        const description = text('span','','');
        const evidence = item.evidence === 'indirect_signal' ? ' · Косвенный признак' : '';
        description.append(text('strong','',item.source),text('small','',type + evidence + ' · ' + decision));
        row.dataset.kind = item.kind;
        row.dataset.decision = item.decision;
        row.append(description);
        if (actions.finding) row.append(text('span','pulse-arrow','›'));
        panel.append(row);
      }
    }
    panel.scrollTop = 0;
  }
  if (groups.length) {
    const initial = groups.find(group => group.kind === selected) || groups.find(group => group.items.length) || groups[0];
    show(initial.kind);
    body.append(stage,panel);
  } else body.append(text('p','','Для этого отчёта карта недоступна.'));
  map.append(heading,body,text('p','footprint-note',snapshot.omitted
    ? 'Часть карточек не вошла в карту. Подробности есть в PDF.'
    : 'Числа показывают количество связанных карточек. Совпадение не подтверждает владельца.'));
  return map;
}

function exampleMap() {
  const details = reportUiText('details','map-example','');
  details.append(reportUiText('summary','','Посмотреть карту на вымышленных данных'));
  const identifiers = [
    {id:'mail',kind:'email',title:'a***@example.org'},
    {id:'mobile',kind:'phone',title:'+*******0000'},
    {id:'handle',kind:'username',title:'example_north'}
  ];
  const findings = [
    {identifier_id:'mail',kind:'breach',source:'Пример утечки',decision:'unreviewed'},
    {identifier_id:'mail',kind:'avatar',source:'Пример аватара',decision:'mine'},
    {identifier_id:'handle',kind:'username',source:'Пример профиля',decision:'unreviewed'}
  ];
  details.append(footprintMap({identifiers,findings},{}));
  return details;
}

function buildAccountHome({state, job, quickAvailable, snapshot, snapshotError, mfa, group}, actions) {
  const text = reportUiText;
  const root = text('div','home-overview','');
  if (!/^[0-9a-f]{32}$/.test(job?.id)) job = null;
  if (!job?.identity_available) snapshot = null;
  if (snapshot && (!Array.isArray(snapshot.findings) || !Array.isArray(snapshot.identifiers))) {
    snapshot = null;
    snapshotError = true;
  }
  const pending = ['accepted','searching','generating_report','sending'].includes(job?.status);
  const waiting = state === 'loading' || (job?.identity_available && !snapshot && !snapshotError);
  const failed = state === 'error' || snapshotError;
  let notice = '';
  if (failed) notice = 'Не удалось загрузить данные для оценки.';
  else if (waiting) notice = 'Загружаем результаты…';
  else if (!job) notice = 'Пройдите первую проверку, чтобы получить оценку и карту связей.';
  else if (!snapshot) notice = pending ? 'Оценка появится после проверки.' : 'Для оценки нужен отчёт с доступными находками.';
  const primary = text('div','pulse-primary','');
  primary.append(scoreCard(securityIndex(snapshot,mfa),mfa,notice),homeSteps({snapshot,job,mfa,quickAvailable},actions));
  root.append(primary);

  const latest = text('section','home-latest','');
  latest.setAttribute('aria-label','Последняя проверка');
  if (state === 'loading') latest.append(text('h3','','Загружаем последнюю проверку…'));
  else if (state === 'error') latest.append(text('h3','','Не удалось загрузить историю'));
  else if (job) {
    const date = new Date(job.created_at);
    const title = pending ? 'Проверка ещё обрабатывается' : 'Последняя проверка';
    latest.append(text('h3','',title));
    if (!Number.isNaN(date.getTime())) latest.append(text('span','home-date',date.toLocaleString('ru-RU',{dateStyle:'medium',timeStyle:'short'})));
    if (job.summary) latest.append(buildReportOverview(job.summary,{compact:true}));
    else latest.append(text('p','',pending ? 'Сводка появится после обработки.' : 'Сводка недоступна. Подробности можно посмотреть в истории.'));
    if (snapshot) root.append(footprintMap(snapshot,{
      coverage:()=>actions.coverage(job.id), finding:item=>actions.identity(job.id,item), selectGroup:actions.selectGroup
    },group));
    const controls = text('div','home-result-actions','');
    controls.append(homeButton(job.identity_available ? 'Разобрать находки →' : 'Посмотреть статус →','button secondary',
      ()=>job.identity_available ? actions.identity(job.id) : actions.reports()));
    if (job.report_available) {
      const pdf = homeButton('Скачать PDF ↓','button secondary',null);
      pdf.dataset.reportUrl = '/api/account/jobs/' + job.id + '/report';
      pdf.setAttribute('data-report-download','');
      controls.append(pdf);
    } else controls.append(text('span','small',pending ? 'PDF пока недоступен.' : 'Сохранённый PDF сейчас недоступен.'));
    latest.append(controls);
  } else {
    latest.append(text('h3','','Здесь появится ваша первая проверка'),exampleMap());
  }
  if (failed) latest.append(homeButton('Обновить историю','button secondary',actions.retry));
  latest.append(homeButton('Вся история проверок →','text-button',actions.reports));
  root.append(latest);
  if (state === 'ready') {
    const link = text('a','text-button','Пример отчёта ↗');
    link.href = '/demo';
    latest.append(link);
  }
  return root;
}

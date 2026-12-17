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

// The three labels remain upright. Vary their phase and radius independently
// within a shared orbit so even the longest labels have room to pass.
function footprintFrame(size, t, liftTime) {
  const {width, height, nodeWidth, nodeHeight, prismWidth, prismHeight} = size;
  const rx = width/2 - nodeWidth/2 - 10;
  const ry = height/2 - nodeHeight/2 - 10;
  const lift = 8*Math.sin(liftTime*1.52) + 2*Math.sin(liftTime*2.7);
  const tilt = 4*Math.sin(liftTime*1.12);
  const minX = (nodeWidth + prismWidth)/2 + 7;
  const minY = (nodeHeight + prismHeight)/2 + 17;
  if (rx < minX || ry < minY) return null;
  const phase = t*.215 + .32*Math.sin(.63*t) + .11*Math.sin(1.38*t);
  const points = [0,1,2].map(i=>{
    const seed = i*2*Math.PI/3;
    const a = phase + seed + .205*Math.sin(.81*t+seed) + .105*Math.sin(1.32*t+4*i);
    const u = Math.cos(a), v = Math.sin(a);
    const wave = .5 + .31*Math.sin(.93*t+3*i) + .19*Math.sin(1.73*t+seed);
    const xRadius = rx - Math.min(rx*.26, rx-minX)*wave;
    const yRadius = ry - Math.min(ry*.18, ry-minY)*(1-wave);
    // Round the corners less on narrow stages to clear the centre prism.
    const curve = width < 410 ? .42 : .18;
    let x = xRadius*u*(1+curve*v*v);
    let y = yRadius*v*(1+curve*u*u);
    // Keep the entire label outside the prism's swept rectangle even while
    // the pointer holds the labels still and the prism continues to float.
    const clearance = Math.max(Math.abs(x)/minX, Math.abs(y)/minY);
    if (clearance < 1) {
      x /= clearance;
      y /= clearance;
    }
    return {x,y,length:Math.hypot(x,y-lift),angle:Math.atan2(y-lift,x)};
  });
  return {lift,tilt,points};
}

function followFootprint(stage, motion, clock) {
  const playbackRate = 0.8;
  const prism = stage.querySelector('.light-prism');
  const pause = document.querySelector('.motion-toggle input');
  const links = ['username','phone','email'].map((kind,i)=>({
    node:stage.querySelector('.node-'+kind), beam:stage.querySelector('.beam-'+kind), i
  })).filter(link=>link.node && link.beam);
  if (!prism || !pause || !links.length) return;
  let size, frame, last, visible = false, disposed = false;
  const events = new AbortController();
  const listen = (element, type, fn) => element.addEventListener(type,fn,{signal:events.signal});
  let hovering = false, touching = false, keyboard = false;
  for (const {node} of links) {
    listen(node,'pointerenter',e=>{ if (e.pointerType === 'mouse') hovering=true; });
    listen(node,'pointerleave',()=>{ hovering=false; });
    listen(node,'pointerdown',()=>{ touching=true; });
    listen(node,'focus',()=>{ keyboard=node.matches(':focus-visible'); });
    listen(node,'blur',()=>{ keyboard=false; });
  }
  listen(window,'pointerup',()=>{ touching=false; });
  listen(window,'pointercancel',()=>{ touching=false; });
  listen(window,'blur',()=>{ hovering=touching=false; });

  function clear() {
    stage.classList.remove('orbiting');
    prism.style.removeProperty('transform');
    for (const {node,beam} of links) {
      node.style.removeProperty('transform');
      beam.style.removeProperty('transform');
    }
  }
  function paint() {
    const pose = footprintFrame(size,clock.orbit,clock.lift);
    if (!pose) { clear(); return false; }
    const {lift,tilt,points} = pose;
    stage.classList.add('orbiting');
    prism.style.transform = 'translate(-50%,-50%) translateY('+lift+'px) perspective(250px) rotateY('+tilt*4+'deg) rotateZ('+tilt+'deg)';
    for (const {node,beam,i} of links) {
      const {x,y,length,angle} = points[i];
      node.style.transform = 'translate(-50%,-50%) translate('+x+'px,'+y+'px)';
      beam.style.transform = 'translateY('+lift+'px) rotate('+angle+'rad) scaleX('+length/100+')';
    }
    return true;
  }
  function tick(now) {
    if (disposed || !stage.isConnected) return;
    const dt = last == null ? 0 : Math.min(.05,(now-last)/1000) * playbackRate;
    last = now;
    if (!hovering && !touching && !keyboard) clock.orbit += dt;
    clock.lift += dt;
    if (paint()) frame = requestAnimationFrame(tick);
  }
  function sync() {
    cancelAnimationFrame(frame);
    last = null;
    if (disposed || !motion.matches) return clear();
    if (!visible || document.hidden || !size) return;
    if (paint() && !pause.checked) frame = requestAnimationFrame(tick);
  }
  function measure() {
    size = {
      width:stage.clientWidth,height:stage.clientHeight,
      nodeWidth:Math.max(...links.map(({node})=>node.offsetWidth)),
      nodeHeight:Math.max(...links.map(({node})=>node.offsetHeight)),
      prismWidth:prism.offsetWidth,prismHeight:prism.offsetHeight
    };
    sync();
  }
  const resize = new ResizeObserver(measure);
  for (const el of [stage,prism,...links.map(link=>link.node)]) resize.observe(el);
  const view = new IntersectionObserver(([entry])=>{
    visible = entry.isIntersecting;
    sync();
  });
  view.observe(stage);
  listen(document,'visibilitychange',sync);
  listen(pause,'change',sync);
  listen(motion,'change',sync);
  return ()=>{
    disposed = true;
    events.abort();
    view.disconnect();
    resize.disconnect();
    cancelAnimationFrame(frame);
  };
}

// Wait for the overview to be visible, especially after closing a finding on mobile.
function createHomeMotion() {
  const motion = window.matchMedia('(prefers-reduced-motion: no-preference)');
  let orbitClock = {orbit:0,lift:0}, stopOrbit;
  let lastJob, lastScore, entered = false, mapped = false, observer, finish;
  function detach() {
    stopOrbit?.();
    stopOrbit = null;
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
      orbitClock = {orbit:0,lift:0};
      lastScore = null;
      mapped = false;
    }
    const overview = root.querySelector('.home-overview');
    if (!overview) return;
    const ring = root.querySelector('.pulse-ring');
    const stage = root.querySelector('.footprint-stage');
    if (stage && window.ResizeObserver && window.IntersectionObserver) {
      stopOrbit = followFootprint(stage,motion,orbitClock);
    }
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
    const priority = remaining.find(item => reviewGroup(item) === 'breach') || remaining[0];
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

// A risk card groups findings for review. It does not infer a person's identity.
const reviewGroups = [
  {id:'breach', label:'Утечки', hint:'Сверьте затронутые сервисы', icon:'!'},
  {id:'signal', label:'Косвенные признаки', hint:'Уточните совпадения', icon:'?'},
  {id:'public', label:'Публичные данные', hint:'Проверьте видимость', icon:'@'}
];

function reviewGroup(item) {
  if (item.evidence === 'indirect_signal' || ['phone','email'].includes(item.kind)) return 'signal';
  if (item.kind === 'breach') return 'breach';
  return ['avatar','username'].includes(item.kind) ? 'public' : 'signal';
}

function protectionPlan(snapshot, job, actions, busy, notice) {
  const text = reportUiText;
  const section = text('section','protection','');
  const items = snapshot.findings.filter(f=>f.decision !== 'not_mine');
  const tasks = items.flatMap(f=>f.next_steps?.actions || []);
  const done = tasks.filter(task=>task.completed === true).length;
  const header = text('div','plan-head','');
  header.append(text('h2','','План защиты'));
  if (tasks.length) {
    const meter = text('progress','plan-meter','');
    meter.max = tasks.length;
    meter.value = done;
    meter.setAttribute('aria-label','Выполненные шаги по находкам');
    header.append(meter,text('strong','plan-count',done + ' из ' + tasks.length));
  }
  section.append(header);
  if (!items.length) {
    section.append(text('p','', snapshot.findings.length
      ? 'Все карточки исключены по вашей отметке. Их можно вернуть в разделе находок.'
      : 'Нет карточек для разбора. Проверьте, какие источники ответили.'),
      homeButton('Проверить охват →','text-button',()=>actions.coverage(job.id)));
    return section;
  }
  const filters = text('div','review-cards','');
  const groups = reviewGroups.map(group=>({...group,items:items.filter(f=>reviewGroup(f)===group.id)}));
  const all = homeButton('Все находки','text-button',()=>filter(''));
  const info = text('div','plan-filter','');
  const status = text('span','','');
  info.append(status,all);
  const message = text('p','plan-notice',notice || '');
  message.setAttribute('role','status');
  const list = text('div','plan-items','');
  const more = homeButton('Показать все','text-button plan-more',()=>{
    list.classList.toggle('expanded');
    more.textContent = list.classList.contains('expanded') ? 'Свернуть список' : 'Показать все';
  });
  const rows = [];
  for (const group of groups) {
    const card = homeButton('', 'review-card', ()=>filter(card.getAttribute('aria-pressed') === 'true' ? '' : group.id));
    card.dataset.group = group.id;
    card.disabled = !group.items.length;
    const icon = text('span','review-icon',group.icon);
    icon.setAttribute('aria-hidden','true');
    card.append(icon,text('strong','',String(group.items.length)),text('b','',group.label),
      text('small','',group.items.length ? group.hint : 'Нет карточек'));
    filters.append(card);
    group.card = card;
    for (const item of group.items) {
      const row = text('details','plan-item','');
      row.dataset.item = item.id;
      row.dataset.group = group.id;
      const steps = item.next_steps?.actions || [];
      const count = steps.filter(s=>s.completed === true).length;
      const summary = text('summary','','');
      const heading = text('span','','');
      const id = snapshot.identifiers.find(id=>id.id===item.identifier_id);
      heading.append(text('strong','',item.source + (id?.title ? ' · ' + id.title : '')),
        text('small','',item.next_steps?.title || 'Сверьте данные'));
      const tally = text('span','plan-tally',steps.length ? count + ' / ' + steps.length : 'Уточнить');
      if (steps.length && steps.length === count) tally.className += ' complete';
      summary.append(heading,tally);
      const priority = group.id==='breach' ? 'Проверьте в первую очередь' :
        group.id==='signal' ? 'Нужна сверка' : 'Проверьте видимость';
      const estimate = group.id==='breach' ? '5–10 мин' : '2–5 мин';
      const hint = text('p','plan-hint',count===steps.length && steps.length
        ? 'Все шаги отмечены вами' : priority+' · ориентировочно '+estimate);
      row.append(summary,hint,buildFindingNextSteps(item,{busy,
        onToggle:(actionId,completed)=>actions.mark(job.id,item.id,actionId,completed,snapshot.revision)
      }),homeButton('Открыть карточку →','text-button',()=>actions.identity(job.id,item.id)));
      rows.push(row);
      list.append(row);
    }
  }
  function filter(key) {
    let count = 0;
    for (const group of groups) group.card.setAttribute('aria-pressed',String(group.id===key));
    for (const row of rows) {
      row.hidden = Boolean(key && row.dataset.group !== key);
      if (!row.hidden) count++;
      row.dataset.extra = String(count > 3);
    }
    more.hidden = count <= 3;
    all.hidden = !key;
    status.textContent = (key ? groups.find(g=>g.id===key).label : 'Все находки') + ' · ' + count;
  }
  filter('');
  section.append(filters, info, message, list, more,
    text('p','plan-note','В плане только карточки этого отчёта без отметки «Не моё». Выполненные шаги сохраняются с отчётом и не подтверждают устранение риска.'));
  return section;
}

// Compare the same checks, not opaque graph IDs (username order may change).
// The account fixes its email. A masked phone cannot establish equality.
function comparisonRows(snapshot) {
  const entries = snapshot?.coverage?.entries;
  if (!Array.isArray(entries) || !Array.isArray(snapshot.identifiers) || snapshot.coverage.omitted || snapshot.omitted) return null;
  const rows = new Map();
  const names = snapshot.identifiers.filter(i=>i.kind==='username').map(i=>i.title);
  for (const row of entries) {
    if (!row?.source || !['breach','avatar','email','phone','username'].includes(row.kind)) return null;
    const name = row.kind==='username' ? row.query_username || names[0] : '';
    if (row.kind==='username' && (!name || !names.includes(name))) return null;
    const key = JSON.stringify([row.source,row.kind,name]);
    const prior = rows.get(key);
    const status = prior && prior.status !== row.status ? 'unknown' : row.status;
    const label = {email:'почта',avatar:'аватар',breach:'утечки',phone:'телефон',username:name}[row.kind];
    rows.set(key,{status,kind:row.kind,title:row.source+' · '+label});
  }
  return rows;
}

function compareChecks(previous, current) {
  const before = comparisonRows(previous), after = comparisonRows(current);
  if (!before || !after || !before.size || !after.size) return null;
  const result = {added:[], absent:[], lost:[], changed:[], excluded:[], same:0};
  const known = status=>['found','not_found','possible'].includes(status);
  for (const key of new Set([...after.keys(),...before.keys()])) {
    const a=before.get(key), b=after.get(key);
    const {title,kind}=b || a;
    if (kind==='phone' || !a || !b) result.excluded.push(title);
    else if (!known(b.status) && known(a.status)) result.lost.push(title);
    else if (!known(a.status) || !known(b.status)) result.excluded.push(title);
    else if (a.status===b.status) result.same++;
    else if (a.status==='not_found' && b.status==='found') result.added.push(title);
    else if (a.status==='found' && b.status==='not_found') result.absent.push(title);
    else {
      const labels={found:'находка',possible:'возможное совпадение',not_found:'без находок'};
      result.changed.push(title+' · '+labels[a.status]+' → '+labels[b.status]);
    }
  }
  return result;
}

function shortReportDate(job) {
  const date = new Date(job.created_at);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString('ru-RU',{dateStyle:'short',timeStyle:'short'});
}

function comparisonCard({previous, previousJob, previousError, job, snapshot, mfa}, actions) {
  const text=reportUiText;
  const card=text('section','report-comparison','');
  card.append(text('h2','','Что изменилось'));
  if (!previousJob || !previous) {
    card.append(text('p','',previousError ? 'Предыдущий отчёт не загрузился.' : previousJob
      ? 'Загружаем предыдущую проверку…' : 'Сравнение появится, когда в истории будут две доступные проверки с результатами.'));
    if (previousError) card.append(homeButton('Повторить загрузку','text-button',actions.retry));
    return card;
  }
  card.append(text('p','compare-dates',shortReportDate(previousJob)+' → '+shortReportDate(job)));
  const diff = compareChecks(previous,snapshot);
  if (!diff) {
    card.append(text('p','','Для сравнения не хватает полных данных об источниках.'));
    return card;
  }
  const eligible = diff.added.length + diff.absent.length + diff.changed.length + diff.same;
  if (!eligible) {
    card.append(text('p','','Нет одинаковых проверок с определённым ответом в обоих отчётах. Изменение числа находок оценить нельзя.'));
    if (!diff.lost.length) {
      card.append(homeButton('Посмотреть охват →','text-button',()=>actions.coverage(job.id)));
      return card;
    }
  }
  const stats = text('div','compare-stats','');
  const detail = text('details','compare-detail','');
  detail.append(text('summary','','Разобрать изменения'));
  for (const [key,label] of [['added','Новые находки'],['absent','Не повторились'],['lost','Нет ответа'],['changed','Изменился сигнал'],['excluded','Вне сравнения']]) {
    const entries = diff[key];
    if ((eligible && ['added','absent','lost'].includes(key)) || entries.length) {
      const stat=text('div','','');
      stat.append(text('strong','',String(entries.length)),text('span','',label));
      stats.append(stat);
    }
    if (entries.length) {
      const list=text('ul','','');
      for (const title of entries) list.append(text('li','',title));
      detail.append(text('h3','',label),list);
    }
  }
  detail.append(text('p','','Без изменений: '+diff.same+'. Сравниваем ответы одного источника по тем же данным. Телефоны скрыты маской, поэтому их не сопоставляем. Отличающиеся запросы и проверки без исходного ответа также исключены.'),
    text('p','','Новая находка означает переход от «без находок» к совпадению в источнике. Дата утечки может быть более ранней. Если совпадение не повторилось, это не доказывает удаление данных.'),
    homeButton('Охват предыдущей проверки →','text-button',()=>actions.coverage(previousJob.id)));
  const from = securityIndex(previous,mfa)?.score, to = securityIndex(snapshot,mfa)?.score;
  if (eligible && from != null && to != null) {
    const line = text('p','compare-index','Индекс по отчётам: '+from+' → '+to);
    line.append(text('strong','', (to>from ? '+' : '')+(to-from)));
    card.append(line);
    detail.append(text('p','','Обе оценки пересчитаны с текущей защитой входа и сохранёнными отметками каждого отчёта. На разницу влияют состав запросов и доступность источников.'));
  }
  card.append(stats);
  if (diff.absent.length || diff.lost.length) card.append(text('p','compare-reminder',
    'Проверьте эти источники ещё раз. Отсутствие совпадения или ответа не подтверждает устранение риска.'));
  card.append(detail);
  return card;
}

function buildAccountHome(data, actions) {
  let {state, job, quickAvailable, snapshot, snapshotError, mfa, group} = data;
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
  if (job) {
    const dateLine = text('div','overview-date','Последняя проверка · ' + shortReportDate(job));
    if (data.newerJob) dateLine.append(homeButton('Новая заявка · статус →','text-button',actions.reports));
    root.append(dateLine);
  }
  root.append(primary);
  if (snapshot) root.append(protectionPlan(snapshot,job,actions,data.saving,data.planNotice),comparisonCard(data,actions));

  const latest = text('section','home-latest','');
  latest.setAttribute('aria-label','Сводка последней доступной проверки');
  if (state === 'loading') latest.append(text('h3','','Загружаем последнюю проверку…'));
  else if (state === 'error') latest.append(text('h3','','Не удалось загрузить историю'));
  else if (job) {
    const date = new Date(job.created_at);
    const title = pending ? 'Проверка ещё обрабатывается' : 'Сводка отчёта';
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

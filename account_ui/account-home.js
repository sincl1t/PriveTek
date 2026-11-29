'use strict';

function buildAccountHome({state, job, quickAvailable}, actions) {
  const text = reportUiText;
  const root = text('div', 'home-overview', '');
  const intro = text('div', 'section-intro', '');
  intro.append(text('span','section-kicker','ОБЗОР'),text('h2','','С чего начнём?'),text('p','','Выберите проверку или вернитесь к сохранённым результатам.'));
  const choices = text('div','home-choices','');
  for (const [mode, label, title, description, cta] of [
    ['full','ПОЛНАЯ КАРТИНА','Разбор цифрового следа','Email, телефон и username. Находки, ограничения и следующие шаги в PDF.','Подготовить проверку →'],
    ['quick','БЫСТРЫЙ ПОИСК','Найти публичные профили','Проверка точного username в подключённых источниках. Результат в чате, без PDF.','Выбрать username →']
  ]) {
    const card = text('article','home-choice '+mode,'');
    card.append(text('span','section-kicker',label),text('h3','',title),text('p','',description));
    const button = text('button','button '+(mode==='full'?'primary':'secondary'),cta); button.type='button';
    button.disabled = mode==='quick' && !quickAvailable;
    if(button.disabled)card.append(text('p','small','Быстрый поиск сейчас недоступен.'));
    button.onclick=()=>actions.choose(mode);card.append(button);choices.append(card);
  }
  root.append(intro,choices,text('p','home-consent-note','Выбор формата не запускает поиск. Перед полной проверкой подтвердите свои данные и согласие.'));
  const latest=text('section','home-latest','');latest.setAttribute('aria-label','Последняя проверка');
  latest.append(text('span','section-kicker','ПОСЛЕДНЯЯ ПРОВЕРКА'));
  if(state==='loading')latest.append(text('h3','','Загружаем последнюю проверку…'),text('p','','Сейчас уточним доступность отчёта.'));
  else if(state==='error') {
    latest.append(text('h3','','Не удалось загрузить историю'),text('p','','Это не означает, что проверки пропали. Попробуйте обновить данные.'));
    const retry=text('button','button secondary','Обновить историю');retry.type='button';retry.onclick=actions.retry;latest.append(retry);
  } else if(!job || !/^[0-9a-f]{32}$/.test(job.id)) {
    latest.append(text('h3','','Здесь появится ваша первая проверка'),text('p','','После проверки вы сможете разобрать находки, отметить выполненные действия и скачать PDF в течение срока хранения.'));
  } else {
    const pending=['accepted','searching','generating_report','sending'].includes(job.status);
    const date=new Date(job.created_at);
    latest.append(text('h3','',pending?'Проверка ещё обрабатывается':job.identity_available?'Ваши находки и действия':job.report_available?'PDF готов к просмотру':'Последняя проверка'));
    if(!Number.isNaN(date.getTime()))latest.append(text('p','small',new Intl.DateTimeFormat('ru-RU',{dateStyle:'medium',timeStyle:'short'}).format(date)));
    if(job.summary)latest.append(buildReportOverview(job.summary,{compact:true}));
    else latest.append(text('p','small',pending?'Сводка появится после сохранения результатов.':'Краткая сводка недоступна. Подробности можно посмотреть в истории.'));
    const controls=text('div','home-result-actions','');
    const review=text('button','button secondary',job.identity_available?'Разобрать находки →':'Посмотреть статус →');review.type='button';
    review.onclick=()=>job.identity_available?actions.identity(job.id):actions.reports();controls.append(review);
    if(job.report_available) {
      const pdf=text('button','button secondary','Скачать PDF ↓');pdf.type='button';pdf.dataset.reportUrl='/api/account/jobs/'+job.id+'/report';pdf.setAttribute('data-report-download','');controls.append(pdf);
    } else latest.append(text('p','small',pending?'PDF пока недоступен.':'Сохранённый PDF сейчас недоступен.'));
    latest.append(controls);
  }
  const history=text('button','text-button','Вся история проверок →');history.type='button';history.onclick=actions.reports;latest.append(history);root.append(latest);
  const demo=text('aside','home-demo','');
  const copy=text('div','','');copy.append(text('h3','','Хотите сначала посмотреть пример?'),text('p','','Вымышленные находки, ограничения и рекомендации — без ввода личных данных.'));
  const link=text('a','button secondary','Посмотреть пример ↗');link.href='/demo';demo.append(copy,link);root.append(demo);
  return root;
}

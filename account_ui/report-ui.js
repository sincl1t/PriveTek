'use strict';

function reportUiText(tag, className, text) {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = text;
  return element;
}

// Decorative only. The adjacent status text is the source of truth.
function buildSearchScan(phase) {
  const scan = reportUiText('span', 'search-scan', '');
  scan.setAttribute('aria-hidden', 'true');
  scan.setAttribute('data-phase', phase);
  const prism = reportUiText('span', 'light-prism', '');
  for (let i = 0; i < 3; i++) prism.append(document.createElement('i'));
  scan.append(reportUiText('span', 'scan-beam', ''), prism);
  return scan;
}

function buildReportProgress(job) {
  const status = typeof job.status === 'string' ? job.status : '';
  const available = job.report_available === true;
  const later = ['sending', 'provider_accepted', 'delivery_unknown'].includes(status);
  const terminal = ['provider_accepted', 'delivery_unknown', 'failed'].includes(status);
  const messages = {
    accepted: 'Заявка принята. Ожидаем начала проверки.',
    searching: 'Проверяем подключённые источники.',
    generating_report: 'Формируем PDF-отчёт.',
    sending: available ? 'PDF доступен в кабинете. Отправляем письмо.' : 'Отправляем письмо. Доступность PDF уточняется.',
    provider_accepted: available ? 'PDF доступен в кабинете. Письмо принято почтовым сервисом.' : 'Письмо принято почтовым сервисом. Сохранённый PDF сейчас недоступен.',
    delivery_unknown: available ? 'PDF доступен в кабинете. Отправка письма не подтверждена.' : 'Отправка письма не подтверждена. Проверьте историю.',
    failed: available ? 'Обработка завершилась ошибкой. Сохранённый PDF можно скачать.' : 'Не удалось завершить проверку. PDF недоступен.'
  };
  const known = Object.prototype.hasOwnProperty.call(messages, status);
  const block = reportUiText('div', 'report-progress', '');
  const caption = reportUiText('p', 'report-progress-caption', known ? messages[status] : 'Статус обработки уточняется.');
  if (known && !terminal) caption.append(buildSearchScan(status));
  block.append(caption);
  const list = reportUiText('ol', 'report-progress-steps', '');
  list.setAttribute('aria-label', 'Этапы подготовки отчёта');
  const searchDone = available || later || status === 'generating_report';
  const pdfDone = available || later;
  const steps = [
    ['Проверка источников', searchDone ? 'Готово' : status === 'searching' ? 'Выполняется' : status === 'failed' ? 'Не завершено' : 'Ожидает запуска'],
    ['Формирование PDF', pdfDone ? 'Готово' : status === 'generating_report' ? 'Выполняется' : status === 'failed' ? 'Не завершено' : 'Ожидает проверки'],
    ['PDF в кабинете', available ? 'Доступен' : terminal ? 'Недоступен' : 'Пока недоступен'],
    ['Письмо', status === 'provider_accepted' ? 'Принято сервисом' : status === 'delivery_unknown' ? 'Отправка не подтверждена' : status === 'sending' ? 'Отправляется' : status === 'failed' ? 'Не подтверждено' : 'Ещё не отправлено']
  ];
  steps.forEach(([label, value], index) => {
    if (!known) value = index === 2 ? (available ? 'Доступен' : 'Недоступен') : 'Нет данных';
    const item = reportUiText('li', '', '');
    item.dataset.state = ['Готово', 'Доступен', 'Принято сервисом'].includes(value) ? 'done' : ['Выполняется', 'Отправляется'].includes(value) ? 'active' : 'pending';
    if (item.dataset.state === 'active') item.setAttribute('aria-current', 'step');
    item.append(reportUiText('span', 'report-step-number', String(index + 1)), reportUiText('span', 'report-step-label', label), reportUiText('span', 'report-step-value', value));
    list.append(item);
  });
  block.append(list);
  if (later) block.append(reportUiText('p', 'small report-mail-note', 'Принятие письма сервисом не подтверждает получение во входящих.'));
  return block;
}

function buildReportOverview(summary, {compact = false} = {}) {
  const keys = ['found', 'possible', 'not_found', 'unavailable', 'uncertain', 'skipped', 'disabled'];
  const validNumber = value => Number.isSafeInteger(value) && value >= 0;
  const valid = summary && typeof summary === 'object' && [...keys, 'total', 'omitted'].every(key => validNumber(summary[key]));
  const recorded = valid ? keys.reduce((sum, key) => sum + summary[key], 0) : NaN;
  if (!valid || !Number.isSafeInteger(recorded) || recorded + summary.omitted !== summary.total) return reportUiText('p', 'small report-summary-unavailable', 'Краткая сводка для этой проверки недоступна. Подробности могут быть в сохранённом PDF.');
  const number = name => summary[name];
  const block = reportUiText('section', 'report-overview' + (compact ? ' report-overview-compact' : ''), '');
  block.setAttribute('aria-label', 'Краткая сводка проверки');
  const stats = reportUiText('dl', 'report-overview-stats', '');
  for (const [key, label] of [['found', 'Проверки с находками'], ['possible', 'Возможные совпадения'], ['unavailable', 'Недоступные проверки']]) {
    const item = reportUiText('div', '', '');
    item.append(reportUiText('dt', '', label), reportUiText('dd', '', String(number(key))));
    stats.append(item);
  }
  block.append(stats);
  if (!compact) {
    block.append(reportUiText('p', 'small', 'Без находок: ' + number('not_found') + ' · Неопределённые ответы: ' + number('uncertain') + ' · Пропущено: ' + number('skipped') + ' · Отключено: ' + number('disabled') + '.'));
    block.append(reportUiText('p', 'small report-overview-note', 'Счётчики относятся к проверкам источников, а не к числу людей или утечек. Возможные совпадения и неопределённые ответы считаются отдельно. Совпадение не доказывает владельца или угрозу.'));
  }
  if (number('omitted')) block.append(reportUiText('p', 'small', 'Частичная сводка. Проверок вне сохранённой сводки: ' + number('omitted') + '. Полный состав смотрите в исходном PDF.'));
  return block;
}

function buildReportDetails(job, expanded) {
  const details = reportUiText('details', 'job-details', '');
  details.open = typeof expanded === 'boolean' ? expanded : ['accepted', 'searching', 'generating_report', 'sending'].includes(job.status);
  details.append(reportUiText('summary', '', 'Подробнее о проверке'));
  const body = reportUiText('div', 'job-details-body', '');
  body.append(buildReportProgress(job));
  if (job.summary) body.append(buildReportOverview(job.summary));
  body.append(reportUiText('p', 'small report-archive-note', 'Сводка отражает сохранённые результаты. Ранее созданный исходный PDF сохраняет прежнее оформление и группировку показателей; ваши новые отметки доступны в карточке находок и PDF с отметками.'));
  details.append(body);
  return details;
}

function buildFindingNextSteps(item, {onToggle, busy = false} = {}) {
  const block = reportUiText('section', 'finding-next-steps', '');
  block.setAttribute('aria-label', 'Следующие шаги по находке');
  if (item.decision === 'not_mine') {
    block.append(reportUiText('h4', '', 'Исключено из ваших действий'));
    block.append(reportUiText('p', '', 'Вы отметили результат как «Не моё». Персональные рекомендации скрыты; сведения источника сохранены.'));
    return block;
  }
  const advice = item.next_steps;
  if (!advice || typeof advice !== 'object') {
    block.append(reportUiText('h4', '', 'Сначала проверьте принадлежность'));
    block.append(reportUiText('p', '', 'Сверьте сведения с собственными аккаунтами и отметьте «Моё», «Не моё» или «Не уверен». Совпадение само по себе не подтверждает владельца.'));
    return block;
  }
  const title = typeof advice.title === 'string' ? advice.title.slice(0, 150) : 'Следующий шаг';
  block.append(reportUiText('h4', '', title));
  if (typeof advice.text === 'string' && advice.text) block.append(reportUiText('p', '', advice.text.slice(0, 600)));
  if (typeof onToggle === 'function' && Array.isArray(advice.actions) && advice.actions.length) {
    const actions = advice.actions.slice(0, 4);
    block.append(reportUiText('p', 'small action-progress', 'Выполнено ' + actions.filter(action => action.completed === true).length + ' из ' + actions.length + ' · отмечено вами'));
    const list = reportUiText('ul', 'action-checklist', '');
    for (const action of actions) {
      const row = reportUiText('li', '', '');
      const label = reportUiText('label', 'action-check', '');
      const input = document.createElement('input'); input.type = 'checkbox';
      input.dataset.actionId = action.id;
      input.checked = action.completed === true; input.disabled = busy;
      input.onchange = () => onToggle(action.id, input.checked);
      label.append(input, reportUiText('span', '', action.label)); row.append(label); list.append(row);
    }
    block.append(list, reportUiText('p', 'small', 'Отметки сохраняются в этой карточке на срок хранения отчёта. Они не подтверждают устранение риска или принадлежность профиля.'));
  } else if (Array.isArray(advice.steps)) {
    const list = reportUiText('ul', '', '');
    for (const step of advice.steps.filter(step => typeof step === 'string' && step).slice(0, 4)) list.append(reportUiText('li', '', step.slice(0, 600)));
    if (list.children.length) block.append(list);
  }
  return block;
}

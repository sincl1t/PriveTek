'use strict';

function reportUiText(tag, className, text) {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = text;
  return element;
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
  block.append(reportUiText('p', 'report-progress-caption', known ? messages[status] : 'Статус обработки уточняется.'));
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

function buildReportOverview(summary) {
  if (!summary || typeof summary !== 'object') return reportUiText('p', 'small report-summary-unavailable', 'Краткая сводка для этой проверки недоступна. Подробности могут быть в сохранённом PDF.');
  const number = name => Number.isSafeInteger(summary[name]) && summary[name] >= 0 ? summary[name] : 0;
  const block = reportUiText('section', 'report-overview', '');
  block.setAttribute('aria-label', 'Краткая сводка проверки');
  const stats = reportUiText('dl', 'report-overview-stats', '');
  for (const [key, label] of [['found', 'С находками'], ['possible', 'Возможные совпадения'], ['unavailable', 'Недоступные проверки']]) {
    const item = reportUiText('div', '', '');
    item.append(reportUiText('dt', '', label), reportUiText('dd', '', String(number(key))));
    stats.append(item);
  }
  block.append(stats, reportUiText('p', 'small', 'Без находок: ' + number('not_found') + ' · Без точного ответа: ' + number('uncertain') + ' · Пропущено или отключено: ' + (number('skipped') + number('disabled')) + '.'));
  block.append(reportUiText('p', 'small report-overview-note', 'Счётчики относятся к проверкам источников. Совпадение не доказывает владельца или угрозу.'));
  if (number('omitted')) block.append(reportUiText('p', 'small', 'Проверок вне сохранённой сводки: ' + number('omitted') + '. Полный состав смотрите в PDF.'));
  return block;
}

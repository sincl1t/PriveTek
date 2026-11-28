'use strict';
(() => {
  // Keep downloads inside the account page: never navigate to an attachment URL.
  const active = new Map();
  const objectUrls = new Map();
  const MAX_BYTES = 5 * 1024 * 1024; // Same limit as the stored account PDF.
  const TIMEOUT_MS = 30000;
  let generation = 0;
  class DownloadError extends Error {}

  function announce(text, error = false) {
    const box = document.getElementById('report-download-message');
    if (!box) return;
    box.textContent = text;
    box.hidden = !text;
    box.classList.toggle('error', error);
    const dismiss = document.getElementById('report-download-dismiss');
    if (dismiss) dismiss.hidden = !text;
  }

  function reportUrl(link) {
    try {
      const explicit = link.getAttribute('data-report-url');
      const address = explicit === null ? link.href : explicit;
      if (typeof address !== 'string' || !address) return null;
      const url = new URL(address, location.href);
      if (url.origin !== location.origin || url.username || url.password || url.search || url.hash ||
          !/^\/api\/account\/jobs\/[0-9a-f]{32}\/(?:identity\/)?report$/.test(url.pathname)) return null;
      return url;
    } catch (_) { return null; }
  }

  function markBusy(request) {
    for (const link of document.querySelectorAll('[data-report-download]')) {
      if (reportUrl(link)?.href !== request.url.href) continue;
      if (!request.links.has(link)) request.links.set(link, {
        disabled: link.getAttribute('aria-disabled'), busy: link.getAttribute('aria-busy'),
      });
      link.setAttribute('aria-disabled', 'true');
      link.setAttribute('aria-busy', 'true');
      link.classList.add('download-pending');
    }
  }

  function release(request) {
    for (const [link, before] of request.links) {
      for (const [name, value] of [['aria-disabled', before.disabled], ['aria-busy', before.busy]]) {
        if (value === null) link.removeAttribute(name);
        else link.setAttribute(name, value);
      }
      link.classList.remove('download-pending');
    }
  }

  function aborted() {
    const error = new Error('Download aborted');
    error.name = 'AbortError';
    return error;
  }

  function current(request) {
    if (request.generation !== generation || request.controller.signal.aborted) throw aborted();
  }

  function withAbort(promise, signal) {
    if (signal.aborted) return Promise.reject(aborted());
    return new Promise((resolve, reject) => {
      const stop = () => { signal.removeEventListener('abort', stop); reject(aborted()); };
      signal.addEventListener('abort', stop, {once: true});
      Promise.resolve(promise).then(value => {
        signal.removeEventListener('abort', stop); resolve(value);
      }, error => {
        signal.removeEventListener('abort', stop); reject(error);
      });
    });
  }

  function revoke(url) {
    if (!objectUrls.has(url)) return;
    clearTimeout(objectUrls.get(url));
    objectUrls.delete(url);
    URL.revokeObjectURL(url);
  }

  async function download(request) {
    const signal = request.controller.signal;
    const timeout = setTimeout(() => {
      request.timedOut = true;
      request.controller.abort();
    }, TIMEOUT_MS);
    let reader = null, response = null;
    try {
      response = await withAbort(fetch(request.url.href, {
        credentials: 'same-origin', cache: 'no-store', redirect: 'error',
        headers: {'Accept': 'application/pdf'}, signal,
      }), signal);
      current(request);
      if (response.status === 401) throw new DownloadError('Сессия завершилась. Войдите снова и повторите скачивание.');
      if (response.status === 404) throw new DownloadError('Отчёт пока недоступен или срок хранения истёк. Обновите историю перед повторной попыткой.');
      if (response.status === 429) throw new DownloadError('Слишком много запросов. Подождите и повторите скачивание вручную.');
      if (response.status !== 200) throw new DownloadError('Не удалось получить PDF. Подождите и повторите скачивание вручную.');
      const mime = (response.headers.get('content-type') || '').split(';', 1)[0].trim().toLowerCase();
      if (mime !== 'application/pdf') throw new DownloadError('Сервис пока не вернул PDF. Подождите и повторите скачивание вручную.');
      const length = response.headers.get('content-length');
      if (length && /^\d+$/.test(length) && Number(length) > MAX_BYTES) {
        throw new DownloadError('PDF превышает допустимый размер. Обратитесь в поддержку.');
      }
      if (!response.body || typeof response.body.getReader !== 'function') {
        throw new DownloadError('Не удалось прочитать PDF. Повторите скачивание вручную.');
      }
      reader = response.body.getReader();
      const chunks = [];
      const signature = [];
      let size = 0;
      while (true) {
        const part = await withAbort(reader.read(), signal);
        current(request);
        if (part.done) break;
        const chunk = part.value;
        if (!(chunk instanceof Uint8Array) || chunk.byteLength > MAX_BYTES - size) {
          throw new DownloadError('PDF превышает допустимый размер. Обратитесь в поддержку.');
        }
        size += chunk.byteLength;
        for (const byte of chunk) {
          if (signature.length === 5) break;
          signature.push(byte);
        }
        if (signature.length === 5 && String.fromCharCode(...signature) !== '%PDF-') {
          throw new DownloadError('Ответ сервиса не является PDF. Обновите историю и повторите скачивание вручную.');
        }
        chunks.push(chunk);
      }
      if (signature.length !== 5) throw new DownloadError('Получен неполный PDF. Повторите скачивание вручную.');
      current(request);
      const url = URL.createObjectURL(new Blob(chunks, {type: 'application/pdf'}));
      objectUrls.set(url, null);
      try {
        const save = document.createElement('a');
        save.href = url;
        save.download = request.url.pathname.includes('/identity/') ? 'PriveTek-details.pdf' : 'PriveTek-report.pdf';
        save.hidden = true;
        document.body.append(save);
        try { save.click(); } finally { save.remove(); }
        objectUrls.set(url, setTimeout(() => revoke(url), 1000));
      } catch (error) { revoke(url); throw error; }
      announce('PDF передан браузеру для сохранения. Проверьте список загрузок.');
    } catch (error) {
      if (request.generation === generation) {
        announce(request.timedOut
          ? 'Скачивание заняло слишком много времени. Подождите и повторите попытку вручную.'
          : error.name === 'AbortError'
            ? 'Скачивание остановлено. Повторите попытку вручную.'
            : error instanceof DownloadError
              ? error.message
              : 'Не удалось связаться с сервисом. Проверьте соединение и повторите скачивание вручную.', true);
      }
    } finally {
      clearTimeout(timeout);
      try {
        if (reader) Promise.resolve(reader.cancel()).catch(() => {});
        else if (response?.body?.cancel) Promise.resolve(response.body.cancel()).catch(() => {});
      } catch (_) {}
      if (reader) { try { reader.releaseLock(); } catch (_) {} }
      if (active.get(request.url.href) === request) {
        active.delete(request.url.href);
        release(request);
      }
    }
  }

  function click(event) {
    if (event.type === 'auxclick' && event.button !== 1) return;
    const link = event.target?.closest?.('[data-report-download]');
    if (!link || event.defaultPrevented) return;
    event.preventDefault();
    const url = reportUrl(link);
    if (!url) { announce('Не удалось определить адрес отчёта. Обновите страницу кабинета.', true); return; }
    // A second click in the same native double-click sequence is not a retry.
    if (event.detail > 1) return;
    const existing = active.get(url.href);
    if (existing) { markBusy(existing); return; }
    if (link.getAttribute('aria-disabled') === 'true') return;
    const request = {url, controller: new AbortController(), generation, timedOut: false, links: new Map()};
    active.set(url.href, request);
    markBusy(request);
    announce('Подготавливаем PDF к сохранению…');
    // Errors are handled inside download; a click never retries or navigates the page.
    void download(request);
  }

  document.getElementById('report-download-dismiss')?.addEventListener('click', () => announce(''));
  document.addEventListener('click', click);
  document.addEventListener('auxclick', click);
  document.addEventListener('account-signed-out', () => {
    generation++;
    for (const request of active.values()) { request.controller.abort(); release(request); }
    active.clear();
    for (const url of [...objectUrls.keys()]) revoke(url);
    announce('');
  });
})();

(() => {
  const panel = document.querySelector('.rc');
  if (!panel) return;
  const chooser = panel.querySelector('.rc-chooser');
  if (chooser) {
    const select = chooser.querySelector('select');
    chooser.querySelector('button').hidden = true;
    select.addEventListener('change', () => chooser.requestSubmit());
    window.addEventListener('pageshow', () => chooser.reset());
  }
  const search = panel.querySelector('.rc-search');
  const rows = [...panel.querySelectorAll('[data-student]')];
  if (search && rows.length) {
    search.hidden = false;
    const key = text => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    search.querySelector('input').addEventListener('input', ({target}) => {
      const words = key(target.value).trim().split(/\s+/);
      for (const row of rows) row.hidden = !words.every(w => key(row.dataset.student).includes(w));
      panel.querySelector('#rc-no-match').hidden = rows.some(row => !row.hidden);
    });
  }
  const form = panel.querySelector('#rc-comments');
  const mode = form?.querySelector('#rc-auto');
  const overall = form?.querySelector('#rc-overall');
  const status = form?.querySelector('#rc-state');
  const save = form?.querySelector('.rc-save');
  const fields = form ? [...form.querySelectorAll('textarea')] : [];
  const dirty = () => form && (mode.checked !== mode.defaultChecked ||
    fields.some(field => field.value !== field.defaultValue));
  let submitting = false;
  let originalStatus = status?.textContent;
  function refresh() {
    if (!form) return;
    save.hidden = !dirty();
    overall.readOnly = mode.checked;
    if (!mode.checked) {
      status.textContent = 'Le texte personnalisé est conservé même si les notes changent. Pour réactiver l’IA, cochez la case et enregistrez.';
    } else if (!mode.defaultChecked) {
      status.textContent = 'En enregistrant, vous remplacerez votre texte personnalisé par une appréciation automatique.';
    } else {
      status.textContent = dirty() ? 'L’IA tiendra compte de vos modifications après enregistrement.' : originalStatus;
    }
  }
  if (form) {
    refresh();
    form.addEventListener('input', refresh);
    form.addEventListener('reset', () => setTimeout(refresh, 0));
    form.addEventListener('submit', () => { submitting = true; });
    window.addEventListener('pageshow', () => { submitting = false; refresh(); });
    window.addEventListener('beforeunload', event => {
      if (submitting || !dirty()) return;
      event.preventDefault();
      event.returnValue = '';
      if (chooser) chooser.reset();
    });
    for (const link of panel.querySelectorAll('[data-export]')) {
      link.addEventListener('click', event => {
        if (!dirty()) return;
        event.preventDefault();
        save.querySelector('[role=status]').textContent = 'Enregistrez ou annulez les modifications avant le téléchargement.';
        save.querySelector('[type=submit]').focus();
      });
    }
  }

  const ai = panel.querySelector('#rc-ai');
  if (!ai || ai.dataset.ready !== '1') return;
  const {download, csrf, start, end} = ai.dataset;
  const jobs = [...ai.querySelectorAll('[data-input]')];
  if (!download && !jobs.length) return;
  const progress = ai.querySelector('#rc-progress');
  const message = ai.querySelector('#rc-message');
  const retry = ai.querySelector('#rc-retry');
  const skip = ai.querySelector('#rc-skip');
  const labels = new Map([...panel.querySelectorAll('[data-summary-for]')].map(e => [e.dataset.summaryFor,e]));
  const total = jobs.length;
  async function generate(job) {
    const body = new URLSearchParams({action:'synthese', debut:start, fin:end, empreinte:job.dataset.input});
    for (let attempt = 0; attempt < 20; attempt++) {
      const response = await fetch(job.dataset.url, {method:'POST', credentials:'same-origin', body,
        headers:{'X-CSRF-Token':csrf, Accept:'application/json'}, signal:AbortSignal.timeout(35000)});
      if (response.status === 202) {
        await new Promise(resolve => setTimeout(resolve, 1500));
        continue;
      }
      const result = await response.json();
      if (!response.ok || !result.appreciation) throw new Error(result.error || 'Rechargez le bulletin pour réessayer.');
      const label = labels.get(job.dataset.person);
      if (label) {
        label.textContent = 'Rédigée par l’IA';
        label.classList.add('rc-done');
      }
      if (form) {
        const personal = overall.value;
        overall.defaultValue = result.appreciation;
        overall.value = mode.checked ? result.appreciation : personal;
        originalStatus = 'L’appréciation est enregistrée. Elle sera actualisée si les résultats ou les appréciations changent.';
        refresh();
      }
      job.dataset.done = '1';
      return;
    }
    throw new Error('La rédaction prend plus de temps que prévu. Réessayez dans quelques instants.');
  }
  // Limit parallel requests on group downloads. Completed summaries survive a retry.
  async function prepare() {
    const queue = jobs.filter(job => !job.dataset.done);
    retry.hidden = true;
    if (skip) skip.hidden = true;
    progress.classList.remove('rc-warning');
    progress.hidden = !download;
    let failure;
    function count() {
      message.textContent = 'Rédaction des appréciations du bulletin… ' + jobs.filter(j => j.dataset.done).length + ' / ' + total;
    }
    async function worker() {
      while (queue.length && !failure) {
        count();
        try { await generate(queue.shift()); }
        catch (error) {
          failure = error.name === 'Error' ? error.message : 'La rédaction automatique a échoué. Vérifiez la connexion et réessayez.';
        }
      }
    }
    await Promise.all([worker(), worker()]);
    if (failure) {
      message.textContent = failure;
      progress.hidden = retry.hidden = false;
      progress.classList.add('rc-warning');
      if (skip) skip.hidden = false;
      originalStatus = failure;
      refresh();
    } else if (download && !dirty()) {
      message.textContent = 'Les appréciations sont prêtes. Le téléchargement va commencer.';
      window.location.assign(download);
    } else {
      progress.hidden = true;
    }
  }
  if (download) {
    const url = new URL(window.location.href);
    url.searchParams.delete('preparer');
    window.history.replaceState(null, '', url);
  }
  retry.addEventListener('click', prepare);
  prepare();
})();

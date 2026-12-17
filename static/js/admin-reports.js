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
    const input = search.querySelector('input');
    const tabs = panel.querySelector('.rc-status-tabs');
    const buttons = [...tabs.querySelectorAll('button')];
    let state = 'all';
    function filter() {
      const words = key(input.value).trim().split(/\s+/);
      const matches = rows.filter(row => words.every(w => key(row.dataset.student).includes(w)));
      for (const row of rows) row.hidden = !matches.includes(row) || (state !== 'all' && row.dataset.state !== state);
      for (const button of buttons) {
        const value = button.dataset.filter;
        button.setAttribute('aria-pressed', String(value === state));
        button.querySelector('span').textContent = matches.filter(row => value === 'all' || value === row.dataset.state).length;
        button.hidden = value !== 'all' && !rows.some(row => row.dataset.state === value);
      }
      panel.querySelector('#rc-no-match').hidden = rows.some(row => !row.hidden);
    }
    tabs.hidden = false;
    for (const button of buttons) button.addEventListener('click', () => { state = button.dataset.filter; filter(); });
    input.addEventListener('input', filter);
    filter();
  }
  const form = panel.querySelector('#rc-comments');
  const mode = form?.querySelector('#rc-auto');
  const overall = form?.querySelector('#rc-overall');
  const status = form?.querySelector('#rc-state');
  const save = form?.querySelector('.rc-save');
  const propose = form?.querySelector('#rc-generate');
  const fields = form ? [...form.querySelectorAll('textarea')] : [];
  const dirty = () => form && (mode.checked !== mode.defaultChecked ||
    fields.some(field => field.value !== field.defaultValue));
  let submitting = false;
  const release = panel.querySelector('#rc-release-status');
  const recipients = panel.querySelector('#rc-publish');
  if (recipients && location.hash === '#rc-publish') recipients.open = true;
  for (const action of panel.querySelectorAll('.rc-publish-form')) {
    action.addEventListener('submit', event => {
      if (dirty() || panel.querySelector('#rc-proposal:not([hidden])')) {
        event.preventDefault();
        release.textContent = 'Enregistrez ou annulez les modifications du bulletin avant de continuer.';
        release.hidden = false;
      }
    });
  }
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
        save.querySelector('[role=status]').textContent = 'Enregistrez ou annulez les modifications avant d’ouvrir le document.';
        save.querySelector('[type=submit]').focus();
      });
    }

    // This action also works with a personalised text or new, unsaved subject comments.
    // It never replaces the current wording until the administrator accepts the suggestion.
    const subjects = fields.filter(f => f.name.startsWith('matiere_'));
    const reportUrl = form.getAttribute('action');
    const preview = form.querySelector('#rc-proposal');
    const feedback = form.querySelector('#rc-proposal-status');
    const accept = form.querySelector('#rc-accept');
    const discard = form.querySelector('#rc-discard');
    const regularSave = form.querySelector('#bilan [type=submit]');
    const buttons = [...form.querySelectorAll('button')];
    let token = '', revision = 0;
    function notice(text, warning = false) {
      feedback.hidden = !text;
      feedback.className = warning ? 'rc-warning' : 'rc-info';
      feedback.textContent = text;
    }
    function clearProposal() {
      revision++;
      token = '';
      preview.hidden = true;
      regularSave.hidden = false;
      save.hidden = !dirty();
      propose.querySelector('span').textContent = 'Générer maintenant';
      notice('');
    }
    function explainChoice() {
      save.hidden = true;
      const help = mode.checked ? 'La rédaction automatique restera active.' : 'Le texte sera conservé comme appréciation personnalisée.';
      preview.querySelector('#rc-proposal-help').textContent =
        (overall.value.trim() ? 'Si vous acceptez, ce texte remplacera l’appréciation actuelle. ' : '') +
        (subjects.some(f => f.value !== f.defaultValue) ? 'Les appréciations par matière seront aussi enregistrées. ' : '') + help;
    }
    form.addEventListener('input', event => {
      if (event.target !== mode) clearProposal();
      else if (token) explainChoice();
    });
    form.addEventListener('reset', clearProposal);
    discard.addEventListener('click', () => { clearProposal(); propose.focus(); });

    async function requestProposal(apply) {
      if (propose.disabled || (apply && !token)) return;
      if (propose.dataset.evidence !== '1' && !subjects.some(f => f.value.trim())) {
        notice('Saisissez une appréciation dans une matière ou publiez une première note pour lancer la rédaction.', true);
        return;
      }
      const current = revision;
      const body = new URLSearchParams(new FormData(form));
      body.delete('generale');
      body.set('action', apply ? 'retenir' : 'proposer');
      if (apply) body.set('proposition', token);
      for (const b of buttons) b.disabled = true;
      if (apply) for (const f of [...fields, mode]) f.disabled = true;
      notice(apply ? 'Enregistrement en cours…' : 'L’IA rédige une proposition avec les éléments disponibles…');
      try {
        const response = await fetch(reportUrl, {method:'POST', body, credentials:'same-origin',
          headers:{'X-CSRF-Token':body.get('csrf_token'), Accept:'application/json'}, signal:AbortSignal.timeout(35000)});
        const result = await response.json().catch(() => ({}));
        if (current !== revision) {
          notice('Vous avez modifié le bulletin pendant la rédaction. Relancez la génération.', true);
          return;
        }
        if (response.status === 409) {
          clearProposal();
          notice(result.error || 'Le bulletin a changé. Rechargez la page avant de continuer.', true);
          return;
        }
        if (!response.ok || (apply ? !result.saved : !result.proposition || !result.appreciation)) {
          notice(result.error || 'Impossible de traiter la demande. Vérifiez le bulletin et réessayez.', true);
          return;
        }
        if (apply) {
          submitting = true;
          window.history.replaceState(null, '', reportUrl + '#bilan');
          window.location.reload();
          return;
        }
        token = result.proposition;
        notice('');
        preview.querySelector('#rc-proposal-text').textContent = result.appreciation;
        explainChoice();
        preview.hidden = false;
        regularSave.hidden = true;
        propose.querySelector('span').textContent = 'Autre proposition';
        preview.scrollIntoView({block:'nearest'});
      } catch {
        notice(apply ? 'Enregistrement à vérifier. Rechargez le bulletin pour vérifier le texte conservé.' :
          'La rédaction a échoué. Votre texte est conservé. Réessayez dans quelques instants.', true);
      } finally {
        if (!submitting) {
          for (const b of buttons) b.disabled = false;
          if (apply) for (const f of [...fields, mode]) f.disabled = false;
          if (!preview.hidden) accept.focus({preventScroll:true});
        }
      }
    }
    propose.addEventListener('click', () => requestProposal(false));
    accept.addEventListener('click', () => requestProposal(true));
  }

  const ai = panel.querySelector('#rc-ai');
  if (!ai || ai.dataset.ready !== '1') return;
  const {download, csrf, start, end} = ai.dataset;
  const group = panel.querySelector('#rc-prepare-group');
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
      if (release) {
        const reload = document.createElement('a');
        reload.href = window.location.href;
        reload.textContent = 'Actualiser avant validation';
        release.replaceChildren(form ? 'L’appréciation vient d’être rédigée. ' : 'Les appréciations ont changé. ', reload);
        release.hidden = false;
        for (const b of panel.querySelectorAll('.rc-publish-form button')) b.disabled = true;
      }
      job.dataset.done = '1';
      return;
    }
    throw new Error('La rédaction prend plus de temps que prévu. Réessayez dans quelques instants.');
  }
  // Limit parallel requests on group downloads. Completed summaries survive a retry.
  async function prepare() {
    if (propose) propose.disabled = true;
    const queue = jobs.filter(job => !job.dataset.done);
    retry.hidden = true;
    if (skip) skip.hidden = true;
    progress.classList.remove('rc-warning');
    if (group) group.disabled = true;
    progress.hidden = !(download || group);
    if (group) progress.scrollIntoView({block:'center'});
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
    if (propose) propose.disabled = false;
    if (failure) {
      message.textContent = failure;
      progress.hidden = retry.hidden = false;
      progress.classList.add('rc-warning');
      if (skip) skip.hidden = false;
      originalStatus = failure;
      refresh();
    } else if (group) {
      const url = new URL(location.href);
      url.hash = 'rc-publish';
      history.replaceState(null, '', url);
      location.reload();
    } else if (download && !dirty()) {
      message.textContent = 'Les appréciations sont prêtes. Ouverture du PDF…';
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
  if (group) group.addEventListener('click', prepare);
  else if (download || form) prepare();
})();

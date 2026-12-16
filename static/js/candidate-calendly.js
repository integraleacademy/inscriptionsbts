(() => {
  'use strict';
  const endpoint = document.currentScript.dataset.rdvUrl;
  const rows = document.getElementById('directory-rows');
  const panel = document.getElementById('rdv-events');
  const refresh = document.getElementById('rdv-refresh');
  const notice = document.getElementById('rdv-coverage');
  const csrf = document.getElementById('management-dialog')?.dataset.messageCsrf;
  const labels = {
    upcoming: 'RDV à venir', current: 'RDV en cours', past: 'RDV passé',
    answered: 'A répondu', no_answer: 'Sans réponse',
    canceled: 'RDV annulé', rescheduled: 'RDV reporté', none: 'Aucun RDV trouvé',
    verify: 'À vérifier', unavailable: 'Indisponible', checking: 'Vérification…'
  };
  const make = (tag, cls, label) => {
    const node = document.createElement(tag);
    node.className = cls;
    node.textContent = label;
    return node;
  };
  const count = n => n + ' RDV';

  function badge(node, record) {
    const state = record?.state || 'unavailable';
    const label = labels[state];
    const date = record?.date || '';
    const total = record?.count || 0;
    node.dataset.state = state;
    node.querySelector('[data-rdv-label]').textContent = label;
    node.querySelector('[data-rdv-date]').textContent = date;
    const counter = node.querySelector('[data-rdv-count]');
    if (counter) counter.textContent = total > 1 ? 'Voir les ' + count(total) : '';
    const link = node.querySelector('[data-rdv-link]');
    if (link) link.textContent = total > 1 ? 'Voir les ' + count(total) + ' avec Aurélie' : 'RDV avec Aurélie';
    const title = ['Calendly avec Aurélie', node.dataset.person, label, date, total > 1 && count(total), 'Consulter l’historique'].filter(Boolean).join(' · ');
    node.setAttribute('aria-label', title);
    node.title = title;
  }

  function section(title, events, empty) {
    const group = make('section', 'rdv-group', '');
    const heading = make('h3', '', title);
    heading.append(make('span', 'rdv-count', events.length));
    group.append(heading);
    if (!events.length) group.append(make('p', 'rdv-empty', empty));
    for (const event of events) {
      const row = make('article', 'rdv-event', '');
      row.dataset.state = event.state;
      const meta = make('div', 'rdv-info', '');
      meta.append(make('strong', '', event.title));
      const info = [event.host && 'Avec ' + event.host, event.duration && event.duration + ' min'].filter(Boolean);
      if (info.length) meta.append(make('span', '', info.join(' · ')));
      if (event.booked) meta.append(make('small', '', 'Réservé le ' + event.booked));
      if (event.canceled_at) {
        const action = event.state === 'rescheduled' ? 'Reporté le ' : 'Annulé le ';
        meta.append(make('small', '', action + event.canceled_at));
      }
      row.append(make('b', 'rdv-time', event.date), meta, make('span', 'rdv-badge', labels[event.state]));
      group.append(row);
    }
    return group;
  }

  function detail(record, checked) {
    if (!record) {
      document.getElementById('rdv-checked').textContent = 'Horaires de Paris';
      panel.replaceChildren(make('p', 'rdv-empty', 'Impossible de consulter Calendly. Réessayez dans un instant.'));
      return;
    }
    document.getElementById('rdv-checked').textContent = 'Heure de Paris · CRM consulté le ' + checked;
    if (record.state === 'checking') {
      panel.replaceChildren(make('p', 'rdv-empty', 'Recherche des anciens rendez-vous dans Calendly…'));
      return;
    }
    if (record.state === 'verify' || record.state === 'unavailable') {
      panel.replaceChildren(make('p', 'rdv-empty', record.state === 'verify'
        ? 'Vérifiez le nom, l’e-mail et le téléphone du candidat avant de conclure à l’absence de RDV.'
        : 'Aucune donnée fiable disponible pour le moment.'));
      return;
    }
    panel.replaceChildren(
      section('Prochains rendez-vous', record.upcoming, 'Aucun rendez-vous à venir.'),
      section('Historique', record.history, 'Aucun rendez-vous passé, annulé ou reporté.')
    );
    if (record.verify) panel.append(make('p', 'rdv-notice', 'Un rapprochement reste à vérifier. Seuls les RDV identifiés sont affichés.'));
  }

  let pending, retry;
  async function load(attempt = 0) {
    clearTimeout(retry);
    let checking = false;
    pending?.abort();
    pending = new AbortController();
    const {signal} = pending;
    const nodes = [...document.querySelectorAll('[data-rdv]')];
    if (refresh) refresh.disabled = true;
    const warnings = new Set();
    for (let i = 0; i < nodes.length; i += 200) {
      const batch = nodes.slice(i, i + 200);
      let result;
      try {
        const response = await fetch(endpoint, {
          method: 'POST', cache: 'no-store', signal,
          headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf},
          body: JSON.stringify({ids: batch.map(node => node.dataset.rdv), detail: Boolean(panel)})
        });
        if (!response.ok) throw Error();
        const data = await response.json();
        if (!data.ok || !data.rows) throw Error();
        result = data;
        const records = Object.values(data.rows);
        const waiting = records.some(record => record.checking);
        checking ||= waiting;
        if (data.coverage === 'partial' && (!waiting || records.some(record => record.incomplete))) {
          warnings.add('Certains historiques restent incomplets. Les RDV connus restent visibles.');
        }
        if (data.coverage === 'offline') warnings.add('Synchronisation Calendly indisponible. Seuls les RDV déjà connus du CRM sont affichés.');
      } catch {
        if (signal.aborted) return;
        warnings.add('Lecture des RDV indisponible. Actualisez pour réessayer.');
      }
      if (signal.aborted) return;
      for (const node of batch) {
        const record = result?.rows[node.dataset.rdv];
        badge(node, record);
        if (panel) detail(record, result?.checked_at);
      }
    }
    if (checking) {
      warnings.add('Vérification des anciens rendez-vous dans Calendly…');
      if (attempt < 8) retry = setTimeout(() => {
        if (!document.hidden) load(attempt + 1);
      }, Math.min(2000 + attempt * 1000, 8000));
    }
    notice.textContent = [...warnings].join(' ');
    notice.hidden = !warnings.size;
    if (refresh) refresh.disabled = false;
  }

  if (rows) {
    // L’actualisation de la liste remplace les lignes, sans recharger la page.
    new MutationObserver(() => load()).observe(rows, {childList: true});
  }
  if (panel) {
    refresh.addEventListener('click', () => load());
    setInterval(() => { if (!document.hidden && !refresh.disabled) load(); }, 60000);
    const reveal = () => document.getElementById('panel-calendly').scrollIntoView({block: 'start'});
    document.querySelector('[data-rdv]')?.addEventListener('click', () => requestAnimationFrame(reveal));
    if (location.hash === '#calendly') document.addEventListener('DOMContentLoaded', reveal, {once: true});
  }
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && document.querySelector('[data-rdv][data-state="checking"]')) load();
  });
  load();
})();

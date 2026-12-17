(() => {
  'use strict';
  const api = document.currentScript.dataset.memoApi;
  const board = document.querySelector('#pense-betes');
  const shortcut = document.querySelector('[data-memo-link]');
  if (!api || !shortcut) return;
  const badge = shortcut.querySelector('[data-memo-due]');
  const dialog = board?.querySelector('dialog');
  const form = dialog?.querySelector('form');
  const history = board?.querySelector('[data-memo-history]');
  const status = board?.querySelector('.memo-message');
  const field = name => form.elements.namedItem(name);
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    node.className = cls;
    if (text) node.textContent = text;
    return node;
  };
  const labels = {
    note: ['Ajouter une note', 'Modifier la note', 'Ma note', 'Une idée à garder…', 'sun'],
    task: ['Ajouter une tâche', 'Modifier la tâche', 'À faire', 'Une tâche à réaliser…', 'mint'],
    reminder: ['Créer un rappel', 'Modifier le rappel', 'Me rappeler de', 'Une chose à ne pas oublier…', 'sky']
  };
  const dateLabel = value => {
    const [day,hm] = value.split('T');
    return day.split('-').reverse().join('/') + ' à ' + hm.replace(':',' h ');
  };
  let editing, kind, busy = false, timer, last = '', generation = 0, signature;
  const toast = el('aside','memo-alert');
  toast.hidden = true;
  toast.setAttribute('role','status');
  const jump = el('a',''), dismiss = el('button','','×');
  jump.href = board ? '#pense-betes' : shortcut.href;
  dismiss.type = 'button';
  dismiss.setAttribute('aria-label','Masquer cette alerte');
  toast.append(jump,dismiss);
  document.body.append(toast);
  const seenKey = 'ia.memo.alert.' + api;
  function hideAlert() {
    toast.hidden = true;
    try { sessionStorage.setItem(seenKey, last); } catch { /* Optional, no memo content stored. */ }
  }
  dismiss.addEventListener('click',hideAlert);
  jump.addEventListener('click',hideAlert);
  function alerts(state) {
    badge.textContent = state.due || '';
    badge.hidden = !state.due;
    shortcut.closest('details')?.classList.toggle('memo-has-due', Boolean(state.due));
    if (!state.due) { toast.hidden = true; last = ''; return; }
    jump.textContent = state.due === 1 ? '1 rappel en attente' : state.due+' rappels en attente';
    if (last !== state.latest) {
      last = state.latest;
      let seen;
      try { seen = sessionStorage.getItem(seenKey); } catch { /* Storage is optional. */ }
      const bounds = board?.getBoundingClientRect();
      toast.hidden = seen === last || Boolean(bounds && location.hash === '#pense-betes' &&
        bounds.top >= 0 && bounds.top < window.innerHeight - 160);
    }
  }

  function showEditor(type, item = null) {
    if (busy) return;
    editing = item;
    kind = type;
    const [create, edit, label, placeholder, color] = labels[type];
    form.reset();
    form.querySelector('h2').textContent = item ? edit : create;
    form.querySelector('[data-memo-label]').textContent = label;
    field('body').value = item?.body || '';
    field('body').placeholder = placeholder;
    field('color').value = item?.color || color;
    form.querySelector('[data-memo-delete]').hidden = !item;
    const dates = form.querySelector('[data-memo-date]');
    dates.hidden = type === 'note';
    dates.querySelector('span').textContent = type === 'task' ? 'Rappel (facultatif)' : 'Date et heure';
    field('when').required = type === 'reminder';
    field('when').value = item?.when || '';
    form.querySelector('.memo-error').textContent = '';
    dialog.showModal();
    field('body').focus();
  }
  function card(item, now) {
    const row = board.querySelector('[data-memo-card]').content.firstElementChild.cloneNode(true);
    row.dataset.tint = item.color;
    row.dataset.memoId = item.id;
    row.classList.toggle('memo-done', item.done);
    const title = row.querySelector('.memo-text');
    title.textContent = item.body;
    const summary = item.body.slice(0,85);
    const edit = row.querySelector('[data-memo-edit]');
    edit.setAttribute('aria-label','Modifier · '+summary);
    edit.addEventListener('click', () => showEditor(item.kind,item));
    const check = row.querySelector('input');
    check.hidden = item.kind === 'note';
    check.checked = item.done;
    check.setAttribute('aria-label',summary);
    check.addEventListener('change', () => {
      const done = check.checked;
      save({action:'check',done},item).then(saved => {
        if (!saved) check.checked = item.done;
      });
    });
    if (item.when) {
      const line = row.querySelector('.memo-time'), time = line.querySelector('time');
      const due = !item.done && item.remind_at <= now;
      line.hidden = false;
      time.dateTime = item.when;
      time.textContent = (due ? 'Rappel · ' : '') + dateLabel(item.when);
      row.classList.toggle('memo-late', due);
      const later = line.querySelector('button');
      later.hidden = !due;
      later.addEventListener('click', () => save({action:'snooze'},item));
    }
    return row;
  }
  function render(state) {
    alerts(state);
    // Refresh when the next reminder matures. Recheck for other devices on return.
    clearTimeout(timer);
    const delay = state.upcoming ? (state.upcoming - state.now) * 1000 : 120000;
    timer = setTimeout(refresh, Math.max(1000,Math.min(120000,delay)));
    if (!board) return;
    const key = JSON.stringify([state.items,state.latest]);
    if (signature === key) return;
    signature = key;
    const active = [], completed = [];
    for (const item of state.items) (item.done ? completed : active).push(card(item,state.now));
    board.querySelector('[data-memo-list]').replaceChildren(...active);
    history.hidden = !completed.length;
    history.querySelector('summary').textContent = 'Terminés ('+completed.length+')';
    history.querySelector('.memo-list').replaceChildren(...completed);
  }
  function clearPrivateData() {
    clearTimeout(timer);
    signature = null;
    toast.hidden = true;
    badge.hidden = true;
    shortcut.closest('details')?.classList.remove('memo-has-due');
    if (!board) return;
    if (dialog.open) dialog.close();
    form.reset();
    board.querySelectorAll('.memo-list').forEach(list => list.replaceChildren());
    history.hidden = true;
  }
  async function refresh() {
    if (document.hidden || busy) return;
    const turn = ++generation;
    try {
      const headers = board ? {'X-CSRF-Token':board.dataset.memoCsrf} : {};
      const response = await fetch(api + (board ? '' : '?alerts=1'), {headers,cache:'no-store',credentials:'same-origin',redirect:'error'});
      if (turn !== generation) return;
      if (response.status === 403) {
        clearPrivateData();
        if (status) status.textContent = 'Session expirée. Reconnectez-vous pour retrouver vos pense-bêtes';
        return;
      }
      if (!response.ok) throw new Error();
      const state = await response.json();
      if (turn !== generation) return;
      if (status) status.textContent = '';
      render(state);
    } catch {
      if (turn !== generation) return;
      if (status) status.textContent = 'Pense-bêtes indisponibles. Nouvelle tentative dans quelques instants';
      clearTimeout(timer);
      timer = setTimeout(refresh,30000);
    }
  }
  async function save(change, item) {
    if (busy) return;
    ++generation;
    busy = true;
    const message = dialog.open ? form.querySelector('.memo-error') : status;
    message.textContent = '';
    if (item) Object.assign(change,{id:item.id,version:item.version});
    const controls = [...board.querySelectorAll('button,input'),...form.querySelectorAll('button,input,textarea')];
    controls.forEach(n => n.disabled = true);
    let reload = false;
    try {
      const response = await fetch(api, {
        method:'POST', credentials:'same-origin', cache:'no-store', redirect:'error',
        headers:{'Content-Type':'application/json','X-CSRF-Token':board.dataset.memoCsrf},
        body: JSON.stringify(change)
      });
      const state = await response.json().catch(() => ({}));
      if (response.status === 403) {
        clearPrivateData();
        status.textContent = 'Session expirée. Rechargez la page';
      } else if (response.status === 409 || response.status === 404) {
        reload = true;
        message.textContent = 'Ce pense-bête a changé. Fermez puis rouvrez-le pour voir la dernière version';
      } else if (!response.ok) {
        message.textContent = state.message || 'Impossible d’enregistrer. Réessayez dans quelques instants';
        reload = dialog.open;
      } else {
        if (dialog.open) dialog.close();
        status.textContent = '';
        render(state);
        return true;
      }
    } catch {
      message.textContent = 'Enregistrement non confirmé. Vérifiez la connexion';
    } finally {
      controls.forEach(n => n.disabled = false);
      busy = false;
      if (reload) refresh();
    }
  }
  if (board) {
    document.body.append(dialog);
    board.querySelectorAll('[data-new-memo]').forEach(button => button.addEventListener('click', () => showEditor(button.dataset.newMemo)));
    form.querySelectorAll('[data-memo-close],[data-memo-cancel]').forEach(b => b.addEventListener('click', () => dialog.close()));
    dialog.addEventListener('cancel', e => { if (busy) e.preventDefault(); });
    dialog.addEventListener('close', () => { form.reset(); editing = null; });
    form.querySelector('[data-memo-delete]').addEventListener('click', () => {
      if (editing && window.confirm('Supprimer ce pense-bête ?')) save({action:'delete'},editing);
    });
    form.addEventListener('submit', event => {
      event.preventDefault();
      save({action:editing ? 'edit' : 'create',kind,body:field('body').value.trim(),color:field('color').value,
            when:field('when').value},editing);
    });
    shortcut.href = '#pense-betes';
  }
  window.addEventListener('pagehide', () => { clearTimeout(timer); ++generation; clearPrivateData(); });
  window.addEventListener('pageshow', event => { if (event.persisted) refresh(); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
  refresh();
})();

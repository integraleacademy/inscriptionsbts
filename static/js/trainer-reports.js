(() => {
  'use strict';
  const page = document.querySelector('.trp');
  if (!page) return;
  const one = (selector, root=page) => root.querySelector(selector);
  const all = (selector, root=page) => Array.from(root.querySelectorAll(selector));
  for (const select of all('[data-jump]')) {
    const initial = select.value;
    select.addEventListener('change', () => {
      const url = select.value;
      select.value = initial;
      window.location.assign(url);
    });
    window.addEventListener('pageshow', () => { select.value = initial; });
  }
  const form = one('#trp-form');
  if (!form) return;
  const fieldset = one('fieldset',form), submit = one('button[type=submit]',form);
  const search = one('#trp-search'), missing = one('#trp-missing'), feedback = one('#trp-message');
  const key = value => value.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
  const rows = all('[data-candidate]').map(node => ({
    node, id:node.dataset.candidate, name:key(one('.trp-name',node).textContent),
    text:one('[data-appraisal]',node)
  }));
  function filter() {
    const words = key(search.value.trim()).split(/\s+/);
    rows.forEach(row => {
      row.node.hidden = (missing.checked && !!row.text.value.trim()) || !words.every(w => row.name.includes(w));
    });
    one('#trp-empty').hidden = rows.some(row => !row.node.hidden);
  }
  search.addEventListener('input', filter);
  search.addEventListener('keydown', e => { if (e.key === 'Enter') e.preventDefault(); });
  missing.addEventListener('change', filter);
  const changed = input => input.value !== input.defaultValue;
  const dirty = () => rows.some(r => changed(r.text));
  let busy = false, saved = false;
  const dates = {debut:form.dataset.start,fin:form.dataset.end};
  const action = part => {
    const url = new URL(form.action);
    url.pathname += '/' + part;
    return url.href;
  };
  const draft = JSON.parse(one('#trp-draft').textContent);
  const stale = [];
  for (const edit of draft?.rows || []) {
    const row = rows.find(row => row.id === edit.id);
    if (!row) continue;
    if (row.text.defaultValue !== edit.initial) {
      stale.push(row.name);
      const note = document.createElement('p');
      note.className = 'trp-error';
      note.textContent = 'Cette appréciation a changé. Votre ancien brouillon était « ' + edit.text + ' ». Vérifiez la saisie avant de continuer.';
      row.text.parentNode.after(note);
    } else row.text.value = edit.text;
  }
  const autosave = window.teacherDraft({
    url:action('brouillon'), csrf:form.dataset.csrf, initial:draft, disabled:fieldset.disabled,
    discard:one('#trp-discard'), status:one('#trp-progress'),
    read(clear) {
      const edits = clear ? [] : rows.filter(r => changed(r.text)).map(r => ({
        id:r.id, text:r.text.value, initial:r.text.defaultValue
      }));
      return {rows:edits, payload:{...dates,appreciations:edits}};
    }
  });
  missing.checked = location.hash === '#manquantes' && !stale.length && !draft;
  for (const row of rows) {
    const button = one('[data-suggest]',row.node);
    if (!button || fieldset.disabled) continue;
    const card = one('.trp-suggestion',row.node), note = one('p',card), apply = one('[data-use]',card);
    button.addEventListener('click', async () => {
      if (busy || !confirm('Envoyer à OpenAI les résultats publiés, les commentaires des devoirs et vos observations pour cette matière ? Le nom de l’étudiant est masqué. Évitez les informations personnelles. Vous pourrez relire la proposition.')) return;
      const text = row.text.value;
      button.disabled = true;
      apply.hidden = true;
      card.hidden = false;
      note.textContent = 'Préparation de la proposition…';
      try {
        const response = await fetch(action('proposer'),{method:'POST',credentials:'same-origin',cache:'no-store',
          headers:{'Content-Type':'application/json','X-CSRF-Token':form.dataset.csrf},
          body:JSON.stringify({...dates,id:row.id,text,consent:true})});
        const data = await response.json().catch(() => ({}));
        if (!response.ok || !data.ok) throw new Error(data.message || 'Proposition indisponible. Réessayez plus tard.');
        note.textContent = data.text;
        apply.hidden = false;
        apply.onclick = () => {
          if (text !== row.text.value && !confirm('Remplacer les modifications faites depuis votre demande ?')) return;
          row.text.value = data.text;
          row.text.dispatchEvent(new Event('input',{bubbles:true}));
          row.text.focus();
          card.hidden = true;
        };
      } catch (e) { note.textContent = e.message; }
      finally { button.disabled = false; }
    });
    one('[data-ignore]',card).onclick = () => { card.hidden = true; };
  }
  function refresh() {
    const n = rows.filter(r => r.text.value.trim()).length;
    one('#trp-count').textContent = n + ' / ' + rows.length + ' appréciations renseignées';
    submit.disabled = fieldset.disabled || busy || !dirty();
    if (busy) return;
    feedback.classList.remove('trp-error');
    feedback.textContent = '';
  }
  form.addEventListener('input', e => {
    if (e.target.matches('[data-appraisal]')) autosave.schedule();
    refresh();
  });
  form.addEventListener('change', refresh);
  window.addEventListener('beforeunload', e => {
    if (!saved && (busy || autosave.pending())) { e.preventDefault(); e.returnValue = ''; }
  });
  window.addEventListener('pageshow', e => {
    if (e.persisted && saved) { window.location.reload(); return; }
    filter(); refresh();
  });
  filter(); refresh();
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || fieldset.disabled || !dirty() || !form.reportValidity()) return;
    const data = {debut:form.dataset.start, fin:form.dataset.end,
      appreciations:rows.filter(r => changed(r.text)).map(r => ({
        id:r.id, text:r.text.value, initial:r.text.defaultValue
      }))
    };
    busy = true;
    fieldset.disabled = true;
    feedback.textContent = 'Enregistrement en cours…';
    try {
      data.revision = await autosave.pause();
      const response = await fetch(form.action, {method:'POST', credentials:'same-origin', cache:'no-store',
        headers:{'Content-Type':'application/json','X-CSRF-Token':form.dataset.csrf},body:JSON.stringify(data)});
      const answer = await response.json().catch(() => ({}));
      if (!response.ok || !answer.ok) throw new Error(answer.message || 'Échec de l’enregistrement. Vérifiez votre connexion.');
      saved = true;
      autosave.dispose();
      window.location.replace(answer.url);
    } catch (error) {
      fieldset.disabled = false;
      busy = false;
      autosave.resume();
      feedback.textContent = error.message;
      feedback.classList.add('trp-error');
    }
  });
})();

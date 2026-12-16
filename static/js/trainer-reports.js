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
  function refresh() {
    const n = rows.filter(r => r.text.value.trim()).length;
    one('#trp-count').textContent = n + ' / ' + rows.length + ' appréciations renseignées';
    submit.disabled = fieldset.disabled || busy || !dirty();
    if (busy) return;
    feedback.classList.remove('trp-error');
    feedback.textContent = dirty() ? 'Modifications non enregistrées' : '';
  }
  form.addEventListener('input', refresh);
  form.addEventListener('change', refresh);
  window.addEventListener('beforeunload', e => {
    if (!saved && (busy || dirty())) { e.preventDefault(); e.returnValue = ''; }
  });
  window.addEventListener('pageshow', e => {
    if (e.persisted && saved) { window.location.reload(); return; }
    filter(); refresh();
  });
  refresh();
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
      const response = await fetch(form.action, {method:'POST', credentials:'same-origin', cache:'no-store',
        headers:{'Content-Type':'application/json','X-CSRF-Token':form.dataset.csrf},body:JSON.stringify(data)});
      const answer = await response.json().catch(() => ({}));
      if (!response.ok || !answer.ok) throw new Error(answer.message || 'Échec de l’enregistrement. Vérifiez votre connexion.');
      saved = true;
      window.location.replace(answer.url);
    } catch (error) {
      fieldset.disabled = false;
      busy = false;
      feedback.textContent = error.message;
      feedback.classList.add('trp-error');
    }
  });
})();

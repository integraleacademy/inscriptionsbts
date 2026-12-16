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
  const mode = form.dataset.mode, publish = one('[name=publish]'), scale = one('[name=scale]');
  const fields = all('.trp-create input');
  const key = value => value.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
  const rows = all('[data-candidate]').map(node => ({
    node, id:node.dataset.candidate, name:key(one('.trp-name',node).textContent),
    text:one('[data-appraisal]',node), score:one('[data-score]',node), status:one('[data-status]',node),
    comment:one('[data-feedback]',node)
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
  const gradeChanged = row => row.score && (changed(row.score) || changed(row.comment) ||
    row.status.value !== (Array.from(row.status.options).find(o => o.defaultSelected)?.value || 'pending'));
  const editingGrades = () => fields.some(changed) || publish?.checked || rows.some(gradeChanged);
  const dirty = () => editingGrades() || rows.some(r => changed(r.text));
  let busy = false, saved = false;
  function refresh() {
    const n = rows.filter(r => r.text.value.trim()).length;
    one('#trp-count').textContent = n + ' / ' + rows.length + ' appréciations renseignées';
    submit.disabled = fieldset.disabled || busy || !dirty();
    if (busy) return;
    submit.textContent = publish?.checked ? 'Enregistrer et publier les notes' :
      mode === 'summary' || (mode === 'edit' && !editingGrades()) ? 'Enregistrer les appréciations' :
      publish ? 'Enregistrer le brouillon' : 'Enregistrer les modifications';
    feedback.classList.remove('trp-error');
    feedback.textContent = dirty() ? 'Modifications non enregistrées' : '';
  }
  const syncStatus = ({status,score}) => {
    score.disabled = ['absent','exempt'].includes(status.value);
    score.required = status.value === 'graded';
  };
  if (mode !== 'summary') {
    for (const row of rows) {
      syncStatus(row);
      row.score.addEventListener('input', () => {
        row.status.value = row.score.value === '' ? 'pending' : 'graded';
        syncStatus(row);
      });
      row.status.addEventListener('change', () => {
        if (row.status.value !== 'graded') row.score.value = '';
        syncStatus(row);
      });
    }
    scale?.addEventListener('input', () => rows.forEach(row => {row.score.max = scale.value;}));
  }
  form.addEventListener('input', refresh);
  form.addEventListener('change', refresh);
  form.addEventListener('invalid', event => {
    const row = event.target.closest('[data-candidate]');
    if (row?.hidden) { search.value=''; missing.checked=false; filter(); }
    const details = event.target.closest('details');
    if (details) details.open = true;
  },true);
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
    if (mode === 'new' || (mode === 'edit' && editingGrades())) {
      data.evaluation = {
        version:Number(form.dataset.version), publish:form.dataset.published === '1' || !!publish?.checked,
        students:rows.map(r => ({id:r.id,score:r.score.value,status:r.status.value,comment:r.comment.value}))
      };
      if (mode === 'new') Object.assign(data.evaluation,{
        title:one('[name=title]').value, evaluation_date:one('[name=date]').value,
        scale:scale.value, coefficient:one('[name=coefficient]').value
      });
    }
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

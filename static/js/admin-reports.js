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
  if (!form) return;
  const save = form.querySelector('.rc-save');
  const fields = [...form.querySelectorAll('textarea')];
  const dirty = () => fields.some(field => field.value !== field.defaultValue);
  form.addEventListener('input', () => { save.hidden = !dirty(); });
  form.addEventListener('reset', () => { save.hidden = true; });
  let submitting = false;
  form.addEventListener('submit', () => { submitting = true; });
  window.addEventListener('pageshow', () => { submitting = false; save.hidden = !dirty(); });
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
})();

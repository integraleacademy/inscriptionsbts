(() => {
  'use strict';
  const selectionKey = key => 'company-portfolio:' + key;
  const completed = document.querySelector('[data-completed-selection]');
  if (completed) {
    try {
      const key = selectionKey(completed.dataset.completedSelection);
      if (sessionStorage.getItem(key + ':completed') !== completed.dataset.mailingId) {
        sessionStorage.removeItem(key);
        sessionStorage.setItem(key + ':completed', completed.dataset.mailingId);
      }
    } catch { /* The directory also works when browser storage is disabled. */ }
  }

  const recipients = document.querySelectorAll('input[name="recipient"]');
  const recipientCount = document.querySelector('[data-recipient-count]');
  if (recipientCount) {
    function updateRecipients() {
      const addresses = new Set([...recipients].filter(r => r.checked).map(r => r.dataset.email));
      recipientCount.textContent = addresses.size + (addresses.size > 1 ? ' adresses en CCI' : ' adresse en CCI');
      recipientCount.closest('form').querySelector('[type="submit"]').disabled = !addresses.size;
    }
    recipients.forEach(input => input.addEventListener('change', updateRecipients));
    updateRecipients();
  }

  const form = document.getElementById('company-selection');
  if (!form) return;
  const key = selectionKey(form.dataset.selectionKey);
  const boxes = [...document.querySelectorAll('input[name="company_id"]')];
  const page = document.querySelector('[data-select-page]');
  const all = form.querySelector('[data-select-results]');
  const clear = form.querySelector('[data-clear-selection]');
  const resultIds = JSON.parse(document.getElementById('company-result-ids').textContent);
  const selected = new Set();
  function restore() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(key) || '[]');
      selected.clear();
      if (Array.isArray(saved)) saved.forEach(id => selected.add(id));
    } catch { /* Keep the current selection in memory. */ }
    render();
  }
  function render() {
    boxes.forEach(box => { box.checked = selected.has(box.value); });
    if (page) {
      const count = boxes.filter(box => box.checked).length;
      page.checked = boxes.length > 0 && count === boxes.length;
      page.indeterminate = count > 0 && count < boxes.length;
    }
    form.querySelector('[data-selection-count]').textContent = selected.size +
      (selected.size > 1 ? ' entreprises sélectionnées' : ' entreprise sélectionnée');
    form.querySelector('[type="submit"]').disabled = !selected.size;
    clear.hidden = !selected.size;
    if (all) all.hidden = resultIds.every(id => selected.has(id));
  }
  function save() {
    try { sessionStorage.setItem(key, JSON.stringify([...selected])); } catch { /* In-memory fallback. */ }
    render();
  }
  boxes.forEach(box => box.addEventListener('change', () => {
    if (box.checked) selected.add(box.value); else selected.delete(box.value);
    save();
  }));
  page?.addEventListener('change', () => {
    boxes.forEach(box => { if (page.checked) selected.add(box.value); else selected.delete(box.value); });
    save();
  });
  all?.addEventListener('click', () => { resultIds.forEach(id => selected.add(id)); save(); });
  clear.addEventListener('click', () => { selected.clear(); save(); });
  form.addEventListener('formdata', event => {
    event.formData.delete('company_id');
    selected.forEach(id => event.formData.append('company_id', id));
  });
  window.addEventListener('pageshow', event => { if (event.persisted) restore(); });
  restore();
})();

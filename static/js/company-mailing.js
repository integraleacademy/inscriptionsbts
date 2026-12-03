(() => {
  const form = document.getElementById('company-message-form');
  if (!form) return;
  const preview = document.getElementById('apercu-email');
  const feedback = form.querySelector('[data-review-status]');
  const count = form.querySelector('[data-recipient-count]');
  const senderAddress = document.getElementById('company-sender-address');

  function updateSelection() {
    const addresses = new Set([...form.querySelectorAll('[name="recipient"]:checked')].map(input => input.dataset.email));
    count.textContent = addresses.size + (addresses.size > 1 ? ' adresses en CCI' : ' adresse en CCI');
    form.querySelector('[data-preview-button]').disabled = !addresses.size;
    const sender = form.querySelector('[name="sender_id"]:checked');
    senderAddress.textContent = sender ? 'Expéditeur et adresse de réponse : ' + sender.dataset.email : '';
  }

  function invalidatePreview(event) {
    if (!preview || preview.hidden || !event.target.name) return;
    preview.hidden = true;
    preview.querySelector('[name="preview_token"]').disabled = true;
    feedback.textContent = 'Le message a été modifié. Prévisualisez-le à nouveau avant l’envoi.';
    feedback.hidden = false;
  }
  form.addEventListener('input', invalidatePreview);
  form.addEventListener('change', event => {
    invalidatePreview(event);
    updateSelection();
  });
  preview?.querySelector('[data-edit-message]').addEventListener('click', () => form.elements.subject.focus());
  updateSelection();

  window.setupEmailAssistant({
    form, endpoint: form.dataset.assistantUrl, csrf: form.elements.csrf_token.value,
    context: () => ({
      channel: 'email', sender_id: form.elements.sender_id.value,
      subject: form.elements.subject.value, body: form.elements.body.value,
    }),
  });
})();

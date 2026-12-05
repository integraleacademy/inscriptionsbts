(() => {
  'use strict';
  const page = document.querySelector('[data-access-preview]');
  const messages = JSON.parse(page.querySelector('[data-access-messages]').textContent);
  const select = page.querySelector('#access-recipient');
  const button = page.querySelector('[data-access-send]');
  const frame = page.querySelector('[data-access-frame]');
  const status = page.querySelector('[data-access-status]');
  const results = page.querySelector('[data-access-results]');

  function showMessage() {
    const message = messages[Number(select.value)];
    page.querySelector('[data-access-sender]').textContent = message.sender;
    page.querySelector('[data-access-to]').textContent = message.recipient;
    page.querySelector('[data-access-subject]').textContent = message.subject;
    frame.srcdoc = message.html;
  }

  async function send(message) {
    const response = await fetch(message.send_url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-CSRF-Token': page.dataset.csrf},
      body: JSON.stringify({preset: 'enrollment_access', preview_token: message.token})
    });
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.error || 'Envoi non confirmé.');
  }

  function protectSending(event) {
    event.preventDefault();
    event.returnValue = '';
  }

  button.addEventListener('click', async () => {
    if (button.disabled) return;
    button.disabled = true;
    results.hidden = false;
    window.addEventListener('beforeunload', protectSending);
    const list = results.querySelector('ul');
    const entries = messages.map(message => {
      const row = document.createElement('li');
      const name = document.createElement('a');
      name.href = message.sheet_url;
      name.textContent = message.name + ' · ' + message.recipient;
      const outcome = document.createElement('span');
      outcome.textContent = 'En attente';
      row.append(name, outcome);
      list.append(row);
      return outcome;
    });
    let next = 0, finished = 0, sent = 0;
    status.textContent = 'Envoi en cours…';
    async function sendNext() {
      while (next < messages.length) {
        const index = next++;
        const outcome = entries[index];
        outcome.textContent = 'Envoi en cours…';
        try {
          await send(messages[index]);
          outcome.textContent = 'Envoyé';
          outcome.className = 'access-sent';
          sent++;
        } catch (error) {
          outcome.textContent = error instanceof TypeError || error instanceof SyntaxError
            ? 'Envoi non confirmé. Consultez l’historique de la fiche avant de réessayer.'
            : error.message;
          outcome.className = 'access-failed';
        }
        status.textContent = ++finished + ' / ' + messages.length + ' dossiers traités.';
      }
    }
    try {
      await Promise.all(Array.from({length: Math.min(3, messages.length)}, sendNext));
      const failed = messages.length - sent;
      status.textContent = sent + ' e-mail' + (sent > 1 ? 's envoyés.' : ' envoyé.')
        + (failed ? ' ' + failed + ' envoi' + (failed > 1 ? 's à vérifier.' : ' à vérifier.') : '');
    } finally {
      window.removeEventListener('beforeunload', protectSending);
      button.hidden = true;
    }
  });

  select.addEventListener('change', showMessage);
  showMessage();
})();

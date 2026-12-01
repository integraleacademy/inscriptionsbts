(() => {
  const panel = document.getElementById('london-panel-facture');
  if (!panel) return;
  const message = panel.querySelector('[data-invoice-message]');
  const refresh = panel.querySelector('[data-invoice-refresh]');
  const download = panel.querySelector('[data-invoice-download]');
  const template = panel.querySelector('template');
  const box = template.parentElement;
  let form, invoice, busy = false, initialized = false;

  function note(text) { message.textContent = text; }
  function euros(value) { return Number(String(value).trim().replace(',', '.')); }
  async function result(response) {
    if (response.status === 403 || response.redirected) throw new Error('Reconnectez-vous puis rouvrez la fiche de l’apprenti.');
    const body = await response.json().catch(() => null);
    if (!response.ok || !body?.invoice) {
      const problem = new Error(body?.error || 'La facturation est indisponible. Réessayez dans quelques instants.');
      problem.fields = body?.fields || [];
      throw problem;
    }
    return body.invoice;
  }
  function showForm() {
    if (!form) {
      box.append(template.content.cloneNode(true));
      form = box.querySelector('form');
      const amount = form.elements.amount;
      const details = form.querySelector('[data-invoice-details]');
      const next = form.querySelector('[data-invoice-next]');
      const contract = form.elements.contract_id;
      function prefill() {
        const selected = contract?.selectedOptions[0]?.dataset || {};
        for (const key of ['deca', 'dossier', 'payer']) {
          const field = form.elements[key];
          field.value = selected[key] || '';
          field.readOnly = Boolean(field.value);
        }
        // Additional billing fields apply only to the previously reviewed OPCO.
        for (const key of ['tax', 'street', 'postcode', 'city']) {
          const field = form.elements[key];
          field.value = ''; field.disabled = true; field.parentElement.hidden = true;
        }
      }
      contract?.addEventListener('change', prefill);
      prefill();
      function checkAmount() {
        const value = euros(amount.value);
        amount.setCustomValidity(!Number.isFinite(value) || value <= 0 ? 'Saisissez un montant supérieur à zéro.' : '');
        return amount.reportValidity();
      }
      amount.addEventListener('input', () => amount.setCustomValidity(''));
      next.addEventListener('click', () => {
        if (!checkAmount()) return;
        next.hidden = true; details.hidden = false;
        (details.querySelector('input:enabled:not([readonly])') || details.querySelector('button')).focus();
      });
      amount.addEventListener('keydown', event => {
        if (event.key === 'Enter' && details.hidden) { event.preventDefault(); next.click(); }
      });
      form.addEventListener('submit', async event => {
        event.preventDefault();
        if (busy || details.hidden || !checkAmount()) return;
        busy = true;
        const submit = form.querySelector('[type=submit]');
        submit.disabled = true; form.setAttribute('aria-busy', 'true');
        note('Génération de la facture Qonto en cours…');
        try {
          const response = await fetch(panel.dataset.invoiceUrl, {method: 'POST', body: new FormData(form), headers: {Accept:'application/json'}});
          const receipt = await result(response);
          const matches = euros(receipt.amount) === euros(amount.value)
            && ['first_name', 'last_name', 'deca', 'dossier'].every(key => receipt[key] === form.elements[key].value.trim());
          await show(receipt, matches);
          if (!matches && receipt.status === 'issued') {
            note('Une facture existe déjà pour ce séjour : ' + receipt.number + ' · ' + total(receipt) + '. Vous pouvez télécharger son PDF.');
          }
        } catch (error) {
          if (error.fields?.length) {
            for (const key of error.fields) {
              const field = form.elements.namedItem(key);
              if (!field) continue;
              field.parentElement.hidden = false; field.disabled = false; field.required = true;
            }
            form.elements.namedItem(error.fields[0])?.focus();
          }
          note(error.message);
        } finally {
          busy = false; submit.disabled = false; form.removeAttribute('aria-busy');
        }
      });
    }
    form.hidden = false;
  }
  async function downloadPdf() {
    note('Téléchargement du PDF Qonto…');
    for (let attempt = 0; attempt < 6; attempt++) {
      const response = await fetch(panel.dataset.pdfUrl, {headers:{Accept:'application/pdf'}, cache:'no-store'});
      if (response.ok && response.headers.get('Content-Type')?.includes('application/pdf')) {
        const url = URL.createObjectURL(await response.blob());
        const a = document.createElement('a');
        a.href = url; a.download = 'Facture-mobilite-' + invoice.number.replace(/[^\w.-]/g, '-') + '.pdf';
        document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 30000);
        note('Facture ' + invoice.number + ' · ' + total(invoice) + ' · ' + invoice.payer + '. PDF téléchargé.');
        return;
      }
      if (response.status !== 409 || attempt === 5) break;
      await new Promise(resolve => setTimeout(resolve, 2000));
    }
    throw new Error('La facture ' + invoice.number + ' est créée. Utilisez « Télécharger le PDF » pour récupérer le document.');
  }
  function total(data) {
    return euros(data.amount).toLocaleString('fr-FR', {style:'currency', currency:'EUR'});
  }
  async function show(data, autoDownload) {
    invoice = data; refresh.hidden = true; download.hidden = true;
    if (invoice.status === 'none') { note(''); showForm(); return; }
    if (form) form.hidden = true;
    if (invoice.status === 'pending') {
      refresh.hidden = false;
      note('Création en cours de vérification auprès de Qonto. Référence ' + invoice.reference + '.');
      if (autoDownload) {
        for (let attempt = 0; attempt < 5; attempt++) {
          await new Promise(resolve => setTimeout(resolve, 2200));
          const state = await result(await fetch(panel.dataset.invoiceUrl, {cache:'no-store'}));
          if (state.status === 'issued') { await show(state, true); return; }
        }
      }
      return;
    }
    download.hidden = false;
    note('Facture ' + invoice.number + ' · ' + total(invoice) + ' · ' + invoice.payer + '.');
    if (autoDownload) await downloadPdf();
  }
  async function load(downloadWhenFound = false) {
    if (busy) return;
    busy = true; refresh.disabled = true; note('Vérification de la facture…');
    try {
      await show(await result(await fetch(panel.dataset.invoiceUrl, {cache:'no-store'})), downloadWhenFound);
    } catch (error) { note(error.message); refresh.hidden = false; }
    finally { busy = false; refresh.disabled = false; }
  }
  download.addEventListener('click', async event => {
    event.preventDefault();
    if (busy) return;
    busy = true;
    try { await downloadPdf(); } catch (error) { note(error.message); }
    finally { busy = false; }
  });
  refresh.addEventListener('click', () => load(invoice?.status === 'pending'));
  function opened() {
    if (panel.hidden || initialized) return;
    initialized = true; load();
  }
  new MutationObserver(opened).observe(panel, {attributes:true, attributeFilter:['hidden']});
  opened();
})();

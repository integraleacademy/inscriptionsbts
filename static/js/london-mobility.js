(() => {
  const root = document.querySelector('[data-london-workspace]');
  if (!root) return;
  const get = selector => root.querySelector(selector);
  const tabs = [...root.querySelectorAll('[data-london-tab]')];
  const feedback = get('[data-ln-feedback]');
  const statusURL = root.dataset.statusUrl;
  const storageKey = 'london-return:' + statusURL;
  let waiting = false, saving = false, polling = false, lastChecked = 0;
  let selected = root.dataset.current;
  function select(key, focus = false) {
    if (!tabs.some(tab => tab.dataset.londonTab === key)) return;
    selected = key;
    history.replaceState({...history.state, londonStep:key}, "");
    tabs.forEach(tab => {
      const current = tab.dataset.londonTab === key;
      tab.setAttribute('aria-selected', String(current));
      tab.tabIndex = current ? 0 : -1;
      document.getElementById('london-panel-' + tab.dataset.londonTab).hidden = !current;
    });
    if (focus) document.getElementById('london-panel-' + key).focus();
  }
  function notice(message, warn = false, node = feedback) {
    node.textContent = message;
    node.classList.toggle('warn', warn);
    node.hidden = false;
    node.scrollIntoView({block:'nearest'});
  }
  // Restore a step only for the reload we initiated. A new visit always
  // opens the next relevant task, even after an earlier billing visit.
  function reload(step, message = '') {
    try { sessionStorage.setItem(storageKey, JSON.stringify({step,message})); } catch (_) {}
    location.hash = 'londres';
    location.reload();
  }
  try {
    const back = JSON.parse(sessionStorage.getItem(storageKey) || 'null');
    sessionStorage.removeItem(storageKey);
    if (!back && history.state?.londonStep) select(history.state.londonStep);
    if (back) {
      select(back.step);
      if (back.message) notice(back.message);
    }
  } catch (_) {}
  tabs.forEach((tab,index) => {
    tab.addEventListener('click', () => select(tab.dataset.londonTab));
    tab.addEventListener('keydown', event => {
      const move = {ArrowUp:-1,ArrowLeft:-1,ArrowDown:1,ArrowRight:1};
      if (!move[event.key] && !['Home','End'].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
        : (index + move[event.key] + tabs.length) % tabs.length;
      tabs[next].focus(); select(tabs[next].dataset.londonTab);
    });
  });
  // The applicant header can occupy most of the viewport on mobile.
  if (location.hash === '#londres' && !history.state?.londonStep) {
    requestAnimationFrame(() => {
      if (root.getClientRects().length && window.scrollY < 10) {
        const nav = document.querySelector('.sheet-tabs');
        document.getElementById('tab-londres')?.scrollIntoView({block:'nearest',inline:'center'});
        nav?.scrollIntoView({block:'start'});
      }
    });
  }
  const stay = get('[data-ln-stay-dialog]');
  if (stay) {
    stay.append(stay.querySelector('template').content.cloneNode(true));
    get('[data-ln-edit-stay]').addEventListener('click', () => stay.showModal());
    stay.addEventListener('close', () => {
      const form = stay.querySelector('form');
      form.reset(); delete form.dataset.lnDirty;
      form.querySelector('[data-mobility-message]').hidden = true;
    });
  }
  root.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button) return;
    if (button.hasAttribute('data-ln-close')) button.closest('dialog').close();
    if (button.dataset.londonOpen) select(button.dataset.londonOpen, true);
    if (button.dataset.lnCategory) {
      select('documents');
      const category = get('[data-ln-upload] select');
      if (category) { category.value = button.dataset.lnCategory; category.focus(); }
    }
  });
  root.addEventListener('input', event => {
    const form = event.target.form;
    if (form && !form.matches('[data-london-send]')) form.dataset.lnDirty = '1';
  });
  function otherEdits(form) {
    return [...root.querySelectorAll('form[data-ln-dirty]')].some(item => item !== form && !item.hidden);
  }
  function maySave(form) {
    return !saving && !waiting && !get('form[aria-busy=true]') &&
      (!otherEdits(form) || confirm('Une autre rubrique contient une saisie non enregistrée. Continuer et perdre cette saisie ?'));
  }
  async function request(url, options = {}) {
    const response = await fetch(url, {cache:'no-store',...options,headers:{Accept:'application/json',...options.headers}});
    const result = await response.json().catch(() => null);
    if (!response.ok || response.redirected || !result?.ok) {
      const fallback = response.status === 403 || response.redirected
        ? 'Votre session a expiré. Reconnectez-vous puis rouvrez cette fiche.'
        : response.status === 400 ? 'Vérifiez les champs ou rechargez la fiche si votre session a expiré.'
        : 'Enregistrement non confirmé. Vérifiez le suivi avant de réessayer.';
      throw Error(result?.issues?.map(item => item.message).join(' ') || result?.error || fallback);
    }
    return result;
  }
  const tripURL = root.dataset.tripUrl;
  const tripHeaders = {'X-CSRF-Token':root.dataset.tripCsrf};
  if (root.dataset.version) tripHeaders['X-London-Version'] = root.dataset.version;
  function updateTrip(url, data, method = 'PATCH') {
    return request(url, {method,headers:{...tripHeaders,'Content-Type':'application/json'},body:JSON.stringify(data)});
  }
  async function save(source, action, step, message) {
    const form = source.closest('form');
    if (!maySave(form)) return;
    const target = form?.querySelector('[data-mobility-message]') || feedback;
    target.hidden = true;
    saving = true;
    source.disabled = true;
    form?.setAttribute('aria-busy','true');
    try {
      const result = await action();
      reload(step, message || result.message);
    } catch (error) {
      notice(error.message, true, target);
      source.disabled = false;
      saving = false;
      form?.removeAttribute('aria-busy');
    }
  }
  root.querySelectorAll('[data-mobility-form]').forEach(form => {
    form.addEventListener('submit', event => {
      event.preventDefault();
      const source = event.submitter || form.querySelector('[type=submit]');
      if (source.dataset.confirm && !confirm(source.dataset.confirm)) return;
      const data = new FormData(form);
      if (source.name) data.set(source.name,source.value);
      save(source, () => request(form.getAttribute('action'),{method:'POST',body:data}), form.closest('dialog') ? 'convention' : selected);
    });
  });
  root.querySelectorAll('[data-ln-register]').forEach(button => button.addEventListener('click', () => {
    if (tripURL && !confirm('Réactiver cette inscription en conservant les documents et le suivi existants ?')) return;
    save(button, () => tripURL ? updateTrip(tripURL,{statut:'active'})
      : updateTrip(root.dataset.enrolUrl,{candidat_id:root.dataset.student},'POST'), selected, 'Inscription enregistrée. Aucune invitation envoyée.');
  }));
  root.querySelectorAll('[data-ln-field]').forEach(button => button.addEventListener('click', () => {
    const key = button.dataset.lnField;
    const value = key === 'convention' ? button.dataset.lnValue : Number(button.dataset.lnValue);
    if (value === 'Signée' && !confirm('Confirmez-vous avoir vérifié toutes les signatures sur la copie déposée ?')) return;
    save(button, () => updateTrip(tripURL,{[key]:value}), selected, 'Suivi mis à jour. Aucun document envoyé.');
  }));
  const travel = get('[data-ln-travel]');
  if (travel) {
    const inputs = [...travel.querySelectorAll('input[type=checkbox]')];
    const changes = () => Object.fromEntries(inputs.filter(field => field.checked !== field.defaultChecked).map(field => [field.name,Number(field.checked)]));
    travel.addEventListener('change', () => {
      const unchanged = !Object.keys(changes()).length;
      travel.querySelector('[type=submit]').disabled = unchanged;
      if (unchanged) delete travel.dataset.lnDirty;
    });
    travel.addEventListener('submit', event => {
      event.preventDefault();
      const fields = changes();
      if (Object.keys(fields).length) save(event.submitter, () => updateTrip(tripURL,fields),'sejour','Préparatifs enregistrés.');
    });
  }
  const passport = get('[data-ln-passport-dialog]');
  if (passport) {
    const form = get('[data-ln-passport-form]');
    const expiry = form.elements.passeport_expiration;
    const check = () => {
      get('[data-expiry-warning]').hidden = !expiry.value || expiry.value >= expiry.dataset.return;
      expiry.setCustomValidity(expiry.value && expiry.value <= form.elements.passeport_delivrance.value
        ? 'La date d’expiration doit être postérieure à la délivrance.' : '');
    };
    form.addEventListener('input',check);
    get('[data-ln-passport]').addEventListener('click', async event => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        const {passeport} = await request(tripURL + '/passeport');
        for (const field of form.querySelectorAll('input')) field.value = passeport[field.name] || '';
        check(); passport.showModal();
      } catch (e) { notice(e.message,true); }
      finally { button.disabled = false; }
    });
    passport.addEventListener('close', () => {
      form.reset(); delete form.dataset.lnDirty;
      form.querySelector('[data-mobility-message]').hidden = true;
    });
    form.addEventListener('submit', event => {
      event.preventDefault();
      const data = {...Object.fromEntries(new FormData(form)),passeport:1};
      save(event.submitter, () => updateTrip(tripURL + '/passeport', data),'sejour','Passeport enregistré.');
    });
  }
  get('[data-ln-upload]')?.addEventListener('submit', event => {
    event.preventDefault();
    const form = event.currentTarget;
    if ([...form.elements.documents.files].some(file => file.size > 15*1024*1024)) {
      notice('Chaque fichier doit faire au maximum 15 Mo.',true); return;
    }
    save(event.submitter, () => request(form.action, {method:'POST',headers:tripHeaders,body:new FormData(form)}),
      'documents','Justificatifs ajoutés au dossier.');
  });
  const dialog = get('#london-transmission');
  const review = get('[data-ln-confirm]');
  const form = get('[data-london-send]');
  const title = get('#london-dialog-title');
  const description = get('#london-dialog-description');
  const close = get('[data-london-dialog-close]');
  const note = get('.london-dialog-note');
  function progress(stage) {
    dialog.querySelectorAll('[data-stage]').forEach((li,index) => {
      li.classList.toggle('is-done',index < stage);
      li.classList.toggle('is-current',index === stage);
      li.querySelector('span').textContent = index < stage ? '✓' : '';
    });
  }
  function error(message) {
    waiting = false; dialog.classList.add('is-error');
    title.textContent = 'Transmission à vérifier'; description.textContent = message;
    close.textContent = 'Revenir au suivi'; note.textContent = 'Consultez le suivi avant de réessayer pour éviter un doublon.';
  }
  function show(state) {
    if (!state) return;
    if (state.error) return error(state.error);
    if (['ongoing','done','completed'].includes(state.status)) {
      waiting = false; progress(3); dialog.classList.add('is-success');
      title.textContent = state.status === 'completed' ? 'Convention signée' : 'Invitations envoyées';
      description.textContent = state.status === 'completed' ? 'Le PDF signé est archivé dans ce dossier.' : 'Chaque signataire a reçu une invitation à signer par e-mail.';
      close.textContent = 'Voir le suivi des signatures';
      note.textContent = 'Une notification apparaîtra dans « Voyage à Londres » lorsque toutes les signatures seront réunies.';
    } else if (!state.active || !['preparing','draft'].includes(state.status)) {
      error(state.label || 'Consultez le suivi de la demande.');
    } else {
      progress(1); description.textContent = 'La convention est prête. Yousign prépare les invitations.';
    }
  }
  async function poll() {
    if (polling || saving || document.hidden || !root.getClientRects().length ||
        (!waiting && Date.now() - lastChecked < 30000)) return;
    lastChecked = Date.now(); polling = true;
    try {
      const result = await request(statusURL);
      if (waiting) show(result.signature);
      else if (result.signature?.etag && result.signature.etag !== root.dataset.signatureEtag &&
               !get('dialog[open],details[open],form[aria-busy=true]') && !otherEdits() && !saving &&
               selected === 'convention') reload('convention');
    } catch (_) { /* Manual refresh stays available. A poll never authorizes a send. */ }
    finally { polling = false; }
  }
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => reload('convention'));
  form?.addEventListener('submit', event => event.preventDefault());
  get('[data-ln-review]')?.addEventListener('click', () => review?.showModal());
  get('[data-ln-send-now]')?.addEventListener('click', async event => {
    if (!review.open || !maySave(form)) return;
    event.currentTarget.disabled = true;
    review.close();
    waiting = true;
    get('[data-ln-review]').disabled = true;
    progress(0);
    description.textContent = 'Préparation de la convention et vérification des destinataires…';
    description.setAttribute('aria-live','polite'); dialog.showModal();
    saving = true;
    try {
      const result = await request(form.getAttribute('action'), {method:'POST',body:new FormData(form)});
      show(result.signature);
    } catch (e) {
      error(e.message);
    } finally { saving = false; }
  });
  setInterval(poll, 2500);
})();

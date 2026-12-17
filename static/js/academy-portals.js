(() => {
  'use strict';
  const one = (selector, root = document) => root.querySelector(selector);
  const all = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  // A direct link from a notification or an assignment opens just its subject.
  if (one('.sr-student')) {
    const revealMark = () => {
      if (!location.hash.startsWith('#note-')) return;
      let id;
      try { id = decodeURIComponent(location.hash.slice(1)); } catch { return; }
      const mark = document.getElementById(id);
      const subject = mark?.closest('.sr-student details.sr-subject');
      if (subject) {
        subject.open = true;
        requestAnimationFrame(() => mark.scrollIntoView({block:'center'}));
      }
    };
    revealMark();
    window.addEventListener('hashchange', revealMark);
  }
  const menus = all('[data-dropdown]');
  function closeMenus(event) {
    for (const menu of menus) {
      if (!menu.open) continue;
      if (event.key === 'Escape') {
        menu.open = false;
        one('summary', menu).focus();
      } else if (!menu.contains(event.target) || event.target.closest('a')) {
        menu.open = false;
      }
    }
  }
  document.addEventListener('click', closeMenus);
  document.addEventListener('focusin', e => {
    menus.forEach(menu => { if (!menu.contains(e.target)) menu.open = false; });
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeMenus(e); });

  const profile = one('details#profil');
  if (profile) {
    const openProfile = () => {
      if (location.hash === '#profil') {
        profile.open = true;
        profile.scrollIntoView({block:'center'});
      }
    };
    openProfile();
    window.addEventListener('hashchange', openProfile);
    all('a[href$="#profil"]').forEach(a => a.addEventListener('click', () => { profile.open = true; }));
    const contact = one('main > details.bts-contact');
    if (contact && one('.ia-adviser')) contact.open = false;
  }

  const expand = one('[data-company-expand]');
  if (expand) {
    expand.hidden = false;
    const setLarge = large => {
      document.body.classList.toggle('ia-week-expanded', large);
      expand.setAttribute('aria-pressed',String(large));
      expand.textContent = large ? 'Réduire' : 'Agrandir';
      if (large) window.scrollTo(0,0);
    };
    expand.addEventListener('click',()=>setLarge(!document.body.classList.contains('ia-week-expanded')));
    document.addEventListener('keydown',e=>{
      if (e.key==='Escape' && document.body.classList.contains('ia-week-expanded')) {
        setLarge(false); expand.focus();
      }
    });
  }
  const search = one('[data-company-search]');
  if (search) {
    const simplify = value => value.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().trim();
    const students = all('[data-company-row]').map(el => [el, simplify(el.dataset.companyRow)]);
    function filter() {
      const terms = simplify(search.value).split(/\s+/);
      let count = 0;
      for (const [el, name] of students) {
        el.hidden = !terms.every(term => name.includes(term));
        if (!el.hidden) count++;
      }
      one('[data-company-total]').textContent = count;
      one('[data-company-empty]').hidden = count !== 0;
    }
    search.addEventListener('input', filter);
    filter();
  }

  const panels = all('[data-panel]');
  const choices = all('[data-day]');
  function clock() {
    if (document.hidden) return;
    const now = Date.parse(document.body.dataset.testClock) || Date.now();
    const visible = panels.find(p => !p.hidden);
    if (visible) {
      const lessons = all('[data-lesson]',visible);
      const next = lessons.find(el => Date.parse(el.dataset.end) > now);
      for (const lesson of lessons) {
        const minutes = Math.ceil((Date.parse(lesson.dataset.start) - now)/60000);
        const ended = Date.parse(lesson.dataset.end) <= now;
        const today = one('[data-day][aria-current]')?.dataset.day === visible.dataset.panel;
        const label = ended ? 'Terminé' : minutes <= 0 ? 'En cours' :
          !today ? '' : minutes < 60 ? 'Dans ' + minutes + ' min' :
          'Dans ' + Math.floor(minutes/60) + ' h ' + String(minutes%60).padStart(2,'0');
        const status = one('[data-countdown]', lesson);
        if (status.textContent !== label) status.textContent = label;
        lesson.classList.toggle('ia-feature', next === lesson);
        const zoom = one('[data-zoom]',lesson);
        if (zoom) {
          zoom.hidden = ended;
          if (zoom.nextElementSibling?.matches('small')) zoom.nextElementSibling.hidden = ended;
        }
      }
    }
    for (const lesson of all('[data-teacher-lesson]')) {
      // Re-evaluate the boundary after closing the editor without losing the draft.
      if (one('.memo-editor[open]')) break;
      const phase = now < Date.parse(lesson.dataset.start) ? 'before' :
        now < Date.parse(lesson.dataset.end) ? 'during' : 'after';
      // Never discard work in the directory. Re-read the server's allowed actions at a boundary.
      if (lesson.dataset.localPhase && phase !== lesson.dataset.localPhase &&
          phase !== lesson.dataset.teacherLesson && !one('#trainer-student-search')?.value &&
          !one('#trainer-student-promotion')?.value) {
        location.reload();
        return;
      }
      lesson.dataset.localPhase = phase;
    }
  }
  choices.forEach(button => button.addEventListener('click', () => {
    choices.forEach(el => el.setAttribute('aria-pressed',String(button===el)));
    panels.forEach(el => {el.hidden = button.dataset.day !== el.dataset.panel;});
    clock();
  }));
  if (panels.length || one('[data-teacher-lesson]')) {
    clock();
    setInterval(clock,15000);
    document.addEventListener('visibilitychange',clock);
  }

  const hub = one('[data-hub]');
  if (!hub) return;
  const {prefix, csrf} = hub.dataset;
  const live = Boolean(csrf && !prefix);
  async function api(resource, data, keepalive=false) {
    const options = {credentials:'same-origin',cache:'no-store',redirect:'error',keepalive};
    if (live && data) {
      options.method = 'POST';
      options.headers = {'Content-Type':'application/json','X-CSRF-Token':csrf};
      options.body = JSON.stringify(data);
    }
    const response = await fetch(prefix + '/espace/tableau/' + resource,options);
    if (!response.ok) throw Error('Indisponible');
    return response.json();
  }

  const todo = one('[data-todo]');
  let taskSignature;
  function showTasks(tasks) {
    if (!todo || taskSignature === JSON.stringify(tasks)) return;
    const first = !taskSignature;
    taskSignature = JSON.stringify(tasks);
    if (first && !tasks.length && one('.ia-clear',todo)) return;
    one('[data-todo-count]').textContent = tasks.length;
    const extra = one('[data-extra-tasks]');
    extra.hidden = tasks.length <= 3;
    const more = one('div',extra);
    todo.replaceChildren();
    more.replaceChildren();
    if (!tasks.length) {
      const clear = document.createElement('p');
      clear.className = 'ia-clear';
      clear.textContent = 'Tout est à jour.';
      todo.append(clear);
    }
    tasks.forEach((task,index) => {
      const a = one('[data-task]').content.firstElementChild.cloneNode(true);
      a.href = prefix + task.href;
      all('.ia-tile',a)[task.icon==='clock'?0:1].remove();
      one('b',a).textContent = task.title;
      one('small',a).textContent = task.detail;
      (index<3 ? todo : more).append(a);
    });
  }
  const notices = one('[data-notices]');
  const counter = one('[data-count]');
  const read = one('[data-read]');
  const bell = one('.ia-bell');
  if (location.hash === '#notifications' && bell) bell.open = true;
  let busy = false, last = 0, unread = [];
  async function refresh(ids) {
    if (busy || (document.hidden && !ids)) return;
    busy = true;
    if (read) read.disabled = true;
    try {
      const data = await api('alertes', ids ? {read:ids} : {});
      last = Date.now();
      unread = data.alerts.filter(item => item.unread).map(item => item.id);
      if (read) read.hidden = !unread.length;
      counter.hidden = !unread.length;
      counter.textContent = unread.length;
      one('summary',bell).setAttribute('aria-label','Notifications · ' + unread.length + ' non lue(s)');
      const links = data.alerts.map(item => {
        const link = document.createElement('a');
        link.className = 'ia-item' + (item.unread?' unread':'');
        link.href = prefix + item.href;
        const line = document.createElement('span');
        const title = document.createElement('b');
        const detail = document.createElement('small');
        title.textContent = item.title;
        detail.textContent = item.when.split('-').reverse().join('/') + ' · ' + item.detail;
        line.append(title,detail);
        link.append(line);
        if (live && item.unread) link.addEventListener('click', () => {
          api('alertes',{read:[item.id]},true).then(() => refresh()).catch(() => {});
        });
        return link;
      });
      notices.replaceChildren(...links);
      if (!links.length) notices.textContent = 'Aucune notification pour le moment.';
      showTasks(data.tasks);
    } catch {
      notices.textContent = 'Notifications indisponibles. Ferme puis rouvre ce menu pour réessayer.';
    } finally {
      if (read) read.disabled = false;
      busy = false;
    }
  }
  read?.addEventListener('click',() => refresh(unread));
  bell.addEventListener('toggle',() => {if (bell.open && Date.now()-last>10000) refresh();});
  const updateIfNeeded = () => {if (!bell.open && Date.now()-last>90000) refresh();};
  document.addEventListener('visibilitychange',updateIfNeeded);
  window.addEventListener('pageshow',e => { if (e.persisted) refresh(); });
  setInterval(updateIfNeeded,120000);
  refresh();

  const rdv = one('[data-rdv]');
  async function appointment(attempt=0) {
    try {
      const data = await api('rendez-vous');
      if (data.state==='checking' && attempt<2) setTimeout(()=>appointment(attempt+1),5000);
      if (['upcoming','current'].includes(data.state) && data.date) {
        rdv.hidden = false;
        rdv.textContent = (data.state==='current'?'RDV en cours · ':'Ton prochain RDV · ')+data.date;
        one('[data-book]').hidden = true;
      }
    } catch { /* The booking link remains usable when the calendar is unavailable. */ }
  }
  if (rdv && !document.body.dataset.testRoot) appointment();

  if (!live) return;
  const install = one('[data-install]');
  const instructions = one('[data-install-help]');
  // The iOS app already has its own planning settings and cannot install a web app.
  if (navigator.userAgent.includes('IntegraleCampus/')) {
    if (install) install.hidden = true;
    return;
  }
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone;
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform==='MacIntel' && navigator.maxTouchPoints>1);
  let prompt;
  if (standalone) install.hidden = true;
  window.addEventListener('beforeinstallprompt',event => {event.preventDefault();prompt=event;});
  window.addEventListener('appinstalled',() => {install.hidden=true;instructions.hidden=true;});
  install.addEventListener('click', async () => {
    if (prompt) {
      await prompt.prompt();
      prompt=null;
    } else {
      instructions.hidden = false;
      instructions.textContent = ios ? 'Dans Safari, touche Partager puis « Sur l’écran d’accueil ».' :
        'Dans le menu de ton navigateur, choisis « Installer l’application » ou « Ajouter à l’écran d’accueil » si cette option est proposée.';
    }
  });

  const push = one('[data-push]');
  const hint = one('[data-push-state]');
  if (ios && !standalone) {
    hint.textContent = 'Pour les rappels sur iPhone, ajoute l’espace à l’écran d’accueil depuis le menu Partager de Safari, puis ouvre son icône.';
    return;
  }
  if (!('serviceWorker' in navigator) || !isSecureContext) return;
  async function setup() {
    await navigator.serviceWorker.register('/espace/campus-sw.js',{scope:'/espace/'});
    if (!('PushManager' in window) || !('Notification' in window)) return;
    const registration = await navigator.serviceWorker.ready;
    let subscription = await registration.pushManager.getSubscription();
    const config = await api('rappels',subscription ? {endpoint:subscription.endpoint,action:'status'} : undefined);
    let active = config.active;
    function label() {
      push.textContent = active?'Désactiver les rappels de cours':'Activer les rappels de cours';
      push.hidden = false;
      hint.textContent = active?'Rappels activés sur cet appareil.':'Un rappel sur cet appareil environ 10 min avant chaque cours.';
    }
    label();
    push.addEventListener('click',async () => {
      push.disabled = true;
      try {
        if (active) {
          await api('rappels',{action:'remove',endpoint:subscription.endpoint});
          active = false;
          await subscription.unsubscribe();
          subscription = null;
        } else {
          const permission = await Notification.requestPermission();
          if (permission !== 'granted') {
            hint.textContent = 'Autorise les notifications dans les réglages de ton navigateur pour recevoir les rappels.';
            return;
          }
          if (subscription && !config.active) {
            await subscription.unsubscribe();
            subscription = null;
          }
          subscription = await registration.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:config.publicKey});
          await api('rappels',{action:'subscribe',endpoint:subscription.endpoint});
          active = true;
        }
        label();
      } catch {
        hint.textContent='Impossible de modifier les rappels. Réessaie depuis ton espace.';
      } finally {push.disabled = false;}
    });
  }
  setup().catch(()=>{hint.textContent='Les rappels sont indisponibles sur cet appareil pour le moment.';});
})();

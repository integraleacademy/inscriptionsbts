(() => {
  'use strict';
  const $ = id => document.getElementById(id), table = $('rooms-calendar');
  if (!table) return;
  const form = $('rooms-session-form'), csrf = document.querySelector('.catalog-app').dataset.csrf;
  const node = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (cls) n.className = cls; return n; };
  const date = d => new Date(d + 'T12:00:00');
  const iso = d => [d.getFullYear(), String(d.getMonth() + 1).padStart(2, '0'), String(d.getDate()).padStart(2, '0')].join('-');
  const add = (d, n) => { const x = date(d); x.setDate(x.getDate() + n); return iso(x); };
  const monday = d => add(d, -((date(d).getDay() + 6) % 7));
  const today = () => new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Paris'}).format(new Date());
  const frenchDate = d => /^\d{4}-\d{2}-\d{2}$/.test(d || '') ? d.split('-').reverse().join('/') : 'Présentiel à préciser';
  const label = d => date(d).toLocaleDateString('fr-FR', {weekday: 'short'}) + ' ' + frenchDate(d);
  const error = (id, msg) => { $(id).textContent = msg || ''; $(id).hidden = !msg; };
  const changed = () => window.dispatchEvent(new CustomEvent('academy:rooms-changed', {detail: {origin: 'calendar'}}));
  let rooms = [], roomPeriods = [], sessions = [], sequence = 0, fingerprint = '', lastSync = 0, sessionsPromise = null;
  let pendingFingerprint = '';
  let multiple = false, moving = [], editingBlock = null;
  let dragging = null, dragBusy = false, pointerHeld = false, refreshAfterDrag = false, syncAfterDrag = false, suppressClickUntil = 0;
  let reservations = [];
  const selection = new Map();
  const moveDialog = $('rooms-course-dialog'), moveForm = $('rooms-course-form');
  const slotConfirm = $('rooms-slot-confirm'); let removingSlot = null;
  const blockDialog = $('rooms-unavailable-dialog'), blockForm = $('rooms-unavailable-form');
  const exportDialog = $('rooms-export-dialog'), exportForm = $('rooms-export-form');
  const reservationDialog = $('rooms-reservation-dialog'), reservationForm = $('rooms-reservation-form');
  const reservationConfirm = $('rooms-reservation-confirm');
  const sessionsDialog = $('rooms-sessions-dialog'), sessionEditor = $('rooms-session-editor'), sessionPanel = $('rooms-session-panel');
  const sessionsOnlyUnassigned = $('rooms-sessions-only-unassigned');
  let sessionPlaceholder = null, sessionPanelWasOpen = false;
  const fullDialog = $('rooms-fullscreen-dialog'), plannerView = $('rooms-planner-view'), fullButton = $('rooms-fullscreen');
  const scrollArea = table.closest('.room-calendar-scroll');
  let editingReservation = null, examTouched = false, plannerPlaceholder = null, pagePosition = null;

  fullButton.addEventListener('click', () => {
    if (fullDialog.open) { fullDialog.close(); return; }
    if (dragging || dragBusy) return;
    pagePosition = {x: window.scrollX, y: window.scrollY};
    const top = scrollArea.scrollTop, left = scrollArea.scrollLeft;
    plannerPlaceholder = document.createComment('room-planner-position'); plannerView.before(plannerPlaceholder);
    fullDialog.append(plannerView); document.body.classList.add('room-fullscreen-open');
    fullButton.textContent = '✕ Quitter le plein écran'; fullButton.setAttribute('aria-pressed', 'true');
    fullDialog.showModal(); fullButton.focus(); scrollArea.scrollTop = top; scrollArea.scrollLeft = left;
  });
  fullDialog.addEventListener('close', () => {
    if (!plannerPlaceholder) return;
    const top = scrollArea.scrollTop, left = scrollArea.scrollLeft;
    plannerPlaceholder.replaceWith(plannerView); plannerPlaceholder = null;
    document.body.classList.remove('room-fullscreen-open');
    fullButton.textContent = '⛶ Plein écran'; fullButton.setAttribute('aria-pressed', 'false');
    fullButton.focus({preventScroll: true}); scrollArea.scrollTop = top; scrollArea.scrollLeft = left;
    if (pagePosition) window.scrollTo(pagePosition.x, pagePosition.y);
  });
  fullDialog.addEventListener('cancel', event => { if (dragging || dragBusy) event.preventDefault(); });

  // Keep ISO values for the API and the native picker, with an explicit French
  // editing surface: browser/OS locale must not turn dates into MM/DD/YYYY.
  const valueProperty = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
  const disabledProperty = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'disabled');
  for (const input of document.querySelectorAll('.room-planner input[type=date], #rooms-unavailable-dialog input[type=date], #rooms-export-dialog input[type=date], #rooms-reservation-dialog input[type=date]')) {
    const wrapper = node('span', undefined, 'room-date-field'), display = node('input'), picker = node('button', '▦', 'room-date-picker');
    const labelText = input.closest('label')?.textContent.trim() || 'Date';
    display.type = 'text'; display.inputMode = 'numeric'; display.placeholder = 'JJ/MM/AAAA'; display.maxLength = 10;
    display.pattern = '[0-9]{2}/[0-9]{2}/[0-9]{4}'; display.required = input.required;
    display.setAttribute('aria-label', labelText + ' (JJ/MM/AAAA)');
    if (input.id) display.id = input.id + '-display';
    picker.type = 'button'; picker.setAttribute('aria-label', 'Calendrier : ' + labelText);
    input.before(wrapper); wrapper.append(display, picker, input); input.classList.add('room-native-date');
    input.tabIndex = -1; input.required = false; input.setAttribute('aria-hidden', 'true');
    const sync = () => { display.value = input.value ? frenchDate(input.value) : ''; display.setCustomValidity(''); display.disabled = picker.disabled = input.disabled; };
    Object.defineProperty(input, 'value', {configurable: true, get() { return valueProperty.get.call(this); }, set(value) { valueProperty.set.call(this, value); sync(); }});
    Object.defineProperty(input, 'disabled', {configurable: true, get() { return disabledProperty.get.call(this); }, set(value) { disabledProperty.set.call(this, value); display.disabled = picker.disabled = Boolean(value); }});
    function readDate() {
      display.setCustomValidity('');
      const match = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(display.value.trim());
      const candidate = match ? match[3] + '-' + match[2] + '-' + match[1] : '';
      valueProperty.set.call(input, candidate);
      if (display.value && (!candidate || input.value !== candidate || !input.validity.valid)) {
        display.setCustomValidity('Indiquez une date valide au format JJ/MM/AAAA.'); return false;
      }
      return true;
    }
    display.addEventListener('input', () => { if (readDate()) input.dispatchEvent(new Event('input', {bubbles: true})); });
    display.addEventListener('change', () => {
      if (!readDate()) { display.reportValidity(); return; }
      input.dispatchEvent(new Event('change', {bubbles: true}));
    });
    input.addEventListener('change', sync);
    picker.addEventListener('click', () => { if (input.showPicker) input.showPicker(); else display.focus(); });
    sync();
  }

  async function request(path, data, method, base = '/admin/planning/api/rooms') {
    const response = await fetch(base + path, {
      method: method || (data ? 'POST' : 'GET'), credentials: 'same-origin',
      headers: {Accept: 'application/json', ...(data ? {'Content-Type': 'application/json', 'X-CSRF-Token': csrf} : {})},
      ...(data ? {body: JSON.stringify(data)} : {})
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || result.ok === false) throw new Error([result.message || 'Chargement impossible.',
      ...(result.conflicts || []).filter(c => c.message).map(c => (c.date ? frenchDate(c.date) + ' · ' : '') + c.message)].join('\n'));
    return result;
  }
  const validOn = (r, day) => (!r.valid_from || day >= r.valid_from) && (!r.valid_before || day < r.valid_before);
  function roomOptions(select, value = select.value, day = $('rooms-date').value, first = day) {
    select.replaceChildren(new Option('Choisir une salle', ''));
    for (const r of roomPeriods.filter(r => r.id && r.active && validOn(r, day) && (!r.opens_on || first >= r.opens_on))) {
      select.add(new Option(r.name, r.id));
    }
    select.value = value;
  }
  function sessionRoomOptions(value = form.elements.room_id.value, arrival = form.elements.arrival_room_id.value) {
    const first = form.elements.presence_start.value;
    const last = form.elements.presence_end.value || first || $('rooms-date').value;
    roomOptions(form.elements.room_id, value, last, first || last);
    const alt = form.elements.arrival_room_id;
    const active = Boolean(first) && !selectedSession()?.exam_dates?.includes(first);
    $('rooms-arrival-field').hidden = !active;
    $('rooms-arrival-label').textContent = 'Salle du premier jour' + (active ? ' · ' + frenchDate(first) : '');
    roomOptions(alt, active ? arrival : '', first);
    alt.options[0].text = 'Même salle que le reste de la session';
    if (alt.selectedIndex < 0) alt.value = '';
  }
  function updateSelection() {
    for (const id of ['rooms-multiple', 'rooms-move-selected', 'rooms-clear-selected']) $(id).disabled = dragBusy;
    $('rooms-multiple').setAttribute('aria-pressed', String(multiple));
    $('rooms-multiple').textContent = multiple ? 'Terminer la sélection' : 'Sélectionner plusieurs créneaux';
    $('rooms-move-selected').hidden = $('rooms-clear-selected').hidden = !selection.size;
    $('rooms-selected-count').textContent = selection.size ? selection.size + ' créneau(x) sélectionné(s). Glissez un créneau sélectionné pour déplacer tout le groupe.' : multiple ? 'Cliquez sur les créneaux à déplacer, puis glissez la sélection vers une salle.' : '';
    for (const card of table.querySelectorAll('[data-key]')) {
      const selected = selection.has(card.dataset.key);
      card.classList.toggle('selected', selected);
      if (multiple) card.setAttribute('aria-pressed', String(selected)); else card.removeAttribute('aria-pressed');
    }
  }
  function pendingRow(key, title, description, openEditor) {
    const item = node('li'), button = node('button', undefined, 'room-pending-row');
    button.type = 'button'; button.dataset.pendingKey = key;
    const text = node('span');
    text.append(node('strong', title), node('small', description));
    button.append(text, node('span', 'Affecter', 'room-pending-action'));
    button.addEventListener('click', openEditor);
    item.append(button);
    return item;
  }
  function slotRow(booking) {
    const description = [frenchDate(booking.date), booking.start + '–' + booking.end, booking.promotion_name].filter(Boolean).join(' · ');
    return pendingRow(booking.key, booking.title, description, () => openMove([booking]));
  }
  function renderPending(result) {
    const sessions = result.unassigned_sessions || [], local = result.unassigned_local || [], linked = result.unassigned_session_slots || [];
    const next = JSON.stringify([sessions, local, linked]);
    if (next === pendingFingerprint) return;
    pendingFingerprint = next;
    const sessionLabel = sessions.length + (sessions.length > 1 ? ' sessions' : ' session');
    const btsOnly = local.length && local.every(slot => slot.source === 'bts');
    const slotLabel = local.length + (local.length > 1 ? ' créneaux' : ' créneau') + (btsOnly ? ' BTS' : '');
    const badge = $('rooms-session-count'), slotsBadge = $('rooms-released-count');
    badge.textContent = sessionLabel; badge.hidden = !sessions.length;
    slotsBadge.textContent = slotLabel; slotsBadge.hidden = !local.length;
    $('rooms-pending-sessions-heading').textContent = sessionLabel + ' de formation';
    $('rooms-released-heading').textContent = slotLabel;
    $('rooms-pending-sessions-panel').hidden = !sessions.length;
    $('rooms-released-panel').hidden = !local.length;
    $('rooms-pending-status').textContent = 'Aucune affectation en attente.';
    $('rooms-pending-status').hidden = Boolean(sessions.length || local.length);

    const sessionList = $('rooms-pending-sessions-list'), slotList = $('rooms-released-list');
    const focused = document.activeElement?.dataset.pendingKey;
    const byDate = (a, b) => a.date.localeCompare(b.date) || a.start.localeCompare(b.start) || a.title.localeCompare(b.title);
    const sessionRows = [...sessions].sort((a, b) => (a.start || '9999').localeCompare(b.start || '9999') || a.name.localeCompare(b.name)).map(session => {
      const description = session.start ? 'Présentiel à partir du ' + frenchDate(session.start) : 'Présentiel à préciser';
      const row = pendingRow(session.owner, session.name, description, () => editPendingSession(session.owner));
      const slots = linked.filter(slot => slot.owner === session.owner);
      if (slots.length) {
        const children = node('ul', undefined, 'room-pending-children');
        children.setAttribute('aria-label', 'Créneaux de cette session à réaffecter');
        children.append(...slots.sort(byDate).map(slotRow));
        row.append(children);
      }
      return row;
    });
    sessionList.replaceChildren(...sessionRows);
    slotList.replaceChildren(...[...local].sort(byDate).map(slotRow));
    if (focused && sessionsDialog.open) {
      const buttons = [...sessionsDialog.querySelectorAll('[data-pending-key]')];
      (buttons.find(button => button.dataset.pendingKey === focused) || buttons[0] || $('rooms-browse-sessions')).focus({preventScroll: true});
    }
  }
  // The date picker controls both the point-in-time view and its ISO week.
  const dayField = $('rooms-date'), timeField = $('rooms-time'), glance = $('rooms-glance');
  const parisTime = () => new Intl.DateTimeFormat('fr-FR', {
    hour:'2-digit', minute:'2-digit', hourCycle:'h23', timeZone:'Europe/Paris'
  }).format(new Date());
  const clockValue = minutes => String(Math.floor(minutes/60)).padStart(2,'0') + ':' + String(minutes%60).padStart(2,'0');
  let liveTime = true, loadedWeek = '', loadedDay = '', uncertain = false;
  function showOccupancy() {
    const day = dayField.value;
    if (!day || !timeField.value || monday(day) !== loadedWeek) {
      glance.replaceChildren();
      $('rooms-tally').textContent = 'Choisissez une date et une heure.';
      return;
    }
    const [hour, mins] = timeField.value.split(':').map(Number), minute = 60*hour + mins;
    const items = rooms.filter(r => !r.placeholder && validOn(r,day));
    const list = document.createDocumentFragment();
    let free = 0, occupied = 0;
    for (const room of items) {
      const bookings = reservations.filter(b => b.room_id === room.id && b.date === day)
        .sort((a,b) => a.start_min-b.start_min);
      const active = bookings.filter(b => b.start_min <= minute && minute < b.end_min);
      const current = active.find(b => b.source === 'unavailable') || active[0];
      const next = bookings.find(b => b.start_min > minute);
      let label, state, detail;
      if (!room.active) {
        label = 'Inactive'; state = 'closed'; detail = 'Hors planning';
      } else if (current) {
        const blocked = current.source === 'unavailable';
        const conflict = active.some(b => b.conflict);
        if (!blocked) occupied++;
        label = conflict ? 'Conflit' : blocked ? 'Indisponible' : current.pending ? 'En attente' : 'Occupée';
        state = conflict ? 'conflict' : blocked ? 'closed' : 'busy';
        detail = current.title + ' · ' + current.start + '–' + current.end;
      } else if (uncertain) {
        label = 'À vérifier'; state = 'closed'; detail = 'Données incomplètes';
      } else {
        free++;
        label = 'Libre'; state = 'free'; detail = next ? 'Jusqu’à ' + next.start : 'Jusqu’à minuit';
      }
      const tile = node('button',undefined,'room-instant is-'+state);
      tile.type = 'button'; tile.dataset.room = room.id;
      tile.append(node('b',room.name),node('span',label),node('small',detail));
      tile.disabled = !room.active || (!current && uncertain);
      tile.title = room.name + ' · ' + label + ' · ' + detail;
      tile.addEventListener('click', () => {
        if (current) {
          const card = Array.from(table.querySelectorAll('button[data-key]')).find(el => el.dataset.key === current.key);
          card?.scrollIntoView({block:'center',inline:'nearest'}); card?.focus();
          return;
        }
        openReservation(room.id,day);
        const f = reservationForm.elements, end = Math.min(minute+60, next?.start_min ?? 1440);
        f.start.value = clockValue(minute);
        f.end_at_midnight.checked = end === 1440;
        f.end.value = end === 1440 ? '23:59' : clockValue(end);
        reservationTimes();
      });
      list.append(tile);
    }
    const focused = glance.contains(document.activeElement) && document.activeElement.dataset.room;
    glance.replaceChildren(list);
    if (focused) Array.from(glance.children).find(el=>el.dataset.room===focused)?.focus({preventScroll:true});
    const count = (n,word) => n + ' ' + word + (n===1?'':'s');
    $('rooms-tally').textContent = !items.length ? 'Aucune salle à cette date' :
      (uncertain ? 'Données incomplètes' : count(free,'libre')) + ' · ' + count(occupied,'occupée') +
      (!uncertain && items.length>free+occupied ? ' · ' + count(items.length-free-occupied,'indisponible') : '');
    for (const cell of table.querySelectorAll('[data-date]')) cell.classList.toggle('is-chosen-day',cell.dataset.date===day);
  }
  function resetTime() {
    liveTime = true; dayField.value = today(); timeField.value = parisTime(); load();
  }
  $('rooms-now').addEventListener('click', resetTime);
  timeField.addEventListener('input', () => { liveTime = false; showOccupancy(); });
  $('rooms-density').addEventListener('click', e => {
    const compact = plannerView.classList.toggle('rooms-compact');
    e.currentTarget.textContent = compact ? 'Afficher les détails' : 'Vue compacte';
    e.currentTarget.setAttribute('aria-pressed',String(!compact));
  });
  function render(result, start) {
    $('rooms-week').textContent = frenchDate(start).slice(0,5) + ' – ' + frenchDate(add(start,6)).slice(0,5);
    rooms = result.rooms.filter(r => r.id);
    roomPeriods = result.room_periods || rooms;
    reservations = result.reservations.filter(b => b.room_id);
    renderPending(result);
    table.replaceChildren();
    const head = node('thead'), header = node('tr'); header.append(node('th', 'Salle'));
    for (let i = 0; i < 7; i++) {
      const day = add(start,i), th = node('th', label(day).slice(0,-5));
      th.dataset.date = day; th.scope = 'col'; header.append(th);
    }
    head.append(header); table.append(head); const body = node('tbody');
    for (const room of rooms) {
      const row = node('tr'), heading = node('th', room.name + (room.active ? '' : ' · inactive')); heading.scope = 'row'; row.append(heading);
      for (let i = 0; i < 7; i++) {
        const cell = node('td'), day = add(start, i);
        if (!validOn(room, day)) {
          cell.append(node('span', '—', 'room-free')); row.append(cell); continue;
        }
        cell.dataset.roomId = room.id || ''; cell.dataset.date = day;
        const bookings = reservations.filter(b => b.room_id === room.id && b.date === day).sort((a, b) => a.start_min - b.start_min);
        for (const b of bookings) {
          const formation = ['A3P', 'APS', 'DESP', 'SSIAP', 'BTS', 'UNAVAILABLE'].includes(b.formation) ? b.formation.toLowerCase() : 'other';
          const card = node('button', undefined, 'room-booking ' + b.source + ' formation-' + formation + (b.conflict ? ' conflict' : '') + (b.exam ? ' room-exam' : ''));
          card.type = 'button'; card.dataset.key = b.key;
          card.draggable = b.source !== 'unavailable' && !b.pending;
          if (card.draggable) {
            card.setAttribute('aria-describedby', 'rooms-drag-help');
            card.addEventListener('dragstart', event => startDrag(event, b, card));
            card.addEventListener('dragend', endDrag);
          }
          const action = b.source === 'unavailable' ? 'Modifier l’indisponibilité' : b.source === 'reservation' ? 'Modifier ou supprimer' : b.source === 'session' ? 'Changer ou libérer la salle' : 'Modifier ou supprimer';
          card.setAttribute('aria-label', (b.exam ? 'EXAMEN · ' : '') + action + ' · ' + b.title + ' · ' + label(b.date) + ' · ' + b.start + '–' + b.end);
          card.title = card.getAttribute('aria-label') + (b.promotion_name ? ' · ' + b.promotion_name : '');
          if (b.exam) card.append(node('span', 'EXAMEN', 'room-exam-badge'));
          card.append(node('strong', b.start === '00:00' && b.end === '24:00' ? 'Journée entière' : b.start + '–' + b.end), node('span', b.title));
          if (b.source === 'session') card.append(node('small', 'Présentiel : ' + frenchDate(b.presence_start)));
          else if (b.promotion_name) card.append(node('small', b.promotion_name));
          if (b.exam_full_day) card.append(node('b', b.room_id ? 'Journée réservée pour l’examen' : 'Journée d’examen à affecter'));
          if (b.conflict) card.append(node('b', '⚠ Chevauchement à corriger'));
          if (b.pending) card.append(node('small', 'Réservation en cours de confirmation'));
          card.append(node('small', action));
          card.addEventListener('click', () => {
            if (dragging || dragBusy || Date.now() < suppressClickUntil) return;
            if (b.source === 'unavailable') return openBlock(b);
            if (b.pending) return error('rooms-error', 'Ce créneau attend une confirmation de la session. Réessayez après l’actualisation.');
            if (multiple) { selection.has(b.key) ? selection.delete(b.key) : selection.set(b.key, b); updateSelection(); }
            else if (b.source === 'reservation') openReservation(b.room_id, b.date, b);
            else openMove([b]);
          });
          cell.append(card);
        }
        if (room.id && room.active && !room.placeholder) {
          const create = node('button', bookings.length ? '+ Ajouter un créneau' : 'Libre · + Réserver', 'room-create' + (bookings.length ? '' : ' room-free'));
          create.type = 'button'; create.setAttribute('aria-label', 'Créer un créneau · ' + room.name + ' · ' + label(day));
          cell.classList.add('room-can-create'); cell.append(create);
        } else if (!bookings.length) cell.append(node('span', room.active ? '—' : 'Inactive', 'room-free'));
        row.append(cell);
      }
      body.append(row);
    }
    table.append(body); updateSelection();
    const conflicts = reservations.filter(b => b.conflict).length;
    let status = new Set(rooms.filter(r=>!r.placeholder).map(r => r.id)).size + ' salle(s) · ' + reservations.length + ' réservation(s) · du ' + frenchDate(start) + ' au ' + frenchDate(add(start, 6)) + '.';
    if (conflicts) status += ' ⚠ ' + conflicts + ' réservation(s) en chevauchement à corriger.';
    if (!result.connected) status += ' Liaison avec les sessions non configurée.';
    else if (!result.ready) status += ' Première synchronisation des sessions nécessaire.';
    else status += ' Actualisation automatique active.';
    $('rooms-status').textContent = status;
    $('rooms-status').classList.toggle('rooms-error', Boolean(conflicts || (result.connected && !result.ready)));
  }
  async function load(forceSync = false) {
    if ($('room-tv-dialog')?.open) return;
    if (pointerHeld || dragging || dragBusy) { refreshAfterDrag = true; syncAfterDrag ||= forceSync; return; }
    const dateDisplay = $('rooms-date-display');
    if (!dateDisplay.validity.valid || (document.activeElement === dateDisplay && !dateDisplay.value)) return;
    if (liveTime) {
      dayField.value = today(); timeField.value = parisTime();
    }
    if (!dayField.value) return;
    $('rooms-year').href = '/admin/salles/annee?annee=' + dayField.value.slice(0,4);
    const seq = ++sequence, start = monday(dayField.value);
    if (start !== loadedWeek) {
      glance.replaceChildren();
      $('rooms-tally').textContent = 'Chargement…';
      table.hidden = true;
    }
    const sync = forceSync || Date.now() - lastSync > 60000;
    if (sync) lastSync = Date.now();
    table.setAttribute('aria-busy', 'true');
    try {
      const result = await request('/schedule?' + new URLSearchParams({start, end: add(start, 6), sync: sync ? '1' : '0'}));
      if (seq !== sequence || pointerHeld || dragging || dragBusy) return;
      error('rooms-error', result.sync_warning);
      error('rooms-pending-error', result.sync_warning);
      const next = start + JSON.stringify(result);
      loadedWeek = start;
      table.hidden = false;
      uncertain = Boolean(result.sync_warning || (result.connected && !result.ready));
      if (next !== fingerprint || loadedDay !== dayField.value) {
        if (next !== fingerprint) render(result, start);
        fingerprint = next;
        loadedDay = dayField.value;
        window.dispatchEvent(new CustomEvent('academy:room-week', {detail: {day: loadedDay}}));
        sessionRoomOptions();
      }
      showOccupancy();
    } catch (e) {
      if (seq === sequence) {
        loadedWeek = ''; uncertain = true; table.hidden = true;
        glance.replaceChildren(); $('rooms-tally').textContent = 'Disponibilités à vérifier';
        error('rooms-error', e.message); error('rooms-pending-error', e.message);
        if (!pendingFingerprint) $('rooms-pending-status').hidden = true;
      }
    }
    finally { if (seq === sequence) table.removeAttribute('aria-busy'); }
  }

  function dragMessage(message, tone = '') {
    const feedback = $('rooms-drag-status');
    feedback.textContent = message; feedback.hidden = !message;
    feedback.classList.toggle('is-error', tone === 'error');
    feedback.classList.toggle('is-success', tone === 'success');
  }
  function dropTarget(cell) {
    const booking = dragging?.booking, bookings = dragging?.bookings;
    const room = rooms.find(r => r.id && r.id === cell?.dataset.roomId && validOn(r, cell.dataset.date));
    if (!booking || !room?.active || room.placeholder) return {message: 'Choisissez une salle active.'};
    if (cell.dataset.date !== booking.date) return {message: 'Restez dans la colonne du ' + frenchDate(booking.date) + ' pour changer uniquement la salle.'};
    if (bookings.every(b => b.room_id === room.id)) return {message: (bookings.length > 1 ? 'Tous ces créneaux sont déjà affectés à ' : 'Ce créneau est déjà affecté à ') + room.name + '.'};
    if (bookings.some(b => !roomPeriods.some(r => r.id === room.id && validOn(r, b.date)))) return {message: 'Cette salle est fermée pour une partie de la sélection.'};
    const others = reservations.filter(r => r.room_id === room.id && !dragging.keys.has(r.key));
    for (let i = 0; i < bookings.length; i++) {
      const b = bookings[i];
      const occupied = [...others, ...bookings.slice(0, i)].find(r => r.date === b.date && r.start_min < b.end_min && r.end_min > b.start_min);
      if (occupied) return {message: room.name + ' indisponible le ' + frenchDate(b.date) + ' · ' + b.start + '–' + b.end + ' : ' + occupied.title + '. Aucun créneau ne sera déplacé.'};
    }
    if (bookings.length > 1) return {room, message: 'Relâchez pour affecter les ' + bookings.length + ' créneaux sélectionnés à ' + room.name + '. Chaque créneau conserve sa date et ses horaires.'};
    return {room, message: 'Relâchez pour affecter « ' + booking.title + ' » à ' + room.name + ' · ' + frenchDate(booking.date) + ' · ' + booking.start + '–' + booking.end + '.'};
  }
  function clearDrag() {
    dragging = null; pointerHeld = false; suppressClickUntil = Date.now() + 350;
    table.classList.remove('is-dragging');
    for (const element of table.querySelectorAll('.room-dragging, .room-drop-allowed, .room-drop-blocked, .room-drop-active')) {
      element.classList.remove('room-dragging', 'room-drop-allowed', 'room-drop-blocked', 'room-drop-active');
      element.removeAttribute('data-drag-count');
    }
  }
  function resumeRefresh() {
    if (refreshAfterDrag && !pointerHeld && !dragging && !dragBusy) {
      const sync = syncAfterDrag; refreshAfterDrag = syncAfterDrag = false; load(sync);
    }
  }
  // A refresh must also wait between pressing the mouse and dragstart.
  table.addEventListener('pointerdown', event => {
    if (event.button !== 0 || event.pointerType === 'touch' || !event.target.closest?.('button[draggable=true]')) return;
    pointerHeld = true; refreshAfterDrag = true; sequence++; table.removeAttribute('aria-busy');
  });
  for (const name of ['pointerup', 'pointercancel']) document.addEventListener(name, () => {
    if (!pointerHeld) return;
    pointerHeld = false; setTimeout(resumeRefresh, 0);
  });
  function startDrag(event, booking, card) {
    if (dragBusy || !event.dataTransfer) { event.preventDefault(); return; }
    if (multiple && !selection.has(booking.key)) {
      event.preventDefault(); pointerHeld = false;
      dragMessage('Cliquez sur ce créneau pour le sélectionner avant de glisser la sélection.', 'error');
      resumeRefresh(); return;
    }
    // A selected card carries the whole selection, including other dates/weeks.
    // Keep the selected versions: the server rejects the entire batch if stale.
    const bookings = selection.has(booking.key) ? [...selection.values()] : [booking];
    dragging = {booking, bookings, keys: new Set(bookings.map(b => b.key))}; refreshAfterDrag = true;
    // Invalidate an older fetch so polling cannot remove the card mid-drag.
    sequence++; table.removeAttribute('aria-busy');
    event.dataTransfer.effectAllowed = 'move'; event.dataTransfer.setData('text/plain', bookings.length > 1 ? bookings.length + ' créneaux sélectionnés' : booking.title);
    table.classList.add('is-dragging');
    for (const selected of table.querySelectorAll('[data-key]')) if (dragging.keys.has(selected.dataset.key)) selected.classList.add('room-dragging');
    if (bookings.length > 1) card.dataset.dragCount = bookings.length;
    for (const cell of table.querySelectorAll('td[data-room-id]')) {
      if (cell.dataset.date === booking.date) {
        cell.classList.add(dropTarget(cell).room ? 'room-drop-allowed' : 'room-drop-blocked');
      }
    }
    dragMessage((bookings.length > 1 ? 'Déplacez les ' + bookings.length + ' créneaux sélectionnés' : 'Déplacez « ' + booking.title + ' »') + ' vers une autre salle, dans la colonne du ' + frenchDate(booking.date) + '. Chaque créneau conserve sa date et ses horaires.');
  }
  function endDrag() {
    if (!dragging) return;
    const reason = dragging.rejection, count = dragging.bookings.length;
    clearDrag(); dragMessage(reason || 'Déplacement annulé. ' + (count > 1 ? 'Les créneaux conservent leurs salles.' : 'Le créneau conserve sa salle.'), reason ? 'error' : ''); resumeRefresh();
  }
  table.addEventListener('dragover', event => {
    if (!dragging || dragBusy) return;
    const cell = event.target.closest?.('td[data-room-id]');
    if (!cell || !table.contains(cell)) return;
    event.preventDefault();
    for (const previous of table.querySelectorAll('.room-drop-active')) previous.classList.remove('room-drop-active');
    const target = dropTarget(cell); event.dataTransfer.dropEffect = target.room ? 'move' : 'none';
    dragging.rejection = target.room ? '' : target.message;
    if (!target.room) cell.classList.add('room-drop-blocked');
    cell.classList.add('room-drop-active'); dragMessage(target.message, target.room ? '' : 'error');
  });
  table.addEventListener('dragleave', event => {
    const cell = event.target.closest?.('td[data-room-id]');
    if (cell && !cell.contains(event.relatedTarget)) cell.classList.remove('room-drop-active');
  });
  table.addEventListener('drop', async event => {
    if (!dragging || dragBusy) return;
    const cell = event.target.closest?.('td[data-room-id]');
    if (!cell || !table.contains(cell)) return;
    event.preventDefault();
    const {booking, bookings, keys} = dragging, target = dropTarget(cell); clearDrag();
    if (!target.room) { dragMessage(target.message, 'error'); resumeRefresh(); return; }
    dragBusy = true; updateSelection(); table.setAttribute('aria-busy', 'true');
    dragMessage('Vérification de la disponibilité de ' + target.room.name + (bookings.length > 1 ? ' pour les ' + bookings.length + ' créneaux…' : '…'));
    try {
      await request('/calendar-move', {room_id: target.room.id, slots: bookings.map(b => ({key: b.key, date: b.date,
        version: b.version, revision: b.revision, room_version: b.room_version}))});
      const owners = new Set(bookings.map(b => b.owner).filter(Boolean));
      for (const [key, item] of selection) if (keys.has(key) || owners.has(item.owner)) selection.delete(key);
      updateSelection();
      dragMessage(bookings.length > 1 ? 'Les ' + bookings.length + ' créneaux ont été affectés à ' + target.room.name + '. Leurs dates et horaires sont conservés.' : '« ' + booking.title + ' » affecté à ' + target.room.name + ' · ' + frenchDate(booking.date) + ' · ' + booking.start + '–' + booking.end + '.', 'success');
      changed();
    } catch (error) { dragMessage(error.message + '\nVérifiez le planning actualisé avant de réessayer.', 'error'); }
    finally { dragBusy = false; updateSelection(); table.removeAttribute('aria-busy'); resumeRefresh(); }
  });
  function show(dialog) { dialog._opener = document.activeElement; dialog.showModal(); }
  async function dialogWork(dialog, errorId, operation) {
    if (dialog.dataset.busy) return;
    dialog.dataset.busy = '1'; error(errorId, '');
    const controls = [...dialog.querySelectorAll('button,select,input')].map(n => [n, n.disabled]); controls.forEach(([n]) => n.disabled = true);
    try { await operation(); }
    catch (e) { error(errorId, e.message); }
    finally { delete dialog.dataset.busy; controls.forEach(([n, disabled]) => n.disabled = disabled); }
  }
  for (const dialog of [moveDialog, slotConfirm, blockDialog, exportDialog, reservationDialog, reservationConfirm, sessionsDialog, sessionEditor]) {
    for (const button of dialog.querySelectorAll('[data-room-close]')) button.addEventListener('click', () => { if (!dialog.dataset.busy) dialog.close(); });
    dialog.addEventListener('cancel', e => { if (dialog.dataset.busy) e.preventDefault(); });
    dialog.addEventListener('close', () => {
      const fallback = sessionsDialog.open ? $('rooms-browse-sessions') : $('rooms-refresh');
      (dialog._opener?.isConnected ? dialog._opener : fallback).focus();
    });
  }
  function openMove(bookings) {
    moving = bookings; error('rooms-course-error', '');
    $('rooms-course-heading').textContent = bookings.length > 1 ? 'Changer la salle de ' + bookings.length + ' créneaux' : 'Modifier le créneau';
    $('rooms-course-delete').hidden = !bookings[0].room_id || bookings.length !== 1 || !['bts','event','session'].includes(bookings[0].source);
    $('rooms-course-delete').textContent = bookings[0].source === 'session' ? 'Libérer la salle pour ce créneau' : 'Supprimer ce créneau';
    $('rooms-course-description').textContent = bookings.slice(0, 8).map(b => b.title + ' · ' + frenchDate(b.date) + ' · ' + b.start + '–' + b.end).join('\n') + (bookings.length > 8 ? '\nEt ' + (bookings.length - 8) + ' autre(s) créneau(x).' : '');
    $('rooms-course-shared').hidden = !bookings.some(b => b.is_shared);
    $('rooms-course-shared').textContent = 'Les cours communs changent de salle pour toutes les promotions concernées.';
    const days = bookings.map(b => b.date).sort();
    roomOptions(moveForm.elements.room_id, bookings.every(b => b.room_id === bookings[0].room_id) ? bookings[0].room_id || '' : '', days.at(-1), days[0]);
    moveForm.elements.room_id.required = true; show(moveDialog); moveForm.elements.room_id.focus();
  }
  $('rooms-course-delete').addEventListener('click', () => {
    if (moving.length !== 1 || moveDialog.dataset.busy) return;
    removingSlot = moving[0];
    const linked = removingSlot.source === 'session';
    const groups = [...new Set((removingSlot.groups || []).map(g => g.promotion_name).filter(Boolean))].join(' / ');
    $('rooms-slot-confirm-heading').textContent = linked ? 'Libérer la salle pour ce créneau ?' : 'Supprimer ce créneau ?';
    $('rooms-slot-confirm-description').textContent = removingSlot.title + ' · ' + frenchDate(removingSlot.date) + ' · ' + removingSlot.start + '–' + removingSlot.end + (groups ? '\nPromotions : ' + groups : '');
    $('rooms-slot-confirm-effect').textContent = linked
      ? 'Seule la réservation de la salle pour ces horaires sera retirée. La session et ses cours sont conservés ; ce créneau restera à affecter à une salle.'
      : 'Ce créneau sera supprimé des plannings de toutes les promotions concernées et du formateur. La salle sera libérée et les heures recalculées. Cette suppression est définitive.';
    $('rooms-slot-confirm-action').textContent = linked ? 'Libérer la salle' : 'Supprimer le créneau';
    error('rooms-slot-confirm-error', ''); show(slotConfirm); $('rooms-slot-confirm-cancel').focus();
  });
  slotConfirm.addEventListener('close', () => { removingSlot = null; });
  $('rooms-slot-confirm-action').addEventListener('click', () => dialogWork(slotConfirm, 'rooms-slot-confirm-error', async () => {
    const booking = removingSlot; if (!booking) return;
    const result = booking.source === 'session'
      ? await request('/calendar-release', {key:booking.key, date:booking.date, revision:booking.revision, room_version:booking.room_version, confirm_release:true})
      : await request('/courses/' + encodeURIComponent(booking.id), {version:booking.version}, 'DELETE', '/admin/planning/api');
    selection.delete(booking.key); updateSelection(); slotConfirm.close(); moveDialog.close(); changed();
    try { localStorage.setItem('academy-planning-updated', String(Date.now())); } catch (_) {}
    dragMessage(result.message || 'Le créneau a été supprimé.', 'success');
  }));
  moveForm.addEventListener('submit', e => {
    e.preventDefault(); if (!moving.length || !moveForm.reportValidity()) return;
    dialogWork(moveDialog, 'rooms-course-error', async () => {
      await request('/calendar-move', {room_id: moveForm.elements.room_id.value, slots: moving.map(b => ({key: b.key, date: b.date, version: b.version, revision: b.revision, room_version: b.room_version}))});
      selection.clear(); updateSelection(); moveDialog.close(); changed();
    });
  });
  $('rooms-multiple').addEventListener('click', () => { multiple = !multiple; updateSelection(); });
  $('rooms-clear-selected').addEventListener('click', () => { selection.clear(); updateSelection(); });
  $('rooms-move-selected').addEventListener('click', () => { if (selection.size) openMove([...selection.values()]); });

  function reservationTimes() {
    const allDay = reservationForm.elements.all_day.checked;
    $('rooms-reservation-times').hidden = allDay;
    $('rooms-reservation-midnight').hidden = allDay;
    reservationForm.elements.start.disabled = allDay;
    reservationForm.elements.end.disabled = allDay || reservationForm.elements.end_at_midnight.checked;
  }
  function openReservation(roomId, day, booking = null) {
    editingReservation = booking; examTouched = Boolean(booking); reservationForm.reset(); error('rooms-reservation-error', '');
    const f = reservationForm.elements;
    $('rooms-reservation-heading').textContent = booking ? 'Modifier le créneau' : 'Créer un créneau';
    $('rooms-reservation-delete').hidden = !booking;
    $('rooms-repeat-wrap').hidden = Boolean(booking);
    f.repeat_until.disabled = Boolean(booking);
    f.repeat_until.value = '';
    roomOptions(f.room_id, roomId, day); f.date.value = day; f.title.value = booking?.title || '';
    f.trainer_names.value = booking?.trainer_names || '';
    f.all_day.checked = Boolean(booking && booking.start_min === 0 && booking.end_min === 1440);
    f.start.value = booking?.start || '09:00'; f.end.value = booking?.end === '24:00' ? '23:59' : booking?.end || '10:00';
    f.end_at_midnight.checked = Boolean(booking && booking.end_min === 1440 && booking.start_min !== 0);
    f.exam.checked = Boolean(booking?.exam); reservationTimes(); show(reservationDialog); f.title.focus();
  }
  $('rooms-book-period').addEventListener('click', () => {
    openReservation('', dayField.value);
    reservationForm.elements.start.value = '08:00';
    reservationForm.elements.end.value = '18:00';
  });
  table.addEventListener('click', event => {
    if (dragging || dragBusy || Date.now() < suppressClickUntil || event.target.closest?.('button[data-key]')) return;
    const cell = event.target.closest?.('td.room-can-create');
    if (cell && table.contains(cell)) openReservation(cell.dataset.roomId, cell.dataset.date);
  });
  reservationForm.elements.date.addEventListener('change', () => roomOptions(reservationForm.elements.room_id, reservationForm.elements.room_id.value, reservationForm.elements.date.value));
  reservationForm.elements.all_day.addEventListener('change', reservationTimes);
  reservationForm.elements.end_at_midnight.addEventListener('change', reservationTimes);
  reservationForm.elements.exam.addEventListener('change', () => { examTouched = true; });
  reservationForm.elements.title.addEventListener('input', () => {
    if (!examTouched) reservationForm.elements.exam.checked = /\bexamen\b/i.test(reservationForm.elements.title.value);
  });
  reservationForm.addEventListener('submit', event => {
    event.preventDefault(); if (!reservationForm.reportValidity()) return;
    dialogWork(reservationDialog, 'rooms-reservation-error', async () => {
      const f = reservationForm.elements;
      const saved = await request('/reservations' + (editingReservation ? '/' + encodeURIComponent(editingReservation.id) : ''), {
        repeat_until: !editingReservation && f.repeat_until.value || undefined,
        room_id: f.room_id.value, date: f.date.value, title: f.title.value, trainer_names: f.trainer_names.value,
        start: f.all_day.checked ? '00:00' : f.start.value, end: f.all_day.checked || f.end_at_midnight.checked ? '24:00' : f.end.value,
        exam: f.exam.checked, version: editingReservation?.version
      }, editingReservation ? 'PUT' : 'POST');
      if (editingReservation) selection.delete(editingReservation.key);
      updateSelection(); reservationDialog.close(); changed(); dragMessage(saved.message || 'Le créneau a été enregistré.', 'success');
    });
  });
  $('rooms-reservation-delete').addEventListener('click', () => {
    if (!editingReservation) return;
    $('rooms-reservation-confirm-text').textContent = 'Supprimer « ' + editingReservation.title + ' » du ' + frenchDate(editingReservation.date) + ' ? La salle sera libérée sur ces horaires.';
    error('rooms-reservation-confirm-error', ''); show(reservationConfirm);
  });
  $('rooms-reservation-confirm-delete').addEventListener('click', () => dialogWork(reservationConfirm, 'rooms-reservation-confirm-error', async () => {
    if (!editingReservation) return;
    await request('/reservations/' + encodeURIComponent(editingReservation.id), {version: editingReservation.version}, 'DELETE');
    selection.delete(editingReservation.key); updateSelection(); reservationConfirm.close(); reservationDialog.close(); changed();
    dragMessage('La réservation a été supprimée.', 'success');
  }));

  function blockTimes() { $('rooms-unavailable-times').hidden = blockForm.elements.all_day.checked; }
  function openBlock(block = null) {
    editingBlock = block; blockForm.reset(); error('rooms-unavailable-error', '');
    $('rooms-unavailable-heading').textContent = block ? 'Modifier l’indisponibilité' : 'Indiquer une indisponibilité';
    $('rooms-unavailable-delete').hidden = !block;
    roomOptions(blockForm.elements.room_id, block?.room_id || '', block?.end_date || $('rooms-date').value, block?.start_date);
    blockForm.elements.start_date.value = block?.start_date || $('rooms-date').value;
    blockForm.elements.no_end.checked = block?.end_date === '9999-12-31';
    blockForm.elements.end_date.value = block && !blockForm.elements.no_end.checked ? block.end_date : blockForm.elements.start_date.value;
    blockForm.elements.end_date.disabled = blockForm.elements.no_end.checked;
    blockForm.elements.all_day.checked = !block || (block.start === '00:00' && block.end === '24:00');
    if (block) { blockForm.elements.start.value = block.start; blockForm.elements.end.value = block.end === '24:00' ? '23:59' : block.end; blockForm.elements.reason.value = block.reason; }
    blockTimes(); show(blockDialog);
  }
  blockForm.elements.no_end.addEventListener('change', () => { blockForm.elements.end_date.disabled = blockForm.elements.no_end.checked; });
  for (const field of ['start_date','end_date','no_end']) blockForm.elements[field].addEventListener('change', () =>
    roomOptions(blockForm.elements.room_id, blockForm.elements.room_id.value, blockForm.elements.no_end.checked ? '9999-12-31' : blockForm.elements.end_date.value || blockForm.elements.start_date.value, blockForm.elements.start_date.value));
  blockForm.elements.all_day.addEventListener('change', blockTimes);
  blockForm.elements.start_date.addEventListener('input', () => { if (blockForm.elements.end_date.value < blockForm.elements.start_date.value) blockForm.elements.end_date.value = blockForm.elements.start_date.value; });
  $('rooms-unavailable-add').addEventListener('click', () => openBlock());
  blockForm.addEventListener('submit', e => {
    e.preventDefault(); if (!blockForm.reportValidity()) return;
    dialogWork(blockDialog, 'rooms-unavailable-error', async () => {
      const f = blockForm.elements;
      await request('/unavailability' + (editingBlock ? '/' + encodeURIComponent(editingBlock.id) : ''), {
        room_id: f.room_id.value, start_date: f.start_date.value, end_date: f.end_date.value, no_end: f.no_end.checked, reason: f.reason.value,
        start: f.all_day.checked ? '00:00' : f.start.value, end: f.all_day.checked ? '24:00' : f.end.value, version: editingBlock?.version
      }, editingBlock ? 'PUT' : 'POST');
      blockDialog.close(); changed();
    });
  });
  $('rooms-unavailable-delete').addEventListener('click', () => dialogWork(blockDialog, 'rooms-unavailable-error', async () => {
    await request('/unavailability/' + encodeURIComponent(editingBlock.id), {version: editingBlock.version}, 'DELETE'); blockDialog.close(); changed();
  }));
  $('rooms-export-open').addEventListener('click', () => {
    exportForm.elements.start.value = $('rooms-date').value; exportForm.elements.end.value = add($('rooms-date').value, 6);
    error('rooms-export-error', ''); show(exportDialog);
  });
  exportForm.addEventListener('submit', e => {
    e.preventDefault(); if (!exportForm.reportValidity()) return;
    dialogWork(exportDialog, 'rooms-export-error', async () => {
      const start = exportForm.elements.start.value, end = exportForm.elements.end.value;
      if (end < start) throw new Error('Choisissez une date de fin après la date de début.');
      window.open('/admin/salles/export.pdf?' + new URLSearchParams({start, end}), '_blank', 'noopener');
      exportDialog.close();
    });
  });

  const selectedSession = () => sessions.find(s => s.owner === form.elements.owner.value);
  function details() {
    const s = selectedSession(), fallback = !s || s.generated;
    $('rooms-session-fallback').hidden = fallback; $('rooms-session-fallback').disabled = fallback;
    error('rooms-session-error', '');
    $('rooms-session-detail').textContent = s ? 'Présentiel : ' + frenchDate(s.start) + (s.end ? ' → ' + frenchDate(s.end) : '') +
      (s.exam_dates?.length ? ' · Examen(s) : ' + s.exam_dates.map(frenchDate).join(', ') : '') +
      (s.exam_full_day?.length ? ' · Sans horaires d’examen, prévoir la journée entière.' : '') +
      (s.needs_schedule ? ' · Présentiel à compléter avant l’affectation de toute la session.' : '') : '';
    $('rooms-session-complete').hidden = !(s?.needs_schedule && s.generated);
    if (s) $('rooms-session-complete').href = 'https://plateformegestion.onrender.com/sessions/' + encodeURIComponent(s.owner.slice(8));
    form.elements.presence_start.value = s?.start || ''; form.elements.presence_end.value = s?.end || '';
    sessionRoomOptions(s?.config?.room_id || '', s?.config?.arrival_date === s?.start ? (s?.config?.arrival_room_id || '') : '');
    if (s && !s.config?.room_id && !s.assigned) {
      const preferred = s.formation === 'A3P' ? 'Salle 1'
        : s.formation === 'DESP' && /\bPARIS\b/i.test(s.name) ? '34 rue Poissonnière' : '';
      const option = [...form.elements.room_id.options].find(o => o.text === preferred);
      if (option) form.elements.room_id.value = option.value;
    }
    const period = s?.formation === 'A3P' && s.generated && s.onsite_period;
    const adjustable = period && (s.config?.room_period || period[0] !== s.start || period[1] !== s.end);
    $('rooms-record-wrap').hidden = !adjustable;
    form.elements.align_record.checked = Boolean(adjustable && s.config?.room_period?.join() === period.join());
    $('rooms-record-label').textContent = adjustable ? 'Caler les réservations sur la fiche du ' + frenchDate(period[0]) + ' au ' + frenchDate(period[1]) : '';
    form.elements.skip_holidays.checked = !s?.assigned || Boolean(s.config?.holidays);
    form.elements.pause_start.value = s?.config?.pause_start || '';
    form.elements.pause_end.value = s?.config?.pause_end || '';
    if (s && !s.generated && s.onsite_period && (s.start !== s.onsite_period[0] || s.end !== s.onsite_period[1])) {
      $('rooms-session-detail').textContent += ' · Dates de la fiche à vérifier du ' +
        frenchDate(s.onsite_period[0]) + ' au ' + frenchDate(s.onsite_period[1]) + '.';
    }
    form.elements.start.value = s?.config?.start || '08:00'; form.elements.end.value = s?.config?.end || '18:00';
    for (const input of form.querySelectorAll('[name=weekdays]')) input.checked = (s?.config?.weekdays || [0, 1, 2, 3, 4]).includes(Number(input.value));
  }
  function renderSessionOptions(preferred = form.elements.owner.value) {
    const filtered = sessionEditor.open && sessionsOnlyUnassigned.checked;
    const choices = filtered ? sessions.filter(s => s.unassigned_count > 0 || s.needs_schedule || (!s.assigned && s.unassigned_count === undefined)) : sessions;
    form.elements.owner.replaceChildren(new Option(choices.length ? 'Choisir une session' : filtered ? 'Aucune session à affecter' : 'Aucune session à partir du 26/10/2026', ''));
    for (const s of choices) {
      const state = s.assigned ? 'salle affectée' : s.assigned_count ? 'PARTIELLEMENT AFFECTÉE' : 'À AFFECTER';
      form.elements.owner.add(new Option((s.name || s.title) + ' · ' + frenchDate(s.start) + ' · ' + state, s.owner));
    }
    form.elements.owner.value = preferred; details();
  }
  $('rooms-unassigned-sessions').addEventListener('click', () => {
    if (form.dataset.busy || dragging || dragBusy) return;
    show(sessionsDialog); load();
  });
  async function editPendingSession(owner = '') {
    if (form.dataset.busy || sessionEditor.open) return;
    sessionPanelWasOpen = sessionPanel.open;
    sessionPlaceholder = document.createComment('room-session-position'); sessionPanel.before(sessionPlaceholder);
    $('rooms-sessions-host').append(sessionPanel); sessionsOnlyUnassigned.checked = Boolean(owner);
    show(sessionEditor); renderSessionOptions(owner); sessionPanel.open = true;
    if (!await loadSessions() || !sessionEditor.open) return;
    renderSessionOptions(owner);
    if (owner && form.elements.owner.value !== owner) error('rooms-session-error', 'Cette session ne figure plus dans la liste des sessions à affecter.');
    (form.elements.owner.value ? form.elements.room_id : form.elements.owner).focus();
  }
  $('rooms-browse-sessions').addEventListener('click', () => editPendingSession());
  for (const field of ['presence_start', 'presence_end']) form.elements[field].addEventListener('change', () => {
    if (field === 'presence_start') form.elements.arrival_room_id.value = '';
    sessionRoomOptions();
  });
  sessionsOnlyUnassigned.addEventListener('change', () => renderSessionOptions());
  sessionEditor.addEventListener('close', () => {
    if (!sessionPlaceholder) return;
    sessionPlaceholder.replaceWith(sessionPanel); sessionPlaceholder = null;
    sessionPanel.open = sessionPanelWasOpen; renderSessionOptions();
  });
  function loadSessions() {
    if (sessionsPromise) return sessionsPromise;
    sessionsPromise = (async () => {
      error('rooms-session-error', ''); const old = form.elements.owner.value;
      try {
        const result = await request('/sessions'); sessions = result.sessions.filter(s => s.owner.startsWith('session:')).sort((a, b) => (a.start || '9999').localeCompare(b.start || '9999'));
        const requested = new URLSearchParams(location.search).get('session_id');
        renderSessionOptions(old || (requested ? 'session:' + requested : '')); await load(); return true;
      } catch (e) { error('rooms-session-error', e.message); return false; }
      finally { sessionsPromise = null; }
    })(); return sessionsPromise;
  }
  $('rooms-session-panel').addEventListener('toggle', () => { if ($('rooms-session-panel').open && !sessions.length) loadSessions(); });
  $('rooms-sessions-reload').addEventListener('click', loadSessions); form.elements.owner.addEventListener('change', details);
  form.addEventListener('submit', async e => {
    e.preventDefault(); const s = selectedSession(); if (!s || !form.reportValidity() || form.dataset.busy) return;
    error('rooms-session-error', ''); form.dataset.busy = '1'; sessionEditor.dataset.busy = '1'; sessionsOnlyUnassigned.disabled = true;
    const f = form.elements, payload = {owner: s.owner, revision: s.revision, room_id: f.room_id.value, start: f.start.value, end: f.end.value,
      presence_start: f.presence_start.value, presence_end: f.presence_end.value, weekdays: [...form.querySelectorAll('[name=weekdays]:checked')].map(n => Number(n.value))};
    if (f.arrival_room_id.value && f.arrival_room_id.value !== f.room_id.value) {
      payload.arrival_date = f.presence_start.value;
      payload.arrival_room_id = f.arrival_room_id.value;
    }
    if (!s.generated) {
      payload.skip_holidays = f.skip_holidays.checked;
      payload.pause_start = f.pause_start.value;
      payload.pause_end = f.pause_end.value;
    }
    if (f.align_record.checked && s.onsite_period) {
      payload.room_period = s.onsite_period;
      payload.start = '08:00'; payload.end = '18:00';
    }
    const controls = [...form.elements].map(n => [n, n.disabled]); controls.forEach(([n]) => n.disabled = true);
    try { const result = await request('/sessions', payload); await loadSessions(); changed(); $('rooms-session-detail').textContent = result.message; }
    catch (e) { error('rooms-session-error', e.message); }
    finally {
      delete form.dataset.busy; delete sessionEditor.dataset.busy; sessionsOnlyUnassigned.disabled = false;
      controls.forEach(([n, disabled]) => n.disabled = disabled);
      $('rooms-session-fallback').disabled = !selectedSession() || selectedSession().generated;
    }
  });
  $('rooms-prev').addEventListener('click', () => { liveTime = false; $('rooms-date').value = add($('rooms-date').value || today(), -7); load(); });
  $('rooms-next').addEventListener('click', () => { liveTime = false; $('rooms-date').value = add($('rooms-date').value || today(), 7); load(); });
  dayField.addEventListener('change', () => { liveTime = false; load(); });
  $('rooms-today').addEventListener('click', resetTime);
  $('rooms-refresh').addEventListener('click', () => load(true));
  window.addEventListener('academy:rooms-changed', () => load());
  window.addEventListener('focus', () => load());
  document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });
  const requestedDate = new URLSearchParams(location.search).get('date');
  $('rooms-date').value = /^\d{4}-\d{2}-\d{2}$/.test(requestedDate || '') ? requestedDate : today();
  liveTime = !requestedDate || !dayField.value;
  timeField.value = liveTime ? parisTime() : '09:00';
  load();
  if (new URLSearchParams(location.search).has('session_id')) $('rooms-session-panel').open = true;
  setInterval(() => { if (!document.hidden) load(); }, 20000);
})();

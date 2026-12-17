(() => {
  'use strict';
  const portalRoot = document.body.dataset.testRoot || '';
  const root = document.querySelector('[data-gradebook]');
  if (!root) return;
  const $ = id => document.getElementById(id), state = JSON.parse($('gradebook-state').textContent);
  const teacher = state.role === 'trainer', dirty = new Set();
  let busy = false, editing = null, grading = null;
  const el = (tag, text, cls) => { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; if (cls) node.className = cls; return node; };
  const date = value => (value || '').split('-').reverse().join('/');
  const numeric = value => Number(value).toLocaleString('fr-FR', {maximumFractionDigits:2});
  function message(text, error = false) { const n = $('gb-feedback'); n.textContent = text; n.className = 'teach-feedback ' + (error ? 'error' : 'success'); n.hidden = false; }
  async function api(path, data) {
    const options = {method:data === undefined ? 'GET' : 'POST', credentials:'same-origin', cache:'no-store', headers:{Accept:'application/json', 'X-CSRF-Token':root.dataset.csrf}};
    if (data !== undefined) { options.headers['Content-Type'] = 'application/json'; options.body = JSON.stringify(data); }
    const response = await fetch(portalRoot + '/formateur/devoirs-notes/' + path, options), answer = await response.json().catch(() => ({}));
    if (!response.ok || !answer.ok) throw new Error(answer.message || 'Impossible d’enregistrer. Vérifiez votre connexion puis réessayez.');
    return answer.item;
  }
  async function run(button, action) {
    if (busy) return;
    busy = true;
    const caption = button?.textContent;
    if (button) { button.disabled = true; button.textContent = 'En cours…'; }
    try { await action(); } catch (error) { message(error.message, true); }
    finally { busy = false; if (button) { button.disabled = false; button.textContent = caption; } }
  }
  function keep(item) {
    const index = state.items.findIndex(i => i.id === item.id);
    if (index < 0) state.items.unshift(item); else state.items[index] = item;
    state.items.sort((a,b) => b.evaluation_date.localeCompare(a.evaluation_date) || b.created_at.localeCompare(a.created_at));
    render();
  }
  function option(select, value, text) { const n = el('option', text); n.value = value; select.append(n); }
  function filterSubjects() {
    const previous = $('gb-filter-subject').value, promotion = $('gb-filter-promotion').value;
    const available = new Map();
    state.items.forEach(item => item.groups.forEach(group => { if (!promotion || group.promotion_id === promotion) available.set(group.subject_id, group.name); }));
    const select = $('gb-filter-subject'); select.replaceChildren(); option(select, '', 'Toutes les matières');
    [...available.entries()].sort((a,b) => a[1].localeCompare(b[1], 'fr')).forEach(([id,name]) => option(select,id,name));
    if (available.has(previous)) select.value = previous;
  }
  function subjectBlock(item) {
    const subjects = new Map(), block = el('div', undefined, 'gb-subjects');
    for (const group of item.groups) {
      if (!subjects.has(group.subject_id)) subjects.set(group.subject_id, {name:group.name, promotions:[]});
      subjects.get(group.subject_id).promotions.push(group.nom);
    }
    for (const {name, promotions} of subjects.values()) {
      const row = el('div', undefined, 'gb-subject');
      row.append($('gb-book').content.cloneNode(true), el('strong', name), el('span', promotions.join(' · ')));
      block.append(row);
    }
    return block;
  }
  const searchable = text => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('fr');
  function render() {
    filterSubjects();
    const promotion = $('gb-filter-promotion').value, subject = $('gb-filter-subject').value, query = searchable($('gb-search').value.trim());
    const items = state.items.filter(item => item.groups.some(g =>
      (!promotion || g.promotion_id === promotion) && (!subject || g.subject_id === subject) &&
      (!query || [item.title, g.name, g.nom].some(value => searchable(value).includes(query)))));
    $('gb-count').textContent = items.length + (items.length > 1 ? ' éléments' : ' élément');
    const list = $('gb-list'); list.replaceChildren();
    if (!items.length) list.append(el('p', state.items.length ? 'Aucun résultat pour ces filtres.' : teacher ? (state.subjects.length ? 'Créez un devoir ou ajoutez une évaluation pour saisir vos premières notes.' : 'Aucune évaluation à afficher.') : 'Aucun devoir ni aucune évaluation pour le moment', 'teach-empty'));
    items.forEach(item => {
      const article = el('article', undefined, 'gb-item'), body = el('div', undefined, 'gb-body');
      const heading = el('div', undefined, 'gb-item-heading'), tags = el('div', undefined, 'gb-tags');
      article.append(subjectBlock(item), body);
      tags.append(el('span', item.kind === 'evaluation' ? 'Évaluation' : 'Devoir', 'teach-tag'));
      if (teacher) tags.append(el('span', item.published ? 'Publié' : 'Brouillon', 'teach-tag ' + (item.published ? 'success' : 'warning')));
      heading.append(el('h3', item.title), tags); body.append(heading);
      body.append(el('p', (item.kind === 'evaluation' ? 'Évaluation du ' + date(item.evaluation_date) : 'À rendre le ' + date(item.due_date)) + ' · Sur ' + numeric(item.scale) + ' · Coef. du devoir ' + numeric(item.coefficient)));
      const group = item.groups.length === 1 ? item.groups[0] : null;
      if (group) {
        const label = group.shared_unit ? 'Épreuve commune ' + group.shared_unit + ' · Coef. ' : 'Coef. matière ';
        body.append(el('p', group.subject_coefficient == null ? 'Coef. matière provisoire 1' :
          label + numeric(group.subject_coefficient) + ' · BTS ' + group.bts));
      }
      if (item.instructions) body.append(el('div', item.instructions, 'teach-read-content'));
      if (teacher) {
        const actions = el('div', undefined, 'teach-inline'), edit = el('button', 'Modifier', 'teach-button'), notes = el('button', item.has_draft ? 'Reprendre la saisie' : 'Saisir les notes', 'teach-button primary');
        edit.type = notes.type = 'button';
        edit.addEventListener('click', () => { if (!busy && canClose()) run(edit, async () => openEditor(await api(encodeURIComponent(item.id) + '/state'))); });
        notes.addEventListener('click', () => { if (!busy && canClose()) run(notes, async () => openGrades(await api(encodeURIComponent(item.id) + '/state'))); });
        actions.append(edit, notes, el('span', item.graded_count + ' note' + (item.graded_count > 1 ? 's' : '') + ' saisie' + (item.graded_count > 1 ? 's' : ''), 'teach-tag')); body.append(actions);
      } else if (item.result_url) {
        const link = el('a', 'Voir mon résultat', 'teach-button gb-result-link');
        link.href = root.dataset.studentPrefix + item.result_url;
        body.append(link);
      }
      article.id='travail-'+item.id;
      list.append(article);
      if (!teacher && location.hash === '#'+article.id) requestAnimationFrame(() => article.scrollIntoView({block:'center'}));
    });
  }
  ['gb-filter-promotion','gb-filter-subject'].forEach(id => $(id).addEventListener('change',render)); $('gb-search').addEventListener('input',render);
  render();
  if (!teacher) return;
  let autosave = null, originals = new Map(), restoring = false;
  const unsaved = () => dirty.size || autosave?.pending();
  function canClose() { return !unsaved() || window.confirm('Abandonner les modifications non enregistrées ?'); }
  function closeEditors() {
    autosave?.dispose(); autosave = null;
    dirty.clear(); $('gb-editor').hidden = $('gb-grades').hidden = true;
  }
  for (const id of ['gb-editor','gb-grades']) {
    const change = e => {
      if (restoring) return;
      if (id === 'gb-editor') dirty.add(id);
      else if (e.target.closest('[data-grade-student]')) autosave?.schedule();
    };
    $(id).addEventListener('input',change);
    $(id).addEventListener('change',change);
    $(id + '-close').addEventListener('click', () => { if (!busy && canClose()) closeEditors(); });
  }
  window.addEventListener('beforeunload', event => { if (unsaved()) { event.preventDefault(); event.returnValue = ''; } });
  window.addEventListener('pageshow', event => { if (event.persisted && !unsaved()) location.reload(); });
  function editorSubjects(selected = '') {
    const p = state.promotions.find(p => p.id === $('gb-promotion').value), select = $('gb-subject'); select.replaceChildren(); option(select,'','Choisir une matière');
    const day = $('gb-date').value;
    const available = new Map(state.subjects
      .filter(s => p && s.promotion_id === p.id && day >= s.start_date && day <= s.end_date)
      .map(s => [s.id,s.name]));
    available.forEach((name,id) => option(select,id,name));
    select.options[0].textContent = !p ? 'Choisissez une promotion' : !day ? 'Choisissez une date' :
      available.size ? 'Choisir une matière' : 'Aucune matière à cette date';
    if (!available.has(selected)) selected = '';
    if (!selected && available.size === 1) selected = available.keys().next().value;
    if (selected) select.value = selected;
  }
  function kindChanged() {
    const evaluation = $('gb-kind').value === 'evaluation';
    $('gb-due-label').hidden = evaluation; $('gb-due').required = !evaluation;
    $('gb-editor-title').textContent = (editing ? 'Modifier ' : 'Nouvelle ') + (evaluation ? 'l’évaluation' : 'le devoir');
    if (!editing) $('gb-editor-title').textContent = evaluation ? 'Ajouter une évaluation et ses notes' : 'Créer un devoir';
    $('gb-save').textContent = !editing && evaluation ? 'Créer et saisir les notes' : evaluation ? 'Enregistrer l’évaluation' : 'Enregistrer le devoir';
  }
  function openEditor(item = null, kind = 'homework') {
    closeEditors(); editing = item; $('gb-editor').hidden = false; $('gb-editor').reset();
    $('gb-kind').value = item?.kind || kind;
    $('gb-promotion').value = item?.groups[0].promotion_id || $('gb-filter-promotion').value || (state.promotions.length === 1 ? state.promotions[0].id : '');
    $('gb-date').value = item?.evaluation_date || state.today; $('gb-due').value = item?.due_date || state.today;
    editorSubjects(item?.groups[0].subject_id || $('gb-filter-subject').value);
    if (item && !$('gb-subject').value) { option($('gb-subject'),item.groups[0].subject_id,item.groups[0].name); $('gb-subject').value = item.groups[0].subject_id; }
    $('gb-promotion').disabled = $('gb-subject').disabled = !!item;
    $('gb-scope-note').hidden = !item;
    if (item) $('gb-scope-note').replaceChildren(subjectBlock(item), el('p', 'La promotion et la matière sont conservées pour préserver les notes'));
    $('gb-title').value = item?.title || ''; $('gb-instructions').value = item?.instructions || '';
    $('gb-scale').value = item?.scale ?? 20; $('gb-coefficient').value = item?.coefficient ?? 1; $('gb-published').checked = !!item?.published;
    kindChanged(); $('gb-editor').scrollIntoView({behavior:'smooth', block:'start'}); $('gb-title').focus({preventScroll:true});
  }
  $('gb-date').addEventListener('change', () => {
    if (!editing) editorSubjects($('gb-subject').value);
  });
  $('gb-promotion').addEventListener('change', () => editorSubjects()); $('gb-kind').addEventListener('change',kindChanged);
  $('gb-new-homework').addEventListener('click', () => { if (!busy && canClose()) openEditor(); });
  $('gb-new-evaluation').addEventListener('click', () => { if (!busy && canClose()) openEditor(null,'evaluation'); });
  $('gb-editor').addEventListener('submit', event => {
    event.preventDefault(); if (!event.currentTarget.reportValidity()) return;
    const data = {id:editing?.id || null,version:editing?.version || 0,kind:$('gb-kind').value,
      promotion_id:$('gb-promotion').value,subject_id:$('gb-subject').value,title:$('gb-title').value,
      instructions:$('gb-instructions').value,evaluation_date:$('gb-date').value,due_date:$('gb-due').value,
      scale:$('gb-scale').value,coefficient:$('gb-coefficient').value,published:$('gb-published').checked};
    const startGrading = !editing && data.kind === 'evaluation';
    run(event.submitter, async () => {
      const item = await api('enregistrer',data); dirty.delete('gb-editor'); $('gb-editor').hidden = true; keep(item);
      message(item.kind === 'evaluation' ? 'Évaluation enregistrée. Vous pouvez saisir les notes.' : 'Devoir enregistré.');
      if (startGrading) openGrades(item);
    });
  });
  function publication(item) {
    $('gb-publish-option').hidden = !!item.published;
    $('gb-publish-grades').checked = false;
    $('gb-grades-publication').textContent = item.published
      ? 'Après enregistrement, la note et le commentaire seront visibles par l’étudiant et son entreprise de rattachement.'
      : 'Les notes restent en brouillon tant que vous ne choisissez pas de les publier.';
  }
  function openGrades(item) {
    closeEditors(); grading = item;
    $('gb-paste').textContent = ''; $('gb-grades').hidden = false;
    $('gb-grades-title').textContent = item.title + ' · Notes sur ' + numeric(item.scale);
    $('gb-grades-scope').replaceChildren(subjectBlock(item));
    publication(item);
    const rows = $('gb-grades-rows'); rows.replaceChildren();
    if (!item.students.length) rows.append(el('p','Aucun étudiant confirmé dans cette promotion.','teach-empty'));
    item.students.forEach(student => {
      const grade = item.grades.find(g => g.candidate_id === student.id), row = el('div',undefined,'teach-grade-row'); row.dataset.gradeStudent = student.id;
      const name = el('strong', AcademyNames.fullName(student.nom, student.prenom)); name.append(el('small', student.promotion_name)); name.append(el('span', student.mode === 'presentiel' ? 'En présentiel' : student.mode === 'distanciel' ? 'En distanciel' : 'Modalité à préciser', 'study-badge mode-' + (['presentiel','distanciel'].includes(student.mode) ? student.mode : 'unknown')));
      const statusLabel = el('label','Statut'), status = el('select'); status.dataset.gradeStatus = '';
      [['pending','Non noté'],['graded','Noté'],['absent','Absent'],['exempt','Dispensé']].forEach(([value,label]) => option(status,value,label)); status.value = grade?.status || 'pending'; statusLabel.append(status);
      const scoreLabel = el('label','Sur ' + numeric(item.scale)), score = el('input'); score.type = 'number'; score.inputMode = 'decimal'; score.setAttribute('aria-label','Note de ' + AcademyNames.fullName(student.nom,student.prenom)); score.min = '0'; score.max = item.scale; score.step = '.01'; score.dataset.gradeScore = ''; score.value = grade?.score ?? ''; scoreLabel.append(score);
      const commentLabel = el('label','Commentaire sur le devoir (facultatif)'), comment = el('input'); comment.type = 'text'; comment.maxLength = 2000; comment.dataset.gradeComment = ''; comment.value = grade?.comment || ''; commentLabel.append(comment);
      const refresh = () => { score.disabled = ['absent','exempt'].includes(status.value); score.required = status.value === 'graded'; average(); };
      status.addEventListener('change', () => { if (status.value !== 'graded') score.value = ''; refresh(); });
      score.addEventListener('input', () => { if (score.value !== '') status.value = 'graded'; else if (status.value === 'graded') status.value = 'pending'; refresh(); });
      row.append(name,statusLabel,scoreLabel,commentLabel); rows.append(row); refresh();
    });
    originals = new Map(gradeRows().map(r => [r.id,JSON.stringify(r)]));
    restoring = true;
    const edits = new Map((item.draft?.rows || []).map(r => [r.id,r]));
    rows.querySelectorAll('[data-grade-student]').forEach(row => {
      const edit = edits.get(row.dataset.gradeStudent);
      if (!edit) return;
      const status = row.querySelector('[data-grade-status]');
      status.value = edit.status;
      status.dispatchEvent(new Event('change'));
      row.querySelector('[data-grade-score]').value = edit.score;
      row.querySelector('[data-grade-comment]').value = edit.comment;
    });
    restoring = false;
    autosave = window.teacherDraft({
      url:portalRoot + '/formateur/devoirs-notes/' + encodeURIComponent(item.id) + '/brouillon',
      csrf:root.dataset.csrf,initial:item.draft,status:$('gb-progress'),discard:$('gb-discard'),
      disabled:root.hasAttribute('data-preview'),
      onSaved(active) {
        const updated = state.items.find(entry => entry.id === item.id);
        if (updated && Boolean(updated.has_draft) !== active) {
          updated.has_draft = active;
          render();
        }
      },
      read(clear) {
        const changes = clear ? [] : gradeRows().filter(r => originals.get(r.id) !== JSON.stringify(r));
        return {rows:changes,payload:{version:item.version,rows:changes}};
      }
    });
    average(); $('gb-grades').scrollIntoView({behavior:'smooth',block:'start'});
  }
  function average() {
    let sum = 0, count = 0;
    root.querySelectorAll('[data-grade-student]').forEach(row => {
      const score = row.querySelector('[data-grade-score]');
      if (row.querySelector('[data-grade-status]').value === 'graded' && score.value !== '' && Number.isFinite(Number(score.value))) { sum += Number(score.value); count++; }
    });
    $('gb-average').textContent = count ? 'Moyenne : ' + numeric(sum/count) + ' / ' + numeric(grading.scale) + ' · ' + count + (count === 1 ? ' note' : ' notes') : 'Aucune note saisie';
  }
  function gradeRows() {
    return [...root.querySelectorAll('[data-grade-student]')].map(row => ({
      id:row.dataset.gradeStudent, status:row.querySelector('[data-grade-status]').value,
      score:row.querySelector('[data-grade-score]').value, comment:row.querySelector('[data-grade-comment]').value
    }));
  }
  $('gb-grades-rows').addEventListener('keydown', event => {
    if (!event.target.matches('[data-grade-score]') || event.key !== 'Enter') return;
    event.preventDefault();
    const cells = [...root.querySelectorAll('[data-grade-score]:enabled')];
    const next = cells[cells.indexOf(event.target) + (event.shiftKey ? -1 : 1)];
    if (next) { next.focus(); next.select(); }
  });
  $('gb-grades-rows').addEventListener('paste', event => {
    if (!event.target.matches('[data-grade-score]') || !event.clipboardData || busy) return;
    const text = event.clipboardData.getData('text/plain').replace(/\r\n?/g,'\n').replace(/\n$/,'');
    if (!text) return;
    event.preventDefault();
    const cells = [...root.querySelectorAll('[data-grade-score]')], start = cells.indexOf(event.target);
    const values = text.split('\n').map(s => s.trim().replace(',','.'));
    const alert = $('gb-paste');
    if (text.includes('\t') || start + values.length > cells.length ||
        values.some(v => v && (!/^\d+(\.\d{1,2})?$/.test(v) || Number(v) > Number(grading.scale)))) {
      alert.textContent = 'Aucune note collée. Vérifiez le nombre de lignes et copiez une seule colonne de notes entre 0 et ' + numeric(grading.scale) + '.';
      return;
    }
    const changes = values.map((value,i) => ({value,cell:cells[start+i]})).filter(edit => edit.value);
    if (changes.some(e => e.cell.disabled)) {
      alert.textContent = 'Aucune note collée. Laissez une ligne vide pour les étudiants absents ou dispensés.';
      return;
    }
    if (changes.length > 1 && changes.some(e => e.cell.value !== '') &&
        !confirm('Remplacer les notes déjà saisies dans ces lignes ?')) return;
    changes.forEach(({value,cell}) => {
      cell.value = value;
      cell.dispatchEvent(new Event('input',{bubbles:true}));
    });
    alert.textContent = 'Notes collées dans l’ordre affiché (' + changes.length + '). Vérifiez les noms avant d’enregistrer.';
  });
  $('gb-grades').addEventListener('submit', event => {
    event.preventDefault();
    if (!grading || !event.currentTarget.reportValidity() || root.hasAttribute('data-preview')) return;
    const students = gradeRows(), publish = $('gb-publish-grades').checked;
    run(event.submitter, async () => {
      $('gb-grades').inert = true;
      try {
        const revision = await autosave.pause();
        const item = await api(encodeURIComponent(grading.id) + '/notes',{version:grading.version,students,publish,revision});
        keep(item);
        openGrades(item);
        message(item.published ? 'Notes et commentaires publiés.' : 'Notes enregistrées en brouillon.');
      } catch (e) {
        autosave.resume();
        $('gb-paste').textContent = e.message;
        throw e;
      } finally { $('gb-grades').inert = false; }
    });
  });
  const requested = new URLSearchParams(location.search).get('noter');
  if (requested && state.items.some(item => item.id === requested)) {
    run(null,async () => openGrades(await api(encodeURIComponent(requested) + '/state')));
  }
})();

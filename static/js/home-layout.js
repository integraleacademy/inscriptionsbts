(() => {
  'use strict';
  const home = document.querySelector('[data-home][data-owner]');
  if (!home || !home.dataset.owner) return;
  const root = home.closest('.trainer-dashboard') || home;
  const blocks = new Map(Array.from(root.querySelectorAll('[data-widget]'), el => [el.dataset.widget,el]));
  if (blocks.size < 2) return;
  const namespace = document.body.dataset.testRoot ? 'demo' : home.dataset.preview === '1' ? 'preview' : 'account';
  const key = ['ia.layout.v1',namespace,home.dataset.home,home.dataset.owner].join('.');
  const defaults = [...blocks.keys()];
  const clean = order => [...new Set([...(Array.isArray(order) ? order : []),...defaults])].filter(id => blocks.has(id));
  let saved = null;
  try {
    const stored = JSON.parse(localStorage.getItem(key));
    if (Array.isArray(stored)) saved = clean(stored);
  } catch { /* The controls still work in browsers with storage disabled. */ }

  const create = (tag,cls,label) => {
    const el = document.createElement(tag);
    el.className = cls;
    if (label) el.textContent = label;
    return el;
  };
  function button(label,cls,text=label) {
    const el = create('button',cls,text);
    el.type='button';
    el.setAttribute('aria-label',label);
    return el;
  }
  const slots = new Map();
  for (const [id,el] of blocks) {
    const placeholder = document.createComment(id);
    el.before(placeholder);
    slots.set(id,placeholder);
  }
  const originalGroups = [...home.querySelectorAll(':scope > .ia-layout,:scope > .ia-pair')];
  const toolbar = create('div','hw-tools');
  const open = button('Personnaliser mon accueil','hw-open');
  const feedback = create('span','hw-feedback');
  feedback.setAttribute('role','status');
  toolbar.append(feedback,open);
  const title = home.querySelector('.ia-welcome') || document.querySelector('.co-heading');
  if (title) title.append(toolbar);
  else home.prepend(toolbar);
  const board = create('div','hw-board');
  const first = home.querySelector(':scope > .ia-layout,:scope > [data-widget]');
  home.insertBefore(board,first);
  function layout(order) {
    board.hidden = !order;
    originalGroups.forEach(el => el.hidden = !!order);
    if (!order) {
      for (const [id,el] of blocks) slots.get(id).after(el);
    } else {
      for (const id of order) board.append(blocks.get(id));
    }
  }
  layout(saved);

  const dialog = create('dialog','hw-editor');
  dialog.setAttribute('aria-labelledby','hw-heading');
  const heading = create('h2','', 'Personnaliser mon accueil');
  heading.id = 'hw-heading';
  const hint = create('p','hw-hint','Faites glisser les blocs ou utilisez les flèches. L’ordre est enregistré sur ce navigateur.');
  const live = create('span','hw-live');
  live.setAttribute('role','status');
  const list = create('ol','hw-list');
  const footer = create('div','hw-footer');
  const reset = button('Rétablir l’ordre initial','hw-reset');
  const cancel = button('Annuler','hw-cancel');
  const save = button('Enregistrer','hw-save');
  footer.append(reset,cancel,save);
  dialog.append(heading,hint,live,list,footer);
  document.body.append(dialog);

  let draft, restore, drag;
  function refresh() {
    for (const [index,row] of [...list.children].entries()) {
      row.querySelector('.hw-up').disabled = index === 0;
      row.querySelector('.hw-down').disabled = index === draft.length-1;
      row.querySelector('.hw-position').textContent = String(index+1);
    }
  }
  function move(id,to,control) {
    const from = draft.indexOf(id);
    if (to<0 || to>=draft.length || to===from) return;
    const row = list.children[from];
    const dest = list.children[to];
    draft.splice(from,1);
    draft.splice(to,0,id);
    if (from<to) dest.after(row); else dest.before(row);
    restore=false;
    refresh();
    const focus = control && !control.disabled ? control : row.querySelector('.hw-grip');
    focus.focus({preventScroll:true});
    row.scrollIntoView({block:'nearest'});
    live.textContent = blocks.get(id).dataset.label+' · Position '+(to+1)+' sur '+draft.length;
  }
  function draw(order) {
    draft = [...order];
    list.replaceChildren();
    for (const id of draft) {
      const label = blocks.get(id).dataset.label;
      const row = create('li','hw-tile');
      row.dataset.item = id;
      const grip = button('Déplacer « '+label+' » avec les flèches du clavier','hw-grip',label);
      const up = button('Monter « '+label+' »','hw-up','↑');
      const down = button('Descendre « '+label+' »','hw-down','↓');
      up.addEventListener('click',() => move(id,draft.indexOf(id)-1,up));
      down.addEventListener('click',() => move(id,draft.indexOf(id)+1,down));
      grip.addEventListener('keydown',e => {
        if (!['ArrowUp','ArrowDown','Home','End'].includes(e.key)) return;
        e.preventDefault();
        move(id,{ArrowUp:draft.indexOf(id)-1,ArrowDown:draft.indexOf(id)+1,Home:0,End:draft.length-1}[e.key],grip);
      });
      grip.addEventListener('pointerdown',e => {
        if (!e.isPrimary || e.button !== 0 || drag) return;
        grip.setPointerCapture(e.pointerId);
        row.classList.add('hw-drag');
        drag = {id,row,pointer:e.pointerId};
      });
      row.append(create('span','hw-position'),grip,up,down);
      list.append(row);
    }
    refresh();
  }
  function dropTarget(y) {
    const rows = [...list.children];
    let best = 0, distance = Infinity;
    rows.forEach((row,i) => {
      const box = row.getBoundingClientRect();
      const d = Math.abs(y-box.top-box.height/2);
      if (d<distance) {distance=d; best=i;}
    });
    return best;
  }
  function endDrag(event) {
    if (!drag || (event && drag.pointer!==event.pointerId)) return;
    const id = drag.id;
    drag = null;
    for (const row of list.children) row.classList.remove('hw-drag','hw-before','hw-after');
    if (event?.type==='pointerup') move(id,dropTarget(event.clientY));
  }
  list.addEventListener('pointermove',e => {
    if (!drag || e.pointerId!==drag.pointer) return;
    const box = list.getBoundingClientRect();
    if (e.clientY < box.top+26) list.scrollTop-=12;
    if (e.clientY > box.bottom-26) list.scrollTop+=12;
    const index=dropTarget(e.clientY), from=draft.indexOf(drag.id);
    for (const [i,row] of [...list.children].entries()) {
      row.classList.toggle('hw-before',i===index && index<from);
      row.classList.toggle('hw-after',i===index && index>from);
    }
  });
  for (const type of ['pointerup','pointercancel','lostpointercapture']) list.addEventListener(type,endDrag);
  open.addEventListener('click',() => {
    feedback.textContent = '';
    restore = !saved;
    draw(saved || defaults);
    dialog.showModal();
    list.scrollTop=0;
  });
  dialog.addEventListener('close',() => endDrag());
  cancel.addEventListener('click',() => dialog.close());
  reset.addEventListener('click',() => { restore=true; draw(defaults); live.textContent='Ordre initial rétabli. Enregistrez pour confirmer.'; });
  save.addEventListener('click',() => {
    saved = restore || draft.every((id,i)=>defaults[i]===id) ? null : [...draft];
    layout(saved);
    try {
      if (saved) localStorage.setItem(key,JSON.stringify(saved));
      else localStorage.removeItem(key);
      feedback.textContent = 'Ordre enregistré';
      setTimeout(() => { feedback.textContent = ''; },3000);
    } catch { feedback.textContent = 'Ordre modifié pour cette page uniquement.'; }
    dialog.close();
  });
})();

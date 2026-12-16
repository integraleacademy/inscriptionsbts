/* One revision per private draft. Autosaves never call a publication endpoint. */
window.teacherDraft = function ({url, csrf, initial, status, discard, read, disabled, onSaved}) {
  let revision = initial?.revision || '', timer, running, paused = false, disposed = false;
  let last = JSON.stringify(initial?.rows || []);
  const pending = () => running || JSON.stringify(read().rows) !== last;
  function show(text, error = false) {
    if (disposed) return;
    status.textContent = text;
    status.style.color = error ? '#9d3028' : '';
    discard.hidden = !revision || !!disabled;
    discard.disabled = paused || !!running;
  }
  async function send(value) {
    const response = await fetch(url, {method:'POST', credentials:'same-origin', cache:'no-store',
      headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},
      body:JSON.stringify({...value.payload, revision})});
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.ok) throw new Error(result.message || 'Impossible de sauvegarder le brouillon. Vérifiez votre connexion.');
    revision = result.revision;
    last = JSON.stringify(value.rows);
    if (!disposed) onSaved?.(!!revision);
  }
  async function save() {
    if (disabled || disposed || paused || running) return;
    const value = read();
    if (JSON.stringify(value.rows) === last) {
      show(revision ? 'Brouillon privé sauvegardé' : '');
      return;
    }
    running = send(value);
    show('Sauvegarde du brouillon…');
    let error;
    try { await running; } catch (e) { error = e; }
    running = null;
    if (disposed || paused) return;
    if (error) show(error.message, true);
    else if (pending()) schedule();
    else show(revision ? 'Brouillon privé sauvegardé' : '');
  }
  function schedule() {
    if (disabled || disposed || paused) return;
    clearTimeout(timer);
    show('Sauvegarde du brouillon…');
    timer = setTimeout(save, 700);
  }
  async function pause() {
    clearTimeout(timer);
    paused = true;
    discard.disabled = true;
    if (running) await running.catch(() => {});
    return revision;
  }
  function resume() {
    paused = false;
    discard.disabled = false;
    if (pending()) schedule();
  }
  function dispose() {
    disposed = true;
    clearTimeout(timer);
    discard.onclick = null;
  }
  discard.onclick = async () => {
    if (disabled || paused || !confirm('Effacer le brouillon privé et revenir à la dernière saisie validée ?')) return;
    const original = status.closest('form');
    original.inert = true;
    try {
      await pause();
      await send(read(true));
      dispose();
      location.reload();
    } catch (e) {
      original.inert = false;
      paused = false;
      show(e.message,true);
    }
  };
  show(revision ? 'Brouillon privé récupéré' : '');
  return {schedule, pause, resume, dispose, pending:() => !disposed && !disabled && !!pending()};
};

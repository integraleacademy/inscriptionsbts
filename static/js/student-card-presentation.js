(() => {
  const panel = document.querySelector('.paper');
  const zoom = document.querySelector('#zoom');
  let start;
  panel.addEventListener('touchstart', event => {
    start = event.touches.length === 1 && !zoom.checked && (window.visualViewport?.scale || 1) <= 1
      ? [event.touches[0].clientX, event.touches[0].clientY] : null;
  }, {passive: true});
  panel.addEventListener('touchcancel', () => { start = null; });
  panel.addEventListener('touchend', event => {
    if (!start) return;
    const dx = event.changedTouches[0].clientX - start[0];
    const dy = event.changedTouches[0].clientY - start[1];
    start = null;
    const vertical = Math.abs(dy) > Math.abs(dx);
    if (vertical && !getComputedStyle(panel).getPropertyValue('--card-rotation')) return;
    const [along, across] = vertical ? [dy, dx] : [dx, dy];
    if (Math.abs(along) > 55 && Math.abs(along) > 2 * Math.abs(across)) {
      document.getElementById(along < 0 ? 'verso' : 'recto').click();
    }
  }, {passive: true});
  document.querySelectorAll('.control').forEach(input => {
    input.addEventListener('change', () => panel.scrollTo(0, 0));
  });
})();

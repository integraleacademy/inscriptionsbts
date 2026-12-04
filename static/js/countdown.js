(() => {
  const catalog = document.querySelector('#choix-formation[data-server-now]');
  if (!catalog) return;
  const clocks = Array.from(catalog.querySelectorAll('.home-countdown[data-opens]'), panel => ({
    opensAt: Date.parse(panel.dataset.opens),
    units: ['days', 'hours', 'minutes', 'seconds'].map(unit => panel.querySelector(`[data-unit="${unit}"]`))
  }));
  if (!clocks.length) return;
  const serverStart = Date.parse(catalog.dataset.serverNow);
  const started = performance.now();
  function update() {
    const now = serverStart + (performance.now() - started);
    for (const {opensAt, units} of clocks) {
      const seconds = Math.ceil((opensAt - now) / 1000);
      if (seconds <= 0) {
        clearInterval(timer);
        window.location.reload();
        return;
      }
      const parts = [Math.floor(seconds / 86400), Math.floor(seconds / 3600) % 24,
                     Math.floor(seconds / 60) % 60, seconds % 60];
      units.forEach((node, i) => { node.textContent = String(parts[i]).padStart(2, '0'); });
    }
  }
  const timer = setInterval(update, 1000);
  update();
})();

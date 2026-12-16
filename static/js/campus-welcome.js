(() => {
  'use strict';
  const dialog = document.getElementById('ia-welcome');
  if (!dialog?.showModal) return;
  const replay = document.querySelector('.ia-replay');
  const key = 'ia-campus-welcome-' + dialog.dataset.space;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  let frame, timer, exit;
  const sky = () => {
    const canvas = dialog.querySelector('canvas'), ctx = canvas.getContext('2d');
    if (!ctx) return;
    const w = canvas.clientWidth, h = canvas.clientHeight, scale = Math.min(1.6,window.devicePixelRatio || 1);
    canvas.width = w*scale; canvas.height = h*scale;
    ctx.scale(scale,scale);
    const stars = Array.from({length:Math.min(240,w/4)},()=>[Math.random()*w, Math.random()*h, Math.random()+.2]);
    // Each plume has its own burst time and velocity. Trails slow down as the sparks fall.
    const shells = [[.16,.33,.13],[.81,.26,.45],[.9,.61,1.3],[.08,.7,1.8],[.27,.13,2.1],[.7,.18,2.5]];
    const sparks = shells.flatMap(([x,y,delay]) => Array.from({length:92},(_,i) => {
      const angle = Math.PI*2*i/92, speed = Math.min(w,h)*(.13+.27*Math.random());
      return {x:x*w,y:y*h,at:delay+Math.random()*.07,life:1.15+Math.random()*.75,
        vx:Math.cos(angle)*speed,vy:Math.sin(angle)*speed,color:['#ffc14e','#fff4d6','#ffdb83','#b9dafa'][i%4]};
    }));
    const start = performance.now();
    const draw = now => {
      const t = (now-start)/1000;
      ctx.clearRect(0,0,w,h);
      ctx.fillStyle = '#fff4dc';
      for (const [x,y,size] of stars) {
        ctx.globalAlpha=.5+.3*Math.sin(t*1.9+x);
        ctx.fillRect(x,y,size,size);
      }
      for (const s of sparks) {
        const a = t-s.at;
        if (a<0 || a>=s.life) continue;
        const b = Math.max(0,a-.05);
        const travel = n => (1-Math.exp(-1.85*n))/1.85;
        ctx.globalAlpha = Math.pow(1-a/s.life,1.35);
        ctx.strokeStyle=s.color; ctx.lineWidth=1.6; ctx.lineCap='round';
        ctx.beginPath();
        ctx.moveTo(s.x+s.vx*travel(b), s.y+s.vy*travel(b)+41*b*b);
        ctx.lineTo(s.x+s.vx*travel(a), s.y+s.vy*travel(a)+41*a*a);
        ctx.stroke();
      }
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
  };
  const clean = () => {
    cancelAnimationFrame(frame); clearTimeout(timer); clearTimeout(exit);
    dialog.classList.remove('ia-leaving');
  };
  const dismiss = () => {
    if (!dialog.open || dialog.classList.contains('ia-leaving')) return;
    dialog.classList.add('ia-leaving');
    exit = setTimeout(()=>dialog.close(),reduced.matches?0:340);
  };
  const show = () => {
    clean();
    dialog.showModal();
    try { sessionStorage.setItem(key,'1'); } catch (_) { /* storage is optional */ }
    timer = setTimeout(dismiss,3800);
    if (!reduced.matches) sky();
  };
  dialog.addEventListener('close',clean);
  dialog.querySelectorAll('button').forEach(button => button.addEventListener('click',dismiss));
  replay.hidden=false;
  replay.addEventListener('click',show);
  window.addEventListener('pagehide',()=>{ if (dialog.open) dialog.close(); clean(); });
  if (location.hash || reduced.matches) return;
  try { if (sessionStorage.getItem(key)) return; } catch (_) { return; }
  show();
})();

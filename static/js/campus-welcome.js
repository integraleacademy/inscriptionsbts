// Intégrale Academy — same bird, flight, ribbons and fireworks as the public welcome.
(()=>{
    'use strict';
    const dialog = document.getElementById('ia-welcome');
    if (!dialog?.showModal) return;
    const replay = document.querySelector('.ia-replay');
    const key = 'ia-campus-flight-' + dialog.dataset.space + (document.body.dataset.testRoot ? '-test' : '');
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    const find = (name)=>dialog.querySelector('.ia-launch-' + name);
    const controls = {
        current: null
    };
    const birdCrop = {
        x: 400,
        y: 530,
        width: 965,
        height: 922,
        imageWidth: 5906,
        imageHeight: 1772
    };
    let timer, exit, curtain;
    const cleanup = [];
    const drawMs = 1350;
    const holdMs = 1200;
    const glideMs = 1600;
    const dockMs = 240;
    const takeoffMs = drawMs + holdMs;
    const arrivalMs = takeoffMs + glideMs;
    for (const [name, ms] of Object.entries({
        takeoff: takeoffMs,
        glide: glideMs,
        landing: arrivalMs,
        dock: dockMs
    })){
        dialog.style.setProperty('--bird-' + name, ms + 'ms');
    }
    function strand(t, fold, gold) {
        const u = 1 - t;
        const start = gold ? .42 + .24 * fold : .97 - .18 * fold;
        const controlOne = gold ? 1.26 - .16 * fold : .44 + .16 * fold;
        const controlTwo = gold ? .99 + .22 * fold : 1.16 - .22 * fold;
        const end = gold ? .60 - .16 * fold : .77 + .26 * fold;
        return u ** 3 * start + 3 * u ** 2 * t * controlOne + 3 * u * t ** 2 * controlTwo + t ** 3 * end;
    }
    function paintSky(canvas, blue, amber, reduced) {
        const context = canvas.getContext('2d');
        const blueInk = blue.getContext('2d'), amberInk = amber.getContext('2d');
        if (!context || !blueInk || !amberInk) return;
        const { width, height } = canvas.getBoundingClientRect();
        if (!width || !height) return;
        const scale = Math.min(window.devicePixelRatio || 1, 1.5, Math.sqrt(2_400_000 / (width * height)));
        for (const layer of [
            context,
            blueInk,
            amberInk
        ]){
            layer.canvas.width = Math.round(width * scale);
            layer.canvas.height = Math.round(height * scale);
            layer.setTransform(scale, 0, 0, scale, 0, 0);
        }
        let seed = 1206;
        function random() {
            seed = Math.imul(seed, 1664525) + 1013904223 >>> 0;
            return seed / 4294967296;
        }
        const stars = Math.min(1150, Math.round(width * height / 1150));
        for(let i = 0; i < stars; i++){
            const x = random() * width, y = random() * height;
            const radius = .32 + random() ** 3 * 1.05;
            context.globalAlpha = .14 + random() * .62;
            context.fillStyle = i % 4 === 0 ? '#ffd6a8' : '#cdd9f6';
            context.beginPath();
            context.arc(x, y, radius, 0, Math.PI * 2);
            context.fill();
            if (i % 41 === 0) {
                context.globalAlpha = .52;
                context.beginPath();
                context.moveTo(x, y - 4.7);
                context.quadraticCurveTo(x + .45, y - .55, x + 3.2, y);
                context.quadraticCurveTo(x + .45, y + .55, x, y + 4.7);
                context.quadraticCurveTo(x - .45, y + .55, x - 3.2, y);
                context.quadraticCurveTo(x - .45, y - .55, x, y - 4.7);
                context.fill();
            }
        }
        for (const gold of [
            false,
            true
        ]){
            const context = gold ? amberInk : blueInk;
            const light = context.createLinearGradient(0, 0, width, height * .16);
            const tones = gold ? [
                '#d98d51',
                '#ffe4ac',
                '#b77648',
                '#694b45',
                '#d2a167',
                '#fff1be'
            ] : [
                '#a1bef1',
                '#617eae',
                '#5a567d',
                '#a98283',
                '#849ee3',
                '#5d8bbd'
            ];
            tones.forEach((tone, index)=>light.addColorStop(index / (tones.length - 1), tone));
            context.strokeStyle = light;
            const strands = gold ? 48 : 36;
            for(let row = 0; row < strands; row++){
                const fold = row / (strands - 1) - .5;
                context.globalAlpha = (gold ? .2 : .1) + .28 * Math.cos(fold * 13) ** 6;
                context.lineWidth = row % 13 === 0 ? 1.15 : .55;
                context.beginPath();
                for(let col = 0; col <= 120; col++){
                    const t = col / 120, x = width * (t * 1.12 - .06), y = height * strand(t, fold, gold);
                    if (col === 0) context.moveTo(x, y);
                    else context.lineTo(x, y);
                }
                context.stroke();
            }
            context.fillStyle = gold ? '#ffe4b2' : '#bfd8ff';
            for(let i = 0; i < stars * (gold ? .95 : .45); i++){
                const t = random(), fold = random() - .5;
                const dust = (random() - .5) * random() ** 2 * height * .14;
                const x = width * (t * 1.12 - .06), y = height * strand(t, fold, gold) + dust;
                const radius = .3 + random() ** 4 * 1.2;
                context.globalAlpha = .12 + .7 * random();
                context.beginPath();
                context.arc(x, y, radius, 0, Math.PI * 2);
                context.fill();
            }
        }
        if (reduced) {
            for (const [cx, cy, size] of [
                [
                    .14,
                    .26,
                    .15
                ],
                [
                    .85,
                    .19,
                    .12
                ]
            ]){
                const radius = size * Math.min(width, height);
                for(let i = 0; i < 80; i++){
                    const angle = i * 2.4, length = radius * (.37 + .63 * random());
                    const dx = Math.cos(angle) * length, dy = Math.sin(angle) * length;
                    const x = cx * width, y = cy * height;
                    context.globalAlpha = .23 + random() * .55;
                    context.strokeStyle = cx < .5 ? '#ffd799' : '#bddcff';
                    context.lineWidth = .55 + random();
                    context.beginPath();
                    context.moveTo(x + dx * .35, y + dy * .35);
                    context.quadraticCurveTo(x + dx * .8, y + dy * .8, x + dx, y + dy + length * .09);
                    context.stroke();
                }
            }
        }
        context.globalAlpha = 1;
    }
    function sky() {
        const canvas = find('skyArt'), cool = find('blueRibbon'), warm = find('goldRibbon');
        const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
        const paint = ()=>paintSky(canvas, cool, warm, motion.matches);
        const observer = new ResizeObserver(paint);
        observer.observe(canvas);
        motion.addEventListener('change', paint);
        return ()=>{
            observer.disconnect();
            motion.removeEventListener('change', paint);
        };
    }
    const palette = [
        '#ffc571',
        '#a8d7ff',
        '#ffdbaa',
        '#ff9988',
        '#c4b8ff',
        '#ffd49a'
    ];
    function travel(age) {
        return (1 - Math.exp(-.86 * age)) / .86;
    }
    function fireworks() {
        const canvas = find('fireworks');
        const ctx = canvas?.getContext('2d');
        if (!canvas || !ctx) return;
        const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
        const sparks = [], glows = [];
        let width = 0, height = 0, frame = 0, last = 0, sequence = 0;
        let cascadeAt = null;
        let cue = 0;
        let lastGesture = -Infinity;
        function burst(x, y, color, age = 0, scale = 1, durationScale = 1) {
            const narrow = width < 600;
            const count = narrow ? 74 : 108;
            const capacity = narrow ? 460 : 780;
            const excess = sparks.length + count - capacity;
            if (excess > 0) sparks.splice(0, excess);
            const spread = Math.min(width, height) * (narrow ? .34 : .23) * scale;
            glows.push({
                x,
                y,
                age,
                size: spread * .8,
                color
            });
            for(let i = 0; i < count; i++){
                const angle = 2 * Math.PI * i / count + Math.random() * .075;
                const depth = Math.sqrt(1 - Math.random() ** 2);
                const speed = spread * depth * (i % 5 === 0 ? .57 : 1 + .34 * Math.random());
                sparks.push({
                    x,
                    y,
                    vx: Math.cos(angle) * speed,
                    vy: Math.sin(angle) * speed,
                    age,
                    duration: (1.75 + Math.random() * 1.05) * durationScale,
                    tail: .68 + Math.random() * .75,
                    gravity: spread * (.24 + Math.random() * .18),
                    width: .75 + Math.random() * 1.05,
                    color: i % 5 === 0 ? '#fff1c4' : color,
                    glitter: i % 3 === 0
                });
            }
        }
        function wake() {
            if (frame || !width || motion.matches || document.hidden) return;
            last = 0;
            frame = requestAnimationFrame(draw);
        }
        function userBurst(event) {
            if (!canvas || !width || motion.matches || document.hidden || performance.now() - lastGesture < 360) return;
            lastGesture = performance.now();
            const bounds = canvas.getBoundingClientRect();
            burst(event.clientX - bounds.left, event.clientY - bounds.top, palette[sequence++ % palette.length]);
            wake();
        }
        function goldenRain() {
            const count = width < 600 ? 70 : 140;
            const speed = Math.min(height * .24, 185);
            for(let i = 0; i < count; i++){
                sparks.push({
                    x: width * (.04 + Math.random() * .92),
                    y: height * (.05 + Math.random() * .46),
                    vx: speed * (.025 + .08 * Math.random()),
                    vy: speed * (.42 + Math.random()),
                    age: -Math.random() * .30,
                    duration: .65 + Math.random() * .55,
                    tail: .09 + Math.random() * .15,
                    gravity: speed * .42,
                    width: .6 + Math.random(),
                    color: i % 4 === 0 ? '#fff1c8' : '#f8bf71',
                    glitter: true
                });
            }
        }
        function playCues(now) {
            if (cascadeAt === null) return;
            const elapsed = now - cascadeAt;
            if (cue === 0) {
                burst(width * .16, height * .29, '#ffcb79', .05, 1.18, .68);
                cue++;
            }
            if (cue === 1 && elapsed >= 290) {
                burst(width * .84, height * .22, '#a8d7ff', .04, 1.1, .67);
                cue++;
            }
            if (cue === 2 && elapsed >= 640) {
                goldenRain();
                cascadeAt = null;
            }
        }
        function draw(now) {
            if (!ctx) return;
            if (now - last < 1000 / 32) {
                frame = requestAnimationFrame(draw);
                return;
            }
            const dt = last ? Math.min((now - last) / 1000, .065) : .016;
            last = now;
            ctx.clearRect(0, 0, width, height);
            ctx.globalCompositeOperation = 'lighter';
            playCues(now);
            for(let i = glows.length - 1; i >= 0; i--){
                const g = glows[i];
                g.age += dt;
                if (g.age > 1.1) {
                    glows.splice(i, 1);
                    continue;
                }
                const radius = g.size * (.35 + g.age);
                const glow = ctx.createRadialGradient(g.x, g.y, 0, g.x, g.y, radius);
                glow.addColorStop(0, '#fff1c0');
                glow.addColorStop(.12, g.color + 'a0');
                glow.addColorStop(1, g.color + '00');
                ctx.fillStyle = glow;
                ctx.globalAlpha = .47 * (1 - g.age / 1.1) ** 2;
                ctx.fillRect(g.x - radius, g.y - radius, 2 * radius, 2 * radius);
            }
            for(let i = sparks.length - 1; i >= 0; i--){
                const s = sparks[i];
                s.age += dt;
                if (s.age <= 0) continue;
                const life = s.duration - s.age;
                if (life <= 0) {
                    sparks.splice(i, 1);
                    continue;
                }
                const end = s.age, start = Math.max(0, end - s.tail), mid = (start + end) / 2;
                const forward = travel(end), back = travel(start), middle = travel(mid);
                const x = s.x + s.vx * forward, y = s.y + s.vy * forward + .5 * s.gravity * end ** 2;
                const tx = s.x + s.vx * back, ty = s.y + s.vy * back + .5 * s.gravity * start ** 2;
                const mx = s.x + s.vx * middle, my = s.y + s.vy * middle + .5 * s.gravity * mid ** 2;
                const trail = ctx.createLinearGradient(tx, ty, x, y);
                trail.addColorStop(0, s.color + '00');
                trail.addColorStop(.45, s.color + '50');
                trail.addColorStop(1, s.color);
                const alpha = Math.min(1, life * 1.4);
                ctx.globalAlpha = alpha;
                ctx.strokeStyle = trail;
                ctx.lineWidth = s.width;
                ctx.beginPath();
                ctx.moveTo(tx, ty);
                ctx.quadraticCurveTo(2 * mx - (tx + x) / 2, 2 * my - (ty + y) / 2, x, y);
                ctx.stroke();
                ctx.fillStyle = s.color;
                ctx.fillRect(x - .8, y - .8, 1.6, 1.6);
                if (s.glitter) {
                    ctx.globalAlpha = alpha * (.5 + .35 * Math.cos(i + end * 4));
                    ctx.fillStyle = '#ffefc8';
                    ctx.fillRect(mx - .65, my - .65, 1.3, 1.3);
                }
            }
            ctx.globalAlpha = 1;
            frame = sparks.length || glows.length || cascadeAt !== null ? requestAnimationFrame(draw) : 0;
        }
        function stopIfHidden() {
            if (!motion.matches && !document.hidden) return;
            cancelAnimationFrame(frame);
            frame = 0;
            cascadeAt = null;
            sparks.length = 0;
            glows.length = 0;
            ctx?.clearRect(0, 0, width, height);
        }
        function resize() {
            if (!canvas || !ctx) return;
            const bounds = canvas.getBoundingClientRect();
            if (!bounds.width || !bounds.height || width === bounds.width && height === bounds.height) return;
            width = bounds.width;
            height = bounds.height;
            const scale = Math.min(window.devicePixelRatio || 1, 1.5);
            canvas.width = Math.round(width * scale);
            canvas.height = Math.round(height * scale);
            ctx.setTransform(scale, 0, 0, scale, 0, 0);
        }
        resize();
        controls.current = {
            cascade () {
                if (motion.matches || document.hidden) return;
                cascadeAt = performance.now();
                cue = 0;
                wake();
            }
        };
        canvas.addEventListener('pointerdown', userBurst);
        const observer = new ResizeObserver(resize);
        observer.observe(canvas);
        motion.addEventListener('change', stopIfHidden);
        document.addEventListener('visibilitychange', stopIfHidden);
        return ()=>{
            controls.current = null;
            canvas.removeEventListener('pointerdown', userBurst);
            cancelAnimationFrame(frame);
            observer.disconnect();
            motion.removeEventListener('change', stopIfHidden);
            document.removeEventListener('visibilitychange', stopIfHidden);
        };
    }
    const clamp = (n)=>Math.max(0, Math.min(1, n));
    function launch(openedAt) {
        const svg = find('flight'), figure = svg.querySelector('[data-bird]'), nib = svg.querySelector('[data-nib]');
        const route = svg.querySelector('[data-trail]'), mark = find('brand'), title = find('wordLine');
        const dust = svg.querySelector('[data-dust]'), motes = dust.querySelectorAll('circle');
        if (!svg || !figure || !nib || !route || !mark || !title || !motes) return;
        const preference = window.matchMedia('(prefers-reduced-motion: reduce)');
        if (preference.matches) return;
        const outline = Array.from(figure.querySelectorAll('path'));
        const landing = mark.querySelector('svg')?.getAnimations()[0];
        const lengths = outline.map((path)=>path.getTotalLength());
        const total = lengths.reduce((sum, length)=>sum + length, 0);
        const { x, y, width: cropWidth, height: cropHeight, imageWidth, imageHeight } = birdCrop;
        let startSize = 1, endSize = 1, distance = 0, frame = 0;
        function measure() {
            if (!svg || !title || !mark || !route) return;
            const bounds = svg.getBoundingClientRect(), logo = mark.getBoundingClientRect(), text = title.getBoundingClientRect();
            if (!bounds.width || !bounds.height) return;
            const sx = text.left - bounds.left + text.width / 2, sy = text.top - bounds.top + text.height * .45;
            const ex = logo.left - bounds.left + logo.width * (x + cropWidth / 2) / imageWidth;
            const ey = logo.top - bounds.top + logo.height * (y + cropHeight / 2) / imageHeight;
            startSize = Math.min(190, bounds.width * .32, bounds.height * .265) / 100;
            endSize = logo.width * cropWidth / imageWidth / 100;
            svg.setAttribute('viewBox', `0 0 ${bounds.width} ${bounds.height}`);
            route.setAttribute('d', `M${sx} ${sy} C${sx + bounds.width * .23} ${sy - bounds.height * .16}, ${ex + bounds.width * .30} ${ey - bounds.height * .012}, ${ex} ${ey}`);
            distance = route.getTotalLength();
        }
        function draw(now) {
            if (!svg || !figure || !route || !nib || !motes) return;
            const start = typeof landing?.startTime === 'number' ? landing.startTime : openedAt;
            const ms = Math.max(0, now - start);
            if (ms > arrivalMs + dockMs || preference.matches || document.hidden) {
                svg.style.opacity = '0';
                return;
            }
            const trace = clamp(ms / drawMs);
            const traced = trace * total;
            let consumed = 0;
            for(let i = 0; i < outline.length; i++){
                const part = clamp((traced - consumed) / lengths[i]);
                outline[i].style.strokeDashoffset = String(1 - part);
                if (part > 0 && part < 1) {
                    const tip = outline[i].getPointAtLength(lengths[i] * part);
                    nib.setAttribute('transform', `translate(${tip.x} ${tip.y})`);
                }
                consumed += lengths[i];
            }
            const t = clamp((ms - takeoffMs) / glideMs);
            const flight = t * t * (3 - 2 * t);
            const pos = route.getPointAtLength(distance * flight);
            const size = startSize + (endSize - startSize) * flight;
            figure.setAttribute('transform', `translate(${pos.x} ${pos.y}) rotate(${-23 * Math.sin(Math.PI * flight)}) scale(${size}) translate(-50 -${50 * cropHeight / cropWidth})`);
            figure.setAttribute('fill-opacity', String(clamp((trace - .55) / .4)));
            nib.style.opacity = String(clamp(ms / 85) * (1 - clamp((ms - (drawMs - 65)) / 140)));
            const tail = Math.min(flight, .19 * Math.sin(Math.PI * t));
            route.style.strokeDasharray = `${tail} 1`;
            route.style.strokeDashoffset = String(tail - flight);
            route.style.opacity = String(clamp(tail * 12));
            motes.forEach((star, i)=>{
                const p = route.getPointAtLength(Math.max(0, flight - tail * (i + 1) / motes.length) * distance);
                const scatter = Math.sin(i * 5 + t * 9) * (i + 1) * .75;
                star.setAttribute('cx', String(p.x + scatter));
                star.setAttribute('cy', String(p.y + Math.cos(i * 3) * scatter));
            });
            if (dust) dust.style.opacity = String(clamp(tail * 7));
            svg.style.opacity = String(1 - clamp((ms - arrivalMs) / dockMs));
            frame = requestAnimationFrame(draw);
        }
        function resume() {
            cancelAnimationFrame(frame);
            frame = requestAnimationFrame(draw);
        }
        measure();
        const observer = new ResizeObserver(measure);
        observer.observe(svg);
        observer.observe(mark);
        observer.observe(title);
        resume();
        preference.addEventListener('change', resume);
        document.addEventListener('visibilitychange', resume);
        return ()=>{
            cancelAnimationFrame(frame);
            observer.disconnect();
            preference.removeEventListener('change', resume);
            document.removeEventListener('visibilitychange', resume);
        };
    }
    function clean() {
        cancelAnimationFrame(curtain);
        clearTimeout(timer);
        clearTimeout(exit);
        while(cleanup.length)cleanup.pop()?.();
        delete dialog.dataset.leaving;
        find('flight').style.opacity = '0';
    }
    function dismiss() {
        if (!dialog.open || dialog.dataset.leaving) return;
        if (reduced.matches) {
            dialog.close();
            return;
        }
        dialog.dataset.leaving = 'true';
        const start = performance.now();
        function openCurtains(now) {
            const t = clamp((now - start) / 500), p = t * t * (3 - 2 * t);
            dialog.style.setProperty('--opening-width', .1 + 160 * p + '%');
            dialog.style.setProperty('--opening-height', .1 + 155 * p + '%');
            if (t < 1) curtain = requestAnimationFrame(openCurtains);
        }
        openCurtains(start);
        exit = setTimeout(()=>dialog.close(), 500);
    }
    function show() {
        clean();
        dialog.showModal();
        try {
            sessionStorage.setItem(key, '1');
        } catch  {}
        timer = setTimeout(dismiss, reduced.matches ? 3800 : arrivalMs + 2000);
        if (!reduced.matches) cleanup.push(launch(performance.now()), sky(), fireworks());
    }
    find('welcome').addEventListener('animationend', ()=>controls.current?.cascade());
    find('skip').addEventListener('click', ()=>dialog.close());
    find('discover').addEventListener('click', dismiss);
    dialog.addEventListener('close', clean);
    replay.hidden = false;
    replay.addEventListener('click', show);
    window.addEventListener('pagehide', ()=>{
        if (dialog.open) dialog.close();
        clean();
    });
    if (location.hash || reduced.matches) return;
    try {
        if (sessionStorage.getItem(key)) return;
    } catch  {
        return;
    }
    show();
})();

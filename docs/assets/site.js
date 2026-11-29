/* AgentFleet page behaviour: fleet simulation, chart reveals, version tabs, copy buttons.
   Progressive enhancement: every control and panel works from the static page state;
   the simulation is a model of the platform, labelled as such in the page. */
(function () {
  'use strict';

  /* ---------- chart reveals ---------- */
  var charts = document.querySelectorAll('[data-chart]');
  if ('IntersectionObserver' in window) {
    var cio = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting) { e.target.classList.add('in'); cio.unobserve(e.target); }
      });
    }, { threshold: 0.25 });
    charts.forEach(function (c) { cio.observe(c); });
  } else {
    charts.forEach(function (c) { c.classList.add('in'); });
  }

  /* ---------- version tabs ---------- */
  var tabs = Array.prototype.slice.call(document.querySelectorAll('[data-tab]'));
  var panels = {};
  document.querySelectorAll('[data-panel]').forEach(function (p) { panels[p.getAttribute('data-panel')] = p; });
  function selectTab(key, focus) {
    tabs.forEach(function (t) {
      var on = t.getAttribute('data-tab') === key;
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      if (on && focus) t.focus();
    });
    Object.keys(panels).forEach(function (k) { panels[k].hidden = k !== key; });
  }
  if (tabs.length) {
    tabs.forEach(function (t, i) {
      t.addEventListener('click', function () { selectTab(t.getAttribute('data-tab'), false); });
      t.addEventListener('keydown', function (ev) {
        var j = null;
        if (ev.key === 'ArrowRight') j = (i + 1) % tabs.length;
        if (ev.key === 'ArrowLeft') j = (i - 1 + tabs.length) % tabs.length;
        if (j !== null) { ev.preventDefault(); selectTab(tabs[j].getAttribute('data-tab'), true); }
      });
    });
    selectTab('v1', false);
  }

  /* ---------- copy buttons ---------- */
  var note = document.getElementById('copyNote');
  document.querySelectorAll('.copy-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var text = btn.getAttribute('data-copy');
      function done() { if (note) note.textContent = 'copied: ' + text; btn.textContent = 'Copied'; setTimeout(function () { btn.textContent = 'Copy'; }, 1600); }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done, function () { fallback(); });
      } else { fallback(); }
      function fallback() {
        var ta = document.createElement('textarea');
        ta.value = text; document.body.appendChild(ta); ta.select();
        try { document.execCommand('copy'); done(); } catch (e) { if (note) note.textContent = 'copy failed, select the command text manually'; }
        document.body.removeChild(ta);
      }
    });
  });

  /* ---------- fleet simulation ---------- */
  var canvas = document.getElementById('simCanvas');
  if (!canvas || !canvas.getContext) return;
  var ctx = canvas.getContext('2d');
  var W = 640, H = 300;
  var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  var css = getComputedStyle(document.documentElement);
  var COL = {
    paper: css.getPropertyValue('--paper').trim() || '#F5F3EE',
    ash: css.getPropertyValue('--ash').trim() || '#9A978E',
    red: css.getPropertyValue('--red').trim() || '#FF3D2E',
    rule: css.getPropertyValue('--rule').trim() || '#2A2A2C',
    panel: css.getPropertyValue('--panel').trim() || '#141416'
  };

  var WORKERS = 6, RUN_CAP = 24, SOFT_CAP = 110, HARD_CAP = 240;
  var actors = [], tasks = 0, restarts = 0, traceCount = 0, chain = 0x811c9dc5;
  var halted = false, enforce = true, inView = true, spawnTimer = 0, feedTimer = 0;
  var packet = null; /* {t, blocked} injection animation */
  var exposedUntil = 0;

  var el = function (id) { return document.getElementById(id); };
  var cResident = el('cResident'), cSuspended = el('cSuspended'), cTasks = el('cTasks'),
      cRestarts = el('cRestarts'), cTrace = el('cTrace'), cHash = el('cHash'),
      feed = el('traceFeed'), banner = el('simBanner');

  function fnv(s) {
    var h = chain;
    for (var i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193); }
    chain = h >>> 0;
    return ('0000000' + chain.toString(16)).slice(-8);
  }
  function trace(text, bad) {
    traceCount++;
    var head = fnv(text + traceCount);
    if (feed) {
      var li = document.createElement('li');
      var b = document.createElement('b'); b.textContent = '#' + traceCount + ' ';
      li.appendChild(b);
      var span = document.createElement('span'); span.textContent = text + '  h:' + head;
      if (bad) span.className = 'bad';
      li.appendChild(span);
      feed.insertBefore(li, feed.firstChild);
      while (feed.children.length > 7) feed.removeChild(feed.lastChild);
    }
    updateCounters();
  }
  function counts() {
    var r = 0, s = 0;
    actors.forEach(function (a) { if (a.state === 'running') r++; else if (a.state === 'suspended') s++; });
    return { running: r, suspended: s };
  }
  function updateCounters() {
    var c = counts();
    if (cResident) cResident.textContent = actors.length;
    if (cSuspended) cSuspended.textContent = c.suspended;
    if (cTasks) cTasks.textContent = tasks;
    if (cRestarts) cRestarts.textContent = restarts;
    if (cTrace) cTrace.textContent = traceCount;
    if (cHash) cHash.textContent = ('0000000' + chain.toString(16)).slice(-8);
  }
  function slotPos(i) {
    var cols = 16, x = 28 + (i % cols) * 38, y = 30 + Math.floor(i / cols) * 34;
    return { x: x, y: y };
  }
  function addActor(state) {
    if (actors.length >= HARD_CAP) return null;
    var i = actors.length;
    var p = slotPos(i);
    var a = { x: p.x, y: p.y, hx: p.x, hy: p.y, state: state || 'suspended',
              phase: Math.random() * 6.28, taskT: 1 + Math.random() * 4, resumeT: Math.random() * 3, deadT: 0 };
    actors.push(a);
    return a;
  }
  function seed(n) { for (var i = 0; i < n; i++) { var a = addActor(i < RUN_CAP ? 'running' : 'suspended'); if (a) a.taskT = 0.5 + Math.random() * 4; } }

  function step(dt) {
    if (halted) return;
    var c = counts();
    actors.forEach(function (a) {
      if (a.state === 'running') {
        a.taskT -= dt;
        if (a.taskT <= 0) {
          tasks++;
          if (Math.random() < 0.4) { a.state = 'suspended'; a.resumeT = 1.5 + Math.random() * 4; }
          else a.taskT = 1 + Math.random() * 4;
          if (feedTimer <= 0) { trace('task complete, output evaluated and accepted'); feedTimer = 2.5; }
        }
      } else if (a.state === 'suspended') {
        a.resumeT -= dt;
        if (a.resumeT <= 0 && c.running < RUN_CAP) { a.state = 'running'; a.taskT = 1 + Math.random() * 4; c.running++; }
      } else if (a.state === 'dead') {
        a.deadT -= dt;
        if (a.deadT <= 0) { a.state = 'running'; a.taskT = 2; restarts++; trace('supervisor restarted actor from checkpoint, state intact'); }
      }
    });
    if (feedTimer > 0) feedTimer -= dt;
    spawnTimer -= dt;
    if (spawnTimer <= 0) { spawnTimer = 4; if (actors.length < SOFT_CAP) addActor('suspended'); }
    if (packet) { packet.t += dt * 1.4; if (packet.t >= 1) packet = null; }
  }

  function draw(now) {
    ctx.clearRect(0, 0, W, H);
    /* shared memory node */
    var mx = W / 2 - 52, my = 196;
    ctx.strokeStyle = COL.rule; ctx.lineWidth = 1.5;
    ctx.strokeRect(mx, my, 104, 30);
    ctx.fillStyle = COL.ash; ctx.font = '11px monospace'; ctx.textAlign = 'center';
    ctx.fillText('shared memory', W / 2, my + 19);
    /* workers */
    for (var w = 0; w < WORKERS; w++) {
      var wx = 28 + w * 102, wy = 252;
      ctx.strokeStyle = COL.paper; ctx.lineWidth = 1.5;
      ctx.strokeRect(wx, wy, 88, 30);
      ctx.fillStyle = COL.ash; ctx.font = '11px monospace';
      ctx.fillText('worker ' + (w + 1), wx + 44, wy + 19);
    }
    /* actors */
    var t = now / 1000;
    actors.forEach(function (a, i) {
      var bob = reduced ? 0 : Math.sin(t * 1.4 + a.phase) * 2.2;
      var x = a.hx, y = a.hy + bob;
      if (a.state === 'running') {
        ctx.beginPath(); ctx.arc(x, y, 8, 0, 6.29); ctx.fillStyle = COL.paper; ctx.fill();
        if (i % 4 === 0) { /* link to a worker */
          ctx.beginPath(); ctx.moveTo(x, y + 8); ctx.lineTo(28 + (i % WORKERS) * 102 + 44, 252);
          ctx.strokeStyle = COL.rule; ctx.lineWidth = 1; ctx.stroke();
        }
      } else if (a.state === 'suspended') {
        ctx.beginPath(); ctx.arc(x, y, 8, 0, 6.29); ctx.strokeStyle = COL.ash; ctx.lineWidth = 1.5; ctx.stroke();
        ctx.beginPath(); ctx.setLineDash([3, 3]); ctx.arc(x, y, 12, 0, 6.29); ctx.stroke(); ctx.setLineDash([]);
      } else if (a.state === 'dead') {
        ctx.strokeStyle = COL.red; ctx.lineWidth = 2.5;
        ctx.beginPath(); ctx.moveTo(x - 7, y - 7); ctx.lineTo(x + 7, y + 7); ctx.moveTo(x + 7, y - 7); ctx.lineTo(x - 7, y + 7); ctx.stroke();
      }
      if (exposedUntil > now && a.state === 'running') {
        ctx.beginPath(); ctx.arc(x, y, 13, 0, 6.29); ctx.strokeStyle = COL.red; ctx.lineWidth = 2; ctx.stroke();
      }
    });
    /* injection packet */
    if (packet) {
      var px = 20 + packet.t * (W / 2 - 20), py = 150 - Math.sin(packet.t * 3.14) * 26;
      ctx.beginPath(); ctx.arc(px, py, 6, 0, 6.29); ctx.fillStyle = COL.red; ctx.fill();
      if (packet.blocked && packet.t > 0.85) {
        ctx.strokeStyle = COL.red; ctx.lineWidth = 2;
        ctx.beginPath(); ctx.moveTo(W / 2 - 14, 128); ctx.lineTo(W / 2 + 14, 156); ctx.moveTo(W / 2 + 14, 128); ctx.lineTo(W / 2 - 14, 156); ctx.stroke();
      }
    }
    if (halted) {
      ctx.fillStyle = COL.red; ctx.font = 'bold 20px monospace'; ctx.textAlign = 'center';
      ctx.fillText('FLEET HALTED', W / 2, 160);
    }
    ctx.textAlign = 'left';
  }

  /* controls */
  function burst() {
    if (halted) return;
    var n = 0; for (var i = 0; i < 40; i++) { if (addActor('suspended')) n++; }
    trace('spawn burst: ' + n + ' actors admitted under policy gate');
    if (reduced) draw(0);
  }
  function kill() {
    if (halted) return;
    var running = actors.filter(function (a) { return a.state === 'running'; });
    if (!running.length) { trace('kill requested, no running actor to kill'); return; }
    var a = running[Math.floor(Math.random() * running.length)];
    a.state = 'dead'; a.deadT = reduced ? 0 : 0.9;
    trace('actor killed, heartbeat lost', true);
    if (reduced) { a.state = 'running'; restarts++; trace('supervisor restarted actor from checkpoint, state intact'); draw(0); }
  }
  function inject() {
    if (halted) return;
    packet = { t: 0, blocked: enforce };
    if (enforce) {
      trace('injected instruction blocked at the memory boundary, blast radius 0', true);
      showBanner('attack blocked: tainted content stays data, blast radius 0 with enforcement on');
    } else {
      var c = counts();
      exposedUntil = performance.now() + 1800;
      trace('enforcement off: injected instruction reached ' + c.running + ' running actors (the unprotected case)', true);
      showBanner('enforcement off: the injected instruction reached ' + c.running + ' running actors. This is the unprotected case the platform exists to close.');
    }
    if (reduced) { packet = null; draw(0); }
  }
  function showBanner(msg) { if (banner) { banner.textContent = msg; banner.classList.add('show'); } }
  function halt() {
    if (halted) return;
    halted = true;
    trace('kill switch: fleet halted, tokens and grants revoked', true);
    showBanner('fleet halted: every actor stopped, tokens and consent grants revoked. Counters frozen.');
    el('btnRestart').hidden = false; el('btnHalt').disabled = true;
    draw(performance.now());
  }
  function restart() {
    actors = []; tasks = 0; restarts = 0; traceCount = 0; chain = 0x811c9dc5; halted = false; packet = null;
    if (feed) feed.innerHTML = '';
    if (banner) banner.classList.remove('show');
    el('btnRestart').hidden = true; el('btnHalt').disabled = false;
    seed(48);
    trace('fleet restarted: 48 actors, 6 workers, policy gate armed');
    draw(performance.now());
  }

  el('btnSpawn').addEventListener('click', burst);
  el('btnKill').addEventListener('click', kill);
  el('btnInject').addEventListener('click', inject);
  el('btnHalt').addEventListener('click', halt);
  el('btnRestart').addEventListener('click', restart);
  el('chkEnforce').addEventListener('change', function (ev) {
    enforce = ev.target.checked;
    trace(enforce ? 'taint enforcement on' : 'taint enforcement off (unprotected case)');
  });

  if ('IntersectionObserver' in window) {
    new IntersectionObserver(function (entries) { inView = entries[0].isIntersecting; }, { threshold: 0.05 }).observe(canvas);
  }
  document.addEventListener('visibilitychange', function () { inView = !document.hidden; });

  seed(48);
  trace('fleet booted in browser: 48 actors, 6 workers, policy gate armed');
  updateCounters();

  if (reduced) { draw(0); return; }
  var last = performance.now(), acc = 0;
  function frame(now) {
    requestAnimationFrame(frame);
    if (!inView) { last = now; return; }
    var dt = Math.min(0.05, (now - last) / 1000); last = now;
    acc += dt;
    if (acc < 1 / 30) return; /* cap frame work at 30 fps */
    step(acc); acc = 0;
    draw(now);
    updateCounters();
  }
  requestAnimationFrame(frame);
})();

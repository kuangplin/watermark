// The repository plan is operator-authored Markdown, independent of Airflow's run history.
(() => {
  const panel = document.getElementById('work-plan');
  const toggle = document.getElementById('plan-toggle');
  const move = document.getElementById('plan-move');
  const status = document.getElementById('plan-status');
  const list = document.getElementById('plan-steps');
  const labels = {' ': 'Planned', '~': 'Working', '!': 'Blocked', 'x': 'Verified'};
  const storageKey = 'watermark.workPlan';
  let state = {open: false, x: 1, y: 0.12};
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (saved && Number.isFinite(saved.x) && Number.isFinite(saved.y)) state = saved;
  } catch { /* The panel also works with storage disabled. */ }

  function save() {
    try { localStorage.setItem(storageKey, JSON.stringify(state)); } catch { /* session only */ }
  }
  const clamp = n => Math.max(0, Math.min(1, n));
  function room() {
    return [Math.max(0, innerWidth - panel.offsetWidth - 16), Math.max(0, innerHeight - panel.offsetHeight - 16)];
  }
  function place() {
    panel.hidden = !state.open;
    toggle.setAttribute('aria-expanded', String(state.open));
    if (!state.open) return;
    const [w, h] = room();
    panel.style.left = (8 + clamp(state.x) * w) + 'px';
    panel.style.top = (8 + clamp(state.y) * h) + 'px';
  }
  function position(x, y) {
    const [w,h] = room();
    state.x = clamp((x - 8) / Math.max(1, w));
    state.y = clamp((y - 8) / Math.max(1, h));
    place();
  }
  function setOpen(open) {
    state.open = open;
    place(); save();
    (open ? move : toggle).focus();
  }
  toggle.onclick = () => setOpen(!state.open);
  document.getElementById('plan-close').onclick = () => setOpen(false);
  panel.onkeydown = e => { if (e.key === 'Escape') setOpen(false); };
  let drag;
  move.onpointerdown = e => {
    if (e.button !== 0) return;
    const rect = panel.getBoundingClientRect();
    drag = [e.clientX - rect.left, e.clientY - rect.top];
    move.setPointerCapture(e.pointerId);
  };
  move.onpointermove = e => { if (drag) position(e.clientX - drag[0], e.clientY - drag[1]); };
  move.onlostpointercapture = () => { drag = null; save(); };
  move.onkeydown = e => {
    const delta = {ArrowLeft:[-20,0],ArrowRight:[20,0],ArrowDown:[0,20],ArrowUp:[0,-20]}[e.key];
    if (delta) {
      e.preventDefault();
      position(panel.offsetLeft + delta[0], panel.offsetTop + delta[1]);
      save();
    }
  };
  let previous, reading = false;
  async function update() {
    if (reading) return;
    reading = true;
    try {
      const content = await getText('docs/PLAN.md');
      if (previous === content) return;
      const steps = [];
      let goal = 'Work plan';
      for (const line of content.split(/\r?\n/)) {
        const heading = /^# (.+)/.exec(line);
        const item = /^- \[([ x~!])\] (.+)$/.exec(line);
        if (heading) goal = heading[1];
        if (item) steps.push({state:item[1], title:item[2], detail:[]});
        else if (/^  \S/.test(line) && steps.length) steps[steps.length - 1].detail.push(line.trim());
      }
      const done = steps.filter(s => s.state === 'x').length;
      const progress = done + '/' + steps.length + ' verified';
      document.getElementById('plan-goal').textContent = goal;
      status.textContent = steps.length ? progress : 'No steps listed.';
      toggle.textContent = steps.length ? 'Work plan · ' + progress : 'Work plan';
      list.replaceChildren(...steps.map(step => {
        const li = document.createElement('li');
        li.dataset.state = step.state;
        const tag = document.createElement('b');
        tag.textContent = labels[step.state];
        li.append(tag, document.createTextNode(step.title));
        if (step.detail.length) {
          const note = document.createElement('small');
          note.textContent = step.detail.join(' ');
          li.append(note);
        }
        return li;
      }));
      previous = content;
      place();
    } catch {
      previous = undefined;
      status.textContent = 'Plan unavailable · retrying';
      toggle.textContent = 'Work plan · offline';
    } finally {
      reading = false;
    }
  }
  place();
  window.addEventListener('resize', place);
  new ResizeObserver(place).observe(panel);
  update();
  setInterval(() => { if (!document.hidden) update(); }, 4000);
})();

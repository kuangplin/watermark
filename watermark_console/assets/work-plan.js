// The repository plan is operator-authored Markdown, independent of Airflow's run history.
(() => {
  const panel = document.getElementById("work-plan");
  const toggle = document.getElementById("plan-toggle");
  const move = document.getElementById("plan-move");
  const status = document.getElementById("plan-status");
  const list = document.getElementById("plan-steps");
  const labels = {
    " ": "Planned",
    "~": "Working",
    "!": "Blocked",
    x: "Verified",
  };
  const storageKey = "watermark.workPlan";
  let state = { open: true, x: 1, y: 0.12 };
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (saved && Number.isFinite(saved.x) && Number.isFinite(saved.y))
      state = { ...saved, open: true };
  } catch {
    /* The panel also works with storage disabled. */
  }

  if (state.width > 0 && state.height > 0) {
    panel.style.width = state.width + "px";
    panel.style.height = state.height + "px";
  }
  function save() {
    try {
      localStorage.setItem(storageKey, JSON.stringify(state));
    } catch {
      /* session only */
    }
  }
  const clamp = (n) => Math.max(0, Math.min(1, n));
  function room() {
    return [
      Math.max(0, innerWidth - panel.offsetWidth - 16),
      Math.max(0, innerHeight - panel.offsetHeight - 16),
    ];
  }
  function place() {
    panel.hidden = !state.open;
    toggle.setAttribute("aria-expanded", String(state.open));
    if (!state.open) return;
    const [w, h] = room();
    panel.style.left = 8 + clamp(state.x) * w + "px";
    panel.style.top = 8 + clamp(state.y) * h + "px";
  }
  function position(x, y) {
    const [w, h] = room();
    state.x = clamp((x - 8) / Math.max(1, w));
    state.y = clamp((y - 8) / Math.max(1, h));
    place();
  }
  function setOpen(open) {
    state.open = open;
    place();
    save();
    (open ? move : toggle).focus();
  }
  toggle.onclick = () => setOpen(!state.open);
  document.getElementById("plan-close").onclick = () => setOpen(false);
  panel.onkeydown = (e) => {
    if (e.key !== "Escape") return;
    if (
      CSS.supports("selector(select:open)") &&
      panel.querySelector("select:open")
    )
      return;
    setOpen(false);
  };
  const resize = document.getElementById("plan-resize");
  let resizeOrigin;
  function sizePlan(origin, width, height) {
    state.width = Math.min(innerWidth - origin.left - 8, Math.max(240, width));
    state.height = Math.min(
      innerHeight - origin.top - 8,
      Math.max(128, height),
    );
    panel.style.width = state.width + "px";
    panel.style.height = state.height + "px";
    position(origin.left, origin.top);
  }
  resize.onpointerdown = (event) => {
    if (event.button !== 0) return;
    resizeOrigin = panel.getBoundingClientRect();
    resize.setPointerCapture(event.pointerId);
  };
  resize.onpointermove = (event) => {
    if (resizeOrigin)
      sizePlan(
        resizeOrigin,
        event.clientX - resizeOrigin.left + 6,
        event.clientY - resizeOrigin.top + 6,
      );
  };
  resize.onlostpointercapture = () => {
    resizeOrigin = null;
    save();
  };
  resize.onkeydown = (event) => {
    const delta = {
      ArrowLeft: [-16, 0],
      ArrowRight: [16, 0],
      ArrowUp: [0, -16],
      ArrowDown: [0, 16],
    }[event.key];
    if (!delta) return;
    event.preventDefault();
    const rect = panel.getBoundingClientRect();
    sizePlan(rect, rect.width + delta[0], rect.height + delta[1]);
    save();
  };
  let drag;
  move.onpointerdown = (e) => {
    if (e.button !== 0) return;
    const rect = panel.getBoundingClientRect();
    drag = [e.clientX - rect.left, e.clientY - rect.top];
    move.setPointerCapture(e.pointerId);
  };
  move.onpointermove = (e) => {
    if (drag) position(e.clientX - drag[0], e.clientY - drag[1]);
  };
  move.onlostpointercapture = () => {
    drag = null;
    save();
  };
  move.onkeydown = (e) => {
    const delta = {
      ArrowLeft: [-20, 0],
      ArrowRight: [20, 0],
      ArrowDown: [0, 20],
      ArrowUp: [0, -20],
    }[e.key];
    if (delta) {
      e.preventDefault();
      position(panel.offsetLeft + delta[0], panel.offsetTop + delta[1]);
      save();
    }
  };
  const choice = document.getElementById("plan-choice");
  const fileLink = document.getElementById("plan-file");
  const goalLabel = document.getElementById("plan-goal");
  let previous,
    request = 0,
    optionsKey;
  function selectPlan(name) {
    const url = new URL(location.href);
    if (name) url.searchParams.set("plan", name);
    else url.searchParams.delete("plan");
    history.replaceState(null, "", url);
  }
  function clear(message) {
    previous = undefined;
    goalLabel.textContent = "Work plan";
    status.textContent = message;
    toggle.textContent = "Work plan";
    list.replaceChildren();
    fileLink.hidden = true;
    fileLink.removeAttribute("href");
    place();
  }
  choice.onchange = () => {
    selectPlan(choice.value);
    clear("Loading…");
    update();
  };
  async function update() {
    const seq = ++request;
    try {
      const response = await fetch("/api/tree?path=docs/plans", {
        cache: "no-store",
      });
      if (!response.ok) throw Error("Plan directory unavailable");
      const entries = await response.json();
      if (seq !== request) return;
      const names = entries
        .filter(
          (entry) =>
            !entry.folder &&
            /^docs\/plans\/[a-z0-9][a-z0-9-]*\.md$/.test(entry.path),
        )
        .map((entry) => entry.path.split("/").pop().slice(0, -3));
      const key = JSON.stringify(names);
      if (key !== optionsKey) {
        if (names.length) {
          state.open = true;
          place();
        }
        choice.replaceChildren(
          new Option("Choose a work plan", ""),
          ...names.map((name) => new Option(name, name)),
        );
        optionsKey = key;
      }
      let selected = new URL(location.href).searchParams.get("plan");
      if (!names.includes(selected) && names.length === 1) {
        if (selected) selectPlan(null);
        selected = names[0];
      }
      const exists = names.includes(selected);
      choice.hidden = !names.length || (exists && names.length === 1);
      choice.value = exists ? selected : "";
      if (!exists) {
        clear(
          selected
            ? "This plan is closed or unavailable."
            : names.length
              ? "Choose a task to view its steps."
              : "No active work plan.",
        );
        return;
      }
      const path = "docs/plans/" + selected + ".md";
      const content = await getText(path);
      if (seq !== request) return;
      const current = selected + ":" + content;
      if (previous === current) return;
      const sourceUrl = new URL(location.href);
      sourceUrl.searchParams.set("file", path);
      sourceUrl.searchParams.set("plan", selected);
      fileLink.href = sourceUrl.href;
      fileLink.hidden = false;
      const steps = [];
      let goal = "Work plan";
      for (const line of content.split(/\r?\n/)) {
        const heading = /^# (.+)/.exec(line);
        const item = /^- \[([ x~!])\] (.+)$/.exec(line);
        if (heading) goal = heading[1];
        if (item) steps.push({ state: item[1], title: item[2], detail: [] });
        else if (/^  \S/.test(line) && steps.length)
          steps[steps.length - 1].detail.push(line.trim());
      }
      const done = steps.filter((s) => s.state === "x").length;
      const progress = done + "/" + steps.length + " verified";
      document.getElementById("plan-goal").textContent = goal;
      status.textContent = steps.length ? progress : "No steps listed.";
      toggle.textContent = steps.length
        ? "Work plan · " + progress
        : "Work plan";
      list.replaceChildren(
        ...steps.map((step) => {
          const li = document.createElement("li");
          li.dataset.state = step.state;
          const tag = document.createElement("b");
          tag.textContent = labels[step.state];
          const title = document.createElement("span");
          title.textContent = step.title;
          li.append(tag, title);
          if (step.detail.length) {
            const note = document.createElement("small");
            note.textContent = step.detail.join(" ");
            li.append(note);
          }
          return li;
        }),
      );
      previous = current;
      place();
    } catch {
      if (seq !== request) return;
      clear("Plan unavailable · retrying");
      toggle.textContent = "Work plan · offline";
    }
  }
  const loadedRevision = document.querySelector(
    'meta[name="watermark-viewer-revision"]',
  ).content;
  let refreshing = false;
  async function sync() {
    if (document.hidden || refreshing) return;
    refreshing = true;
    try {
      const response = await fetch("/api/viewer-revision", {
        cache: "no-store",
      });
      if (response.ok && (await response.json()) !== loadedRevision) {
        location.reload();
        return;
      }
    } catch {
      /* Keep the current page during a viewer restart. */
    } finally {
      refreshing = false;
    }
    await update();
  }
  place();
  window.addEventListener("resize", place);
  new ResizeObserver(place).observe(panel);
  update();
  document.addEventListener("visibilitychange", sync);
  setInterval(sync, 4000);
})();

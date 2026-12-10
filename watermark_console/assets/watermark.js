/* Read-only observation panes. Each refresh opens short-lived database connections. */
(() => {
  const byId = id => document.getElementById(id);
  const initial = new URLSearchParams(location.search);
  let table = initial.get('table') || '', offset = 0, run = initial.get('run') || '', build = '', pending = false, generation = 0;
  const signatures = new Map();

  async function query(endpoint, params = {}) {
    const response = await fetch('/api/' + endpoint + '?' + new URLSearchParams(params), {cache: 'no-store'});
    const data = await response.json();
    if (!response.ok) throw Error(data.error || 'Unable to read local data');
    return data;
  }

  function changed(key, value) {
    const signature = JSON.stringify(value);
    if (signatures.get(key) === signature) return false;
    signatures.set(key, signature);
    return true;
  }

  function dropdown(id, choices, value) {
    const select = byId(id);
    if (changed(id, choices)) select.replaceChildren(...choices.map(([key, title]) => new Option(title, key)));
    if (select.value !== value) select.value = value;
  }

  function entry(time, title, detail, style = '') {
    const row = document.createElement('div');
    row.className = 'entry ' + style;
    if (time) {
      const when = document.createElement('time');
      when.textContent = new Date(time).toLocaleTimeString();
      when.title = time;
      row.append(when);
    }
    const action = document.createElement('span'); action.className = 'action'; action.textContent = title; row.append(action);
    if (detail) {
      const more = document.createElement('small');
      more.textContent = detail;
      row.append(more);
    }
    return row;
  }

  function renderDatabase(data) {
    table = data.table || '';
    byId('db-name').textContent = data.database;
    const picker = byId('table-picker');
    if (!picker.open && changed('table-options', [data.tables, table])) {
      byId('table-choice').textContent = table || 'Choose table';
      byId('table-list').replaceChildren(...data.tables.map(name => {
        const option = document.createElement('button');
        option.type = 'button';
        option.textContent = name;
        if (name === table) option.setAttribute('aria-current', 'true');
        option.onclick = () => {
          table = name;
          offset = 0;
          picker.open = false;
          byId('table-choice').textContent = name;
          byId('table-choice').focus();
          refresh(true);
        };
        return option;
      }));
    }
    byId('previous').disabled = offset === 0;
    byId('next').disabled = !data.more;
    byId('range').textContent = data.rows.length ? (offset + 1) + '–' + (offset + data.rows.length) : '';
    if (!changed('data', data)) return;
    const pane = byId('data');
    if (!table) { pane.textContent = data.message; return; }
    const grid = document.createElement('table');
    grid.setAttribute('aria-label', table);
    const header = grid.createTHead().insertRow();
    for (const name of data.columns) {
      const th = document.createElement('th'); th.textContent = name; header.append(th);
    }
    const body = grid.createTBody();
    for (const values of data.rows) {
      const row = body.insertRow();
      for (const value of values) {
        const cell = row.insertCell();
        cell.textContent = value === null ? 'NULL' : String(value);
        cell.title = cell.textContent;
      }
    }
    pane.replaceChildren(grid);
    if (!data.rows.length) pane.append('No rows.');
  }

  function renderEvent(e) {
    const names = {plan:'Validate model dependencies', land:'Retain source payload', raw:'Append typed raw rows',
      trusted:'Build trusted facts', refined:'Build refined output', publish:'Publish analytical rows'};
    const stage = names[e.stage] || e.stage;
    const titles = {started:'Delivery received', stage_started:stage + ' · started',
      stage_completed:stage + ' · completed', stage_failed:stage + ' · failed',
      finished:'Delivery finished', failed:'Delivery failed'};
    const hidden = new Set(['run','stage','at','event','model_revision','pipeline','job','attempt','database']);
    const details = Object.entries(e).filter(([k,v]) => !hidden.has(k) && v !== null)
      .map(([k,v]) => k.replaceAll('_',' ') + ' ' + v).join(' · ');
    return entry(e.at, titles[e.event] || e.event, details,
      e.event.includes('failed') ? 'error' : e.event === 'finished' ? 'success' : '');
  }

  function renderDeliveries(data) {
    const choices = [['','Follow latest delivery'], ...data.runs.map(r => [r.run,
      (r.pipeline || 'Pipeline') + ' · ' + r.source + ' · ' + new Date(r.started).toLocaleString()])];
    dropdown('runs', choices, run);
    const active = data.runs.find(r => r.run === data.run);
    byId('log-state').textContent = active ? active.publication : '';
    byId('log-state').dataset.state = active ? active.publication : '';
    const pane = byId('activity');
    if (!changed('activity', ['deliveries',data])) return;
    if (!data.events.length) { pane.textContent = 'No recorded delivery events.'; return; }
    pane.replaceChildren(...data.events.slice().reverse().map(renderEvent));
  }

  function renderBuilds(items) {
    dropdown('runs', [['','Follow latest job'], ...items.map(j => [j.id,(j.pipeline || 'Pipeline') + ' · ' +
      j.status + ' · ' + j.id.slice(0,8)])], build);
    const job = build ? items.find(j => j.id === build) : items[0];
    byId('log-state').textContent = job ? job.status : '';
    byId('log-state').dataset.state = job ? job.status : '';
    if (!changed('activity', ['builds',job])) return;
    const pane = byId('activity');
    if (!job) { pane.textContent = 'No build jobs recorded for this workspace.'; return; }
    const rows = [];
    if (job.installed) rows.push(entry(null, 'Accepted SQL installed', job.pipeline, 'success'));
    if (job.detail) rows.push(entry(null, job.status, job.detail));
    for (const receipt of job.receipts.slice().reverse()) {
      rows.push(entry(null, 'Verification attempt ' + receipt.attempt + (receipt.passed ? ' passed' : ' failed'),
        receipt.passed ? receipt.checks.join(' · ') : [receipt.failed,...receipt.missing].join(' · '),
        receipt.passed ? 'success' : 'error'));
    }
    rows.push(entry(null, 'Controller job', job.attempts + ' coding turn(s) · ' + job.id));
    pane.replaceChildren(...rows);
  }

  const expand = byId('airflow-expand');
  const runList = byId('dag-runs');
  let selectedRun = null;

  function showAirflow(expanded, url) {
    const frame = byId('airflow-frame');
    const view = byId('airflow-view');
    const native = !expand.disabled && (expanded || view.value === 'native');
    view.hidden = expanded;
    if (native && (url || !frame.hasAttribute('src'))) {
      frame.src = url || byId('airflow-link').href;
    }
    document.querySelector('main').classList.toggle('airflow-expanded', expanded);
    byId('airflow-viewport').hidden = !native;
    runList.hidden = native;
    expand.setAttribute('aria-expanded', String(expanded));
    expand.textContent = expanded ? 'Restore panes' : 'Expand';
  }

  function renderAirflow(data) {
    const link = byId('airflow-link');
    expand.disabled = !data.ready;
    if (!data.ready) byId('airflow-frame').removeAttribute('src');
    link.hidden = !data.url;
    if (data.url) link.href = data.url + '/dags/pipeline_delivery/runs';
    byId('airflow-view').disabled = !data.ready;
    showAirflow(expand.getAttribute('aria-expanded') === 'true');
    if (!changed('dag-runs', data)) return;
    if (data.url && !data.ready) {
      runList.textContent = 'Waiting for the Airflow web server…';
      return;
    }
    if (!data.url || !data.runs.length) {
      runList.textContent = data.url ? 'Waiting for the first scheduled run…' : 'Start Watermark with ./watermark up.';
      return;
    }
    if (selectedRun === null) selectedRun = data.runs[0].run_id;
    runList.replaceChildren(...data.runs.map(r => {
      const details = document.createElement('details');
      details.className = 'scheduler-run';
      details.open = r.run_id === selectedRun;
      const summary = document.createElement('summary');
      const timestamp = r.start_date && new Date(r.start_date.replace(' ', 'T') + 'Z');
      summary.textContent = [r.dag_id, r.run_type, timestamp && timestamp.toLocaleString(), r.state]
        .filter(Boolean).join(' · ');
      details.ontoggle = () => {
        if (details.open) selectedRun = r.run_id;
        else if (selectedRun === r.run_id) selectedRun = '';
      };
      details.name = 'scheduler-run';
      details.append(summary);
      if (r.task_id) {
        const task = document.createElement('div');
        task.className = 'scheduler-task';
        const label = document.createElement('strong');
        label.textContent = r.task_id;
        const status = document.createElement('span');
        status.textContent = [r.task_state || 'Pending', 'Attempt ' + r.try_number].join(' · ');
        const logs = document.createElement('button');
        logs.type = 'button';
        logs.textContent = 'View task logs';
        logs.onclick = () => showAirflow(true, data.url + '/dags/' + encodeURIComponent(r.dag_id)
          + '/runs/' + encodeURIComponent(r.run_id) + '/tasks/' + encodeURIComponent(r.task_id));
        task.append(label, status, logs);
        details.append(task);
      }
      return details;
    }));
  }

  async function refresh(force = false) {
    if (pending && !force) return;
    const ticket = ++generation;
    pending = true;
    const delivery = byId('route').value === 'deliveries';
    byId('run-label').textContent = delivery ? 'Delivery' : 'Job';
    async function update(endpoint, params, render, pane) {
      try {
        const result = await query(endpoint, params);
        if (ticket === generation) render(result);
      } catch (err) {
        if (ticket === generation) {
          if (pane === 'dag-runs') renderAirflow({url: null, ready: false, runs: []});
          signatures.delete(pane);
          byId(pane).textContent = err.message + ' · Retrying on refresh.';
        }
      }
    }
    await Promise.all([
      update('database', {table,offset}, renderDatabase, 'data'),
      update('airflow', {}, renderAirflow, 'dag-runs'),
      delivery ? update('deliveries', {run}, renderDeliveries, 'activity') :
        update('builds', {}, renderBuilds, 'activity')
    ]);
    if (ticket === generation) {
      pending = false;
      byId('sync-status').textContent = 'Polled ' + new Date().toLocaleTimeString();
    }
  }

  byId('refresh').onclick = () => { entries.clear(); start(); refresh(true); };
  const picker = byId('table-picker');
  document.addEventListener('pointerdown', e => {
    if (picker.open && !picker.contains(e.target)) picker.open = false;
  });
  picker.onkeydown = e => {
    if (e.key === 'Escape') {
      picker.open = false;
      byId('table-choice').focus();
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      picker.open = true;
      const options = Array.from(byId('table-list').children);
      const current = options.indexOf(document.activeElement);
      const next = current < 0 ? (e.key === 'ArrowDown' ? 0 : options.length - 1)
        : (current + (e.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length;
      options[next]?.focus();
    }
  };
  picker.addEventListener('focusout', e => {
    if (e.relatedTarget && !picker.contains(e.relatedTarget)) picker.open = false;
  });
  byId('previous').onclick = () => { offset = Math.max(0,offset - 40); refresh(true); };
  byId('next').onclick = () => { offset += 40; refresh(true); };
  byId('airflow-view').onchange = () => showAirflow(false);
  expand.onclick = () => showAirflow(expand.getAttribute('aria-expanded') !== 'true');
  byId('route').onchange = () => refresh(true);
  byId('runs').onchange = e => {
    if (byId('route').value === 'deliveries') run = e.target.value; else build = e.target.value;
    refresh(true);
  };
  const repository = byId('repository');
  const divider = byId('tree-divider');
  const toggle = byId('tree-toggle');
  const savedWidth = Number(localStorage.getItem('watermark.treeWidth'));
  if (savedWidth > 0) repository.style.setProperty('--tree-width', savedWidth + 'px');

  function setTreeOpen(open) {
    repository.classList.toggle('tree-closed', !open);
    toggle.setAttribute('aria-expanded', String(open));
    toggle.textContent = open ? 'Hide files' : 'Show files';
  }
  setTreeOpen(localStorage.getItem('watermark.treeClosed') !== 'true');
  toggle.onclick = () => {
    const open = repository.classList.contains('tree-closed');
    setTreeOpen(open);
    localStorage.setItem('watermark.treeClosed', String(!open));
  };
  function resizeTree(width) {
    const maximum = Math.floor(repository.clientWidth * 0.65);
    const size = Math.min(maximum, Math.max(100, Math.round(width)));
    repository.style.setProperty('--tree-width', size + 'px');
    return size;
  }
  new ResizeObserver(() => {
    divider.setAttribute('aria-valuemin', '100');
    divider.setAttribute('aria-valuemax', String(Math.floor(repository.clientWidth * 0.65)));
    divider.setAttribute('aria-valuenow', String(byId('project-tree').offsetWidth));
  }).observe(byId('project-tree'));
  divider.onpointerdown = e => {
    if (e.button !== 0) return;
    divider.setPointerCapture(e.pointerId);
    divider.classList.add('dragging');
  };
  divider.onpointermove = e => {
    if (divider.hasPointerCapture(e.pointerId)) resizeTree(e.clientX - repository.getBoundingClientRect().left);
  };
  divider.onlostpointercapture = () => {
    divider.classList.remove('dragging');
    localStorage.setItem('watermark.treeWidth', String(byId('project-tree').offsetWidth));
  };
  divider.onkeydown = e => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
    e.preventDefault();
    const current = byId('project-tree').offsetWidth;
    const width = {Home: 100, End: repository.clientWidth, ArrowLeft: current - 16, ArrowRight: current + 16}[e.key];
    localStorage.setItem('watermark.treeWidth', String(resizeTree(width)));
  };
  refresh();
  setInterval(() => { if (!document.hidden) refresh(); }, 4000);
})();

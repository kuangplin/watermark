/* Read-only observation panes. Each refresh opens short-lived database connections. */
(() => {
  const byId = id => document.getElementById(id);
  const initial = new URLSearchParams(location.search);
  let table = initial.get('table') || '', offset = 0, run = initial.get('run') || '', build = '', pending = false, generation = 0;
  let airflowOrigin = '', selectedDag = null;
  const signatures = new Map();

  function pinDelivery(value) {
    run = value;
    const url = new URL(location.href);
    if (value) url.searchParams.set('run', value);
    else url.searchParams.delete('run');
    history.replaceState(null, '', url);
  }

  function followDag(dag_id, run_id) {
    if (selectedDag?.dag_id === dag_id && selectedDag?.dag_run_id === run_id) return;
    selectedDag = {dag_id, dag_run_id: run_id};
    byId('route').value = 'deliveries';
    pinDelivery('');
    refresh(true);
  }

  window.addEventListener('message', event => {
    if (event.source !== byId('airflow-frame').contentWindow || event.origin !== airflowOrigin) return;
    const message = event.data;
    if (message?.type === 'watermark.airflow.run' && typeof message.dag_id === 'string'
        && typeof message.run_id === 'string' && message.dag_id && message.run_id) {
      followDag(message.dag_id, message.run_id);
    }
  });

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

  function taskLogsUrl(base, ref) {
    const parts = [ref.dag_id, ref.run_id, ref.task_id].map(encodeURIComponent);
    const path = '/dags/' + parts[0] + '/runs/' + parts[1] + '/tasks/' + parts[2] + '/logs';
    const url = new URL(path, base);
    if (ref.try_number > 0) url.searchParams.set('try_number', ref.try_number);
    return url.href;
  }

  function stageTimeline(groups, active, opened) {
    const statusText = {pending:'Pending', unfinished:'No completion recorded', failed:'Failed', completed:'Passed'};
    const items = [];
    for (const group of groups) {
      const row = document.createElement('details');
      row.className = 'stage-row';
      row.dataset.key = active.run + ':' + group.stage;
      row.open = opened.has(row.dataset.key);
      const header = document.createElement('summary');
      const name = document.createElement('strong');
      name.textContent = group.stage;
      const state = document.createElement('span');
      state.dataset.status = group.status;
      state.textContent = statusText[group.status] || group.status;
      if (group.attempts.length > 1) state.textContent += ' · ' + group.attempts.length + ' attempts';
      header.append(name, state);
      row.append(header);
      for (const [index, attempt] of group.attempts.entries()) {
        const evidence = {...attempt.metrics, ...attempt.failure};
        const detail = Object.entries(evidence).filter(([,v]) => v != null)
          .map(([k,v]) => k.replaceAll('_',' ') + ': ' + (typeof v === 'object' ? JSON.stringify(v) : v)).join(' · ');
        const number = attempt.airflow?.try_number || attempt.attempt || index + 1;
        const card = entry(attempt.started, 'Attempt ' + number + ' · ' + (statusText[attempt.status] || attempt.status),
          detail, attempt.status === 'failed' ? 'error' : '');
        if (attempt.airflow && airflowOrigin) {
          const link = document.createElement('a');
          link.textContent = 'Task log';
          link.href = taskLogsUrl(airflowOrigin, attempt.airflow);
          link.onclick = event => {
            if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            showAirflow(true, link.href);
          };
          card.append(link);
        }
        row.append(card);
      }
      items.push(row);
    }
    return items;
  }

  function renderDeliveries(data) {
    if (selectedDag && data.run && run !== data.run) pinDelivery(data.run);
    const placeholder = selectedDag && !data.run ? 'Selected Airflow run' : 'Follow latest delivery';
    const choices = [['',placeholder], ...data.runs.map(r => [r.run,
      (r.pipeline || 'Pipeline') + ' · ' + r.source + ' · ' + new Date(r.started).toLocaleString()])];
    dropdown('runs', choices, run);
    const active = data.runs.find(r => r.run === data.run);
    byId('log-state').textContent = active ? active.publication : '';
    byId('log-state').dataset.state = active ? active.publication : '';
    const pane = byId('activity');
    if (!changed('activity', ['deliveries',data,airflowOrigin,selectedDag])) return;
    if (selectedDag && !data.run) {
      pane.textContent = 'No delivery recorded for this Airflow run yet.';
      return;
    }
    if (!data.events.length) { pane.textContent = 'No recorded delivery events.'; return; }
    if (data.timeline?.length && active) {
      const opened = new Set(Array.from(pane.querySelectorAll('details[open]'), el => el.dataset.key));
      const raw = document.createElement('details');
      raw.className = 'event-stream';
      raw.dataset.key = active.run + ':events';
      raw.open = opened.has(raw.dataset.key);
      const label = document.createElement('summary');
      label.textContent = 'All events · ' + data.events.length;
      raw.append(label, ...data.events.slice().reverse().map(renderEvent));
      pane.replaceChildren(...stageTimeline(data.timeline, active, opened), raw);
    } else {
      pane.replaceChildren(...data.events.slice().reverse().map(renderEvent));
    }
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
    if (data.url) { airflowOrigin = new URL(data.url).origin; link.href = data.url + '/dags'; }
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
    if (selectedRun === null) selectedRun = [data.runs[0].dag_id, data.runs[0].run_id].join('/');
    runList.replaceChildren(...data.runs.map(r => {
      const details = document.createElement('details');
      details.className = 'scheduler-run';
      const key = [r.dag_id, r.run_id].join('/');
      details.open = key === selectedRun;
      const summary = document.createElement('summary');
      const timestamp = r.start_date && new Date(r.start_date.replace(' ', 'T') + 'Z');
      summary.textContent = [r.dag_id, r.run_type, timestamp && timestamp.toLocaleString(), r.state]
        .filter(Boolean).join(' · ');
      summary.onclick = () => followDag(r.dag_id, r.run_id);
      details.ontoggle = () => {
        if (details.open) selectedRun = key;
        else if (selectedRun === key) selectedRun = '';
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
        logs.onclick = () => {
          followDag(r.dag_id, r.run_id);
          showAirflow(true, taskLogsUrl(data.url, r));
        };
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
      delivery ? update('deliveries', run ? {run} : selectedDag || {}, renderDeliveries, 'activity') :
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
  byId('route').onchange = () => { selectedDag = null; refresh(true); };
  byId('runs').onchange = e => {
    if (byId('route').value === 'deliveries') { selectedDag = null; pinDelivery(e.target.value); }
    else build = e.target.value;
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

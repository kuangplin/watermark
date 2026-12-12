/* Read-only observation panes. Each refresh opens short-lived database connections. */
(() => {
  const initial = new URLSearchParams(location.search);
  let table = initial.get("table") || "",
    offset = 0,
    run = initial.get("run") || "",
    build = "",
    slaCursors = [""],
    slaNext = "",
    pending = false,
    generation = 0;
  let airflowOrigin = "",
    selectedDag = null;
  const signatures = new Map();
  let source = initial.get("input") || "",
    sourceTable = initial.get("inputTable") || "";

  function pinDelivery(value) {
    run = value;
    updateLocation({ run: value || null });
  }

  function followDag(dag_id, run_id) {
    if (selectedDag?.dag_id === dag_id && selectedDag?.dag_run_id === run_id)
      return;
    selectedDag = { dag_id, dag_run_id: run_id };
    byId("route").value = "deliveries";
    pinDelivery("");
    refresh(true);
  }

  window.addEventListener("message", (event) => {
    if (
      event.source !== byId("airflow-frame").contentWindow ||
      event.origin !== airflowOrigin
    )
      return;
    const message = event.data;
    if (
      message?.type === "watermark.airflow.run" &&
      typeof message.dag_id === "string" &&
      typeof message.run_id === "string" &&
      message.dag_id &&
      message.run_id
    ) {
      followDag(message.dag_id, message.run_id);
    }
  });

  async function query(endpoint, params = {}) {
    const response = await fetch(
      "/api/" + endpoint + "?" + new URLSearchParams(params),
      { cache: "no-store" },
    );
    const data = await response.json();
    if (!response.ok) throw Error(data.error || "Unable to read local data");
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
    if (changed(id, choices))
      select.replaceChildren(
        ...choices.map(([key, title]) => new Option(title, key)),
      );
    if (select.value !== value) select.value = value;
  }

  function entry(time, title, detail, style = "") {
    const row = createNode("div", "", "entry " + style);
    if (time) {
      const when = createNode("time", new Date(time).toLocaleTimeString());
      when.title = time;
      row.append(when);
    }
    row.append(createNode("span", title, "action"));
    if (detail) row.append(createNode("small", detail));
    return row;
  }

  function renderDatabase(data) {
    table = data.table || "";
    byId("db-name").textContent = data.database;
    inspectorOptions(
      "table-choice",
      data.tables.map((name) => [name, name]),
      table,
      (value) => {
        table = value;
        offset = 0;
        refresh(true);
      },
    );
    byId("previous").disabled = offset === 0;
    byId("next").disabled = !data.more;
    byId("range").textContent = data.rows.length
      ? offset + 1 + "–" + (offset + data.rows.length)
      : "";
    if (!changed("data", data)) return;
    const pane = byId("data");
    if (!table) {
      pane.textContent = data.message;
      return;
    }
    renderRows(pane, data, table);
  }

  function renderRows(pane, data, label) {
    const grid = createNode("table");
    grid.setAttribute("aria-label", label);
    const header = grid.createTHead().insertRow();
    for (const name of data.columns) {
      header.append(createNode("th", name));
    }
    const body = grid.createTBody();
    for (const values of data.rows) {
      const row = body.insertRow();
      for (const value of values) {
        const cell = row.insertCell();
        cell.textContent = value === null ? "NULL" : String(value);
        cell.title = cell.textContent;
      }
    }
    pane.replaceChildren(grid);
    if (!data.rows.length) pane.append("No rows.");
  }

  function renderInputs(data) {
    source = data.source;
    sourceTable = data.table || "";
    inspectorOptions("input-source", data.sources, source, (value) =>
      selectInput(value, ""),
    );
    inspectorOptions(
      "input-table",
      data.tables.map((name) => [name, name]),
      sourceTable,
      (value) => selectInput(source, value),
    );
    byId("input-table").hidden = !data.tables.length;
    byId("input-origin").textContent = data.origin || "";
    if (!changed("input-data", data)) return;
    const pane = byId("input-data");
    if (data.message) {
      pane.textContent = data.message;
      return;
    }
    renderRows(pane, data, sourceTable || "Source records");
    if (data.more) {
      const limit = createNode("small", "", "preview-limit");
      limit.textContent = "Bounded preview · additional data omitted";
      pane.append(limit);
    }
  }

  function selectInput(nextSource, nextTable) {
    source = nextSource;
    sourceTable = nextTable;
    updateLocation({ input: source, inputTable: sourceTable || null });
    refresh(true);
  }

  function inspectorOptions(id, choices, selected, choose) {
    const button = byId(id),
      menu = byId(id + "-menu");
    if (
      menu.matches(":popover-open") ||
      !changed(id + "-choices", [choices, selected])
    )
      return;
    button.textContent =
      choices.find(([key]) => key === selected)?.[1] || button.ariaLabel;
    button.title = button.textContent;
    button.disabled = !choices.length;
    menu.replaceChildren(
      ...choices.map(([key, label]) => {
        const option = createNode("button", label);
        if (key === selected) option.setAttribute("aria-current", "true");
        option.onclick = () => {
          menu.hidePopover();
          button.focus();
          choose(key);
        };
        return option;
      }),
    );
    function position() {
      const rect = button.getBoundingClientRect();
      const below = innerHeight - rect.bottom - 8;
      const above = rect.top - 8;
      const upwards = below < 180 && above > below;
      Object.assign(menu.style, {
        minWidth: rect.width + "px",
        left: "0px",
        top: "auto",
        bottom: "auto",
        maxHeight: Math.min(260, upwards ? above : below) + "px",
        [upwards ? "bottom" : "top"]:
          (upwards ? innerHeight - rect.top + 2 : rect.bottom + 2) + "px",
      });
      menu.style.left =
        Math.max(4, Math.min(rect.left, innerWidth - menu.offsetWidth - 4)) +
        "px";
    }
    menu.ontoggle = () => {
      if (menu.matches(":popover-open")) {
        position();
        (menu.querySelector("[aria-current]") || menu.firstElementChild)?.focus(
          { preventScroll: true },
        );
      }
    };
    menu.onkeydown = (event) => {
      const options = Array.from(menu.children);
      const current = options.indexOf(document.activeElement);
      const index = {
        ArrowDown: current + 1,
        ArrowUp: current - 1,
        Home: 0,
        End: options.length - 1,
      }[event.key];
      if (index === undefined) return;
      event.preventDefault();
      options[Math.max(0, Math.min(index, options.length - 1))]?.focus();
    };
  }

  const inspectorDivider = byId("inspector-divider"),
    inspectors = byId("inspectors");
  function resizeInspectors(percent) {
    const size = Math.round(Math.max(25, Math.min(75, percent)));
    inspectors.style.setProperty("--source-share", size + "%");
    inspectorDivider.setAttribute("aria-valuenow", size);
  }
  inspectorDivider.onpointerdown = (event) => {
    inspectorDivider.setPointerCapture(event.pointerId);
  };
  inspectorDivider.onpointermove = (event) => {
    if (!inspectorDivider.hasPointerCapture(event.pointerId)) return;
    const bounds = inspectors.getBoundingClientRect();
    resizeInspectors((100 * (event.clientY - bounds.top)) / bounds.height);
  };
  inspectorDivider.onkeydown = (event) => {
    if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const value = Number(inspectorDivider.getAttribute("aria-valuenow"));
    resizeInspectors(
      { ArrowUp: value - 5, ArrowDown: value + 5, Home: 25, End: 75 }[
        event.key
      ],
    );
  };

  function renderEvent(e) {
    const names = {
      plan: "Validate model dependencies",
      land: "Retain source payload",
      raw: "Append typed raw rows",
      trusted: "Build trusted facts",
      refined: "Build refined output",
      publish: "Publish analytical rows",
    };
    const stage = names[e.stage] || e.stage;
    const titles = {
      started: "Delivery received",
      stage_started: stage + " · started",
      stage_completed: stage + " · completed",
      stage_failed: stage + " · failed",
      finished: "Delivery finished",
      failed: "Delivery failed",
    };
    const hidden = new Set([
      "run",
      "stage",
      "at",
      "event",
      "model_revision",
      "pipeline",
      "job",
      "attempt",
      "database",
    ]);
    const details = Object.entries(e)
      .filter(([k, v]) => !hidden.has(k) && v !== null)
      .map(([k, v]) => k.replaceAll("_", " ") + " " + v)
      .join(" · ");
    return entry(
      e.at,
      titles[e.event] || e.event,
      details,
      e.event.includes("failed")
        ? "error"
        : e.event === "finished"
          ? "success"
          : "",
    );
  }

  function taskLogsUrl(base, ref) {
    const [dag, run, task] = [ref.dag_id, ref.run_id, ref.task_id].map(
      encodeURIComponent,
    );
    const url = new URL(`/dags/${dag}/runs/${run}/tasks/${task}/logs`, base);
    if (ref.try_number > 0) url.searchParams.set("try_number", ref.try_number);
    return url.href;
  }

  function formatLogRecord(line) {
    let record;
    try {
      record = JSON.parse(line);
    } catch {
      /* Some task output is plain text. */
    }
    const row = createNode("details", "", "log-record");
    const summary = createNode("summary");
    const time = createNode("time");
    const stamp = new Date(record?.timestamp);
    time.textContent = Number.isNaN(stamp.getTime())
      ? "—"
      : stamp.toLocaleTimeString();
    const level = createNode(
      "b",
      String(record?.level || "text").toUpperCase(),
    );
    level.dataset.level = level.textContent;
    const message = createNode("span");
    message.textContent = String(record?.event ?? line)
      .replace(/^::group::/, "")
      .replace(/^::endgroup::$/, "End group");
    summary.append(time, level, message);
    const source = createNode("pre");
    const json = JSON.stringify(record, null, 2);
    if (json === undefined) source.textContent = line;
    else {
      const tokens =
        /("(?:\\.|[^"\\])*")(:?)|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g;
      let cursor = 0;
      for (const match of json.matchAll(tokens)) {
        source.append(json.slice(cursor, match.index));
        const token = createNode("span");
        token.className = match[2]
          ? "log-key"
          : match[1]
            ? "log-string"
            : "log-literal";
        token.textContent = match[0];
        source.append(token);
        cursor = match.index + match[0].length;
      }
      source.append(json.slice(cursor));
    }
    row.append(summary, source);
    return row;
  }

  function taskLogs(run, execution) {
    const logs = createNode("details", "", "inline-task-logs");
    const label = createNode("summary", "DAG task logs");
    const output = createNode("div", "", "task-records");
    const chunks = new Map();
    const next = createNode("button", "Load more");
    let offset = 0;
    async function load() {
      next.disabled = true;
      try {
        const result = await query("task-logs", { run, execution, offset });
        for (const part of result.parts) {
          const key =
            part.task + " · " + part.attempt.replace("attempt=", "Attempt ");
          if (!chunks.has(key)) {
            const body = createNode("div");
            output.append(createNode("h4", key), body);
            chunks.set(key, { body, text: "" });
          }
          const chunk = chunks.get(key);
          chunk.text += part.text;
          chunk.body.replaceChildren(
            ...chunk.text.split(/\r?\n/).filter(Boolean).map(formatLogRecord),
          );
        }
        if (!offset && !result.bytes)
          output.textContent = "No task output recorded yet.";
        offset += result.bytes;
        next.hidden = !result.more && offset > 0;
      } catch (err) {
        output.append(err.message);
      } finally {
        next.disabled = false;
      }
    }
    next.onclick = load;
    logs.ontoggle = () => {
      if (logs.open && !offset && !next.disabled) {
        output.textContent = "";
        load();
      }
    };
    logs.append(label, output, next);
    return logs;
  }

  const statusText = {
    pending: "Pending",
    unfinished: "No completion recorded",
    failed: "Failed",
    completed: "Passed",
  };

  function attemptCard(active, attempt, index) {
    const evidence = { ...attempt.metrics, ...attempt.failure };
    const detail = Object.entries(evidence)
      .filter(([, v]) => v != null)
      .map(
        ([k, v]) =>
          k.replaceAll("_", " ") +
          ": " +
          (typeof v === "object" ? JSON.stringify(v) : v),
      )
      .join(" · ");
    const number = attempt.airflow?.try_number || attempt.attempt || index + 1;
    const card = entry(
      attempt.started,
      `Attempt ${number} · ${statusText[attempt.status] || attempt.status}`,
      detail,
      attempt.status === "failed" ? "error" : "",
    );
    if (attempt.airflow && airflowOrigin) {
      const link = createNode("a");
      link.href = taskLogsUrl(airflowOrigin, attempt.airflow);
      link.onclick = (event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
          return;
        event.preventDefault();
        showAirflow(true, link.href);
      };
      link.textContent = "Open in Airflow";
      card.append(link);
      if (attempt.execution_id) {
        card.append(taskLogs(active.run, attempt.execution_id));
      }
    }
    // A completed operation replaces its start event. Keep unmatched starts after a crash.
    const ended = new Set(
      attempt.events
        .filter((e) => e.event !== "operation_started")
        .map((e) => e.operation),
    );
    for (const e of attempt.events) {
      if (!e.event.startsWith("operation_")) continue;
      if (e.event === "operation_started" && ended.has(e.operation)) continue;
      const info = ["rule", "expected", "actual", "error_type"]
        .filter((k) => e[k] != null)
        .map((k) => k + ": " + e[k]);
      if (e.duration_ms != null) info.push(e.duration_ms + " ms");
      card.append(
        entry(
          e.at,
          e.operation + " · " + e.event.slice(10),
          info.join(" · "),
          e.event === "operation_failed" ? "error" : "",
        ),
      );
    }
    return card;
  }

  function stageTimeline(groups, active, opened) {
    const items = [];
    for (const group of groups) {
      const row = createNode("details", "", "stage-row");
      row.dataset.key = active.run + ":" + group.stage;
      row.open = opened.has(row.dataset.key);
      const header = createNode("summary");
      const name = createNode("strong", group.stage);
      const state = createNode("span");
      state.dataset.status = group.status;
      state.textContent = statusText[group.status] || group.status;
      if (group.attempts.length > 1)
        state.textContent += " · " + group.attempts.length + " attempts";
      const last = group.attempts.at(-1);
      const metrics = last?.metrics;
      if (metrics?.delivery_rows != null && metrics.total_raw_rows != null)
        state.textContent += ` · ${metrics.delivery_rows} received · ${metrics.total_raw_rows} total`;
      else if (metrics?.actual_rows != null)
        state.textContent += " · " + metrics.actual_rows + " rows";
      const failedOp = last?.events.find((e) => e.event === "operation_failed");
      if (failedOp) state.textContent += " · " + failedOp.operation;
      header.append(name, state);
      row.append(header);
      for (const [index, attempt] of group.attempts.entries()) {
        row.append(attemptCard(active, attempt, index));
      }
      items.push(row);
    }
    return items;
  }

  function disclosure(key, title, opened) {
    const details = createNode("details", "", "event-stream");
    details.dataset.key = key;
    details.open = opened.has(key);
    details.append(createNode("summary", title));
    return details;
  }

  function revisionDetails(active, opened, columns) {
    const labels = {
      matched: "Matches installed build",
      different: "Differs from recorded builds",
      scheduled: "Scheduled release",
      unknown: "No comparable build record",
    };
    const details = disclosure(
      active.run + ":revision",
      labels[active.build_match] || labels.unknown,
      opened,
    );
    const names = (edges) =>
      edges.map(({ table, column }) => table + "." + column);
    const controls = new Set();
    for (const [name, dependencies] of Object.entries(columns || {})) {
      const source =
        dependencies.status === "resolved"
          ? names(dependencies.value).join(", ") || "No direct column input"
          : "Source unresolved";
      details.append(entry(null, name + " ← " + source));
      for (const field of names(dependencies.row_control)) controls.add(field);
    }
    if (controls.size)
      details.append(entry(null, "Rows depend on " + [...controls].join(", ")));
    if (active.evidence)
      details.append(entry(null, "Publication evidence", active.evidence));
    return details;
  }

  function pollSummary(feed) {
    const seconds = (value) => (value == null ? null : value.toFixed(2) + "s");
    const localTime = (value) => value && new Date(value).toLocaleString();
    const details = [
      ["Captured through", feed.checkpoint],
      ["Published through", feed.published_checkpoint],
      ["Read confirmed through", feed.confirmed_checkpoint],
      ["Read at", localTime(feed.confirmed_at)],
      ["Outbox to read", seconds(feed.oldest_change_to_read_seconds)],
      ["Capture to read", seconds(feed.capture_to_read_seconds)],
      ["Pending at poll", feed.backlog],
      ["Oldest pending", seconds(feed.oldest_pending_seconds)],
      [
        "Last successful poll",
        feed.status === "source_error"
          ? localTime(feed.last_successful_poll)
          : null,
      ],
    ]
      .filter(([, value]) => value != null)
      .map((pair) => pair.join(" "))
      .join(" · ");
    return entry(
      feed.observed_at,
      "Latest source poll · " +
        feed.status +
        (feed.report_status
          ? " · Report " + feed.report_status.replaceAll("_", " ")
          : ""),
      details,
    );
  }

  function showStatus(status = "") {
    const label = byId("log-state");
    label.textContent = status;
    label.dataset.state = status;
  }

  function renderDeliveries(data) {
    if (selectedDag && data.run && run !== data.run) pinDelivery(data.run);
    const placeholder =
      selectedDag && !data.run
        ? "Selected Airflow run"
        : "Follow latest delivery";
    const choices = data.runs.map((r) => [
      r.run,
      [
        r.pipeline || "Pipeline",
        r.source,
        new Date(r.started).toLocaleString(),
      ].join(" · "),
    ]);
    dropdown("runs", [["", placeholder], ...choices], run);
    const active = data.runs.find((r) => r.run === data.run);
    showStatus(active?.publication);
    const pane = byId("activity");
    if (!changed("activity", ["deliveries", data, airflowOrigin, selectedDag]))
      return;
    const rows = [];
    if (data.health?.active) {
      const { active, report, incidents } = data.health;
      const visible = report
        ? "Report " +
          report.release_id.slice(0, 12) +
          " · " +
          report.row_count +
          " rows"
        : data.health.report_error || "Awaiting first publication";
      if (report && data.health.report_error) {
        rows.push(
          entry(null, "Report needs attention", data.health.report_error),
        );
      }
      rows.push(
        entry(
          report?.committed_at,
          "Active release " + active.slice(0, 12),
          visible + " · " + incidents.length + " open deadline incidents",
        ),
      );
    }
    if (data.feed) rows.push(pollSummary(data.feed));
    if (selectedDag && !data.run) {
      pane.replaceChildren(
        ...rows,
        "No delivery recorded for this Airflow run yet.",
      );
      return;
    }
    if (!data.events.length) {
      pane.textContent = "No recorded delivery events.";
      return;
    }
    const events = data.events.slice().reverse().map(renderEvent);
    if (!data.timeline?.length || !active) {
      pane.replaceChildren(...rows, ...events);
      return;
    }
    const expanded = pane.querySelectorAll("details[open]");
    const opened = new Set(Array.from(expanded, (el) => el.dataset.key));
    rows.push(...stageTimeline(data.timeline, active, opened));
    if (active.release_id)
      rows.push(revisionDetails(active, opened, data.lineage));
    const raw = disclosure(
      active.run + ":events",
      "All events · " + data.events.length,
      opened,
    );
    for (const [label, value] of [
      ["Build job", active.build_job],
      [
        active.build_match === "scheduled" ? "Release ID" : "Product revision",
        active.release_id,
      ],
      ["Lineage fingerprint", active.lineage_fingerprint],
    ]) {
      if (value) raw.append(entry(null, label, value));
    }
    raw.append(...events);
    pane.replaceChildren(...rows, raw);
  }

  function renderSla({ rows: items, next_cursor }) {
    slaNext = next_cursor;
    byId("sla-prev").disabled = slaCursors.length === 1;
    byId("sla-next").disabled = !slaNext;
    if (!changed("activity", ["sla", items, byId("sla-state").value])) return;
    const pane = byId("activity");
    if (!items.length) {
      pane.textContent =
        byId("sla-state").value === "open"
          ? "No open incidents match these filters."
          : "No monitored intervals match these filters.";
      return;
    }
    const scopes = { file: "File arrival", product: "Product" };
    const outcomes = {
      pending: "Pending",
      on_time: "On time",
      late: "Late",
      recovered: "Recovered",
      failed: "Failed",
    };
    pane.replaceChildren(
      ...items.map((row) => {
        const detail = [
          "Interval end " + row.interval_end,
          row.deadline ? "Deadline " + row.deadline : "Awaiting deadline",
          row.completed_at && "Completed " + row.completed_at,
          row.detail,
        ].filter(Boolean);
        return entry(
          null,
          [
            row.product,
            scopes[row.scope] || row.scope,
            outcomes[row.state] || row.state,
          ].join(" · "),
          detail.join(" · "),
          {
            late: "error",
            failed: "error",
            recovered: "success",
            on_time: "success",
          }[row.state],
        );
      }),
    );
  }

  function renderBuilds(items) {
    const choices = items.map((j) => [
      j.id,
      [j.pipeline || "Pipeline", j.status, j.id.slice(0, 8)].join(" · "),
    ]);
    dropdown("runs", [["", "Follow latest job"], ...choices], build);
    const job = build ? items.find((j) => j.id === build) : items[0];
    showStatus(job?.status);
    if (!changed("activity", ["builds", job])) return;
    const pane = byId("activity");
    if (!job) {
      pane.textContent = "No build jobs recorded for this workspace.";
      return;
    }
    const rows = [];
    if (job.installed)
      rows.push(entry(null, "Accepted SQL installed", job.pipeline, "success"));
    if (job.detail) rows.push(entry(null, job.status, job.detail));
    for (const receipt of job.receipts.slice().reverse()) {
      const outcome = receipt.passed ? "passed" : "failed";
      const checks = receipt.passed
        ? receipt.checks
        : [receipt.failed, ...receipt.missing];
      const title = `Verification attempt ${receipt.attempt} ${outcome}`;
      rows.push(
        entry(
          null,
          title,
          checks.join(" · "),
          receipt.passed ? "success" : "error",
        ),
      );
    }
    const detail = `${job.attempts} coding turn(s) · ${job.id}`;
    rows.push(entry(null, "Controller job", detail));
    pane.replaceChildren(...rows);
  }

  const expand = byId("airflow-expand");
  const runList = byId("dag-runs");
  let selectedRun = null;

  function showAirflow(expanded, url) {
    const frame = byId("airflow-frame");
    const view = byId("airflow-view");
    const native = !expand.disabled && (expanded || view.value === "native");
    view.hidden = expanded;
    if (native && (url || !frame.hasAttribute("src"))) {
      frame.src = url || byId("airflow-link").href;
    }
    document
      .querySelector("main")
      .classList.toggle("airflow-expanded", expanded);
    byId("airflow-viewport").hidden = !native;
    runList.hidden = native;
    expand.setAttribute("aria-expanded", String(expanded));
    expand.textContent = expanded ? "Restore panes" : "Expand";
  }

  function renderAirflow(data) {
    const link = byId("airflow-link");
    expand.disabled = !data.ready;
    if (!data.ready) byId("airflow-frame").removeAttribute("src");
    link.hidden = !data.url;
    if (data.url) {
      airflowOrigin = new URL(data.url).origin;
      link.href = data.url + "/dags";
    }
    byId("airflow-view").disabled = !data.ready;
    showAirflow(expand.getAttribute("aria-expanded") === "true");
    if (!changed("dag-runs", data)) return;
    if (data.url && !data.ready) {
      runList.textContent = "Waiting for the Airflow web server…";
      return;
    }
    if (!data.url || !data.runs.length) {
      runList.textContent = data.url
        ? "Waiting for the first scheduled run…"
        : "Start Watermark with ./watermark up.";
      return;
    }
    if (selectedRun === null)
      selectedRun = [data.runs[0].dag_id, data.runs[0].run_id].join("/");
    runList.replaceChildren(
      ...data.runs.map((r) => {
        const details = createNode("details", "", "scheduler-run");
        const key = [r.dag_id, r.run_id].join("/");
        details.open = key === selectedRun;
        const summary = createNode("summary");
        const timestamp =
          r.start_date && new Date(r.start_date.replace(" ", "T") + "Z");
        summary.textContent = [
          r.dag_id,
          r.run_type,
          timestamp && timestamp.toLocaleString(),
          r.state,
        ]
          .filter(Boolean)
          .join(" · ");
        summary.onclick = () => followDag(r.dag_id, r.run_id);
        details.ontoggle = () => {
          if (details.open) selectedRun = key;
          else if (selectedRun === key) selectedRun = "";
        };
        details.name = "scheduler-run";
        details.append(summary);
        if (r.task_id) {
          const task = createNode("div", "", "scheduler-task");
          const label = createNode("strong", r.task_id);
          const status = createNode("span");
          status.textContent = [
            r.task_state || "Pending",
            "Attempt " + r.try_number,
          ].join(" · ");
          const logs = createNode("button");
          logs.type = "button";
          logs.textContent = "View task logs";
          logs.onclick = () => {
            followDag(r.dag_id, r.run_id);
            showAirflow(true, taskLogsUrl(data.url, r));
          };
          task.append(label, status, logs);
          details.append(task);
        }
        return details;
      }),
    );
  }

  async function refresh(force = false) {
    if (pending && !force) return;
    const ticket = ++generation;
    pending = true;
    const mode = byId("route").value;
    byId("sla-controls").hidden = mode !== "sla";
    byId("runs").parentElement.style.display = mode === "sla" ? "none" : "";
    byId("run-label").textContent = {
      deliveries: "Delivery",
      sla: "Product",
      builds: "Job",
    }[mode];
    async function update(endpoint, params, render, pane) {
      try {
        const result = await query(endpoint, params);
        if (ticket === generation) render(result);
      } catch (err) {
        if (ticket === generation) {
          if (pane === "dag-runs")
            renderAirflow({ url: null, ready: false, runs: [] });
          signatures.delete(pane);
          byId(pane).textContent = err.message + " · Retrying on refresh.";
        }
      }
    }
    function updateActivity() {
      if (mode === "deliveries") {
        const selection = run ? { run } : selectedDag || {};
        return update(mode, selection, renderDeliveries, "activity");
      }
      if (mode === "sla") {
        const filters = {
          product: byId("sla-product").value.trim(),
          state: byId("sla-state").value,
          scope: byId("sla-scope").value,
          cursor: slaCursors.at(-1),
        };
        return update(mode, filters, renderSla, "activity");
      }
      return update("builds", {}, renderBuilds, "activity");
    }
    const input = { source, table: sourceTable };
    await Promise.all([
      update("inputs", input, renderInputs, "input-data"),
      update("database", { table, offset }, renderDatabase, "data"),
      update("airflow", {}, renderAirflow, "dag-runs"),
      updateActivity(),
    ]);
    if (ticket === generation) {
      pending = false;
      byId("sync-status").textContent =
        "Polled " + new Date().toLocaleTimeString();
    }
  }

  byId("refresh").onclick = () => {
    entries.clear();
    start();
    refresh(true);
  };

  byId("previous").onclick = () => {
    offset = Math.max(0, offset - 40);
    refresh(true);
  };
  byId("next").onclick = () => {
    offset += 40;
    refresh(true);
  };
  byId("airflow-view").onchange = () => showAirflow(false);
  expand.onclick = () =>
    showAirflow(expand.getAttribute("aria-expanded") !== "true");
  byId("route").onchange = () => {
    selectedDag = null;
    refresh(true);
  };
  byId("runs").onchange = (e) => {
    if (byId("route").value === "deliveries") {
      selectedDag = null;
      pinDelivery(e.target.value);
    } else build = e.target.value;
    refresh(true);
  };
  for (const id of ["sla-product", "sla-state", "sla-scope"]) {
    byId(id).oninput = () => {
      slaCursors = [""];
      byId("sla-next").disabled = true;
      byId("sla-prev").disabled = true;
      refresh(true);
    };
  }
  byId("sla-next").onclick = () => {
    if (!slaNext) return;
    slaCursors.push(slaNext);
    byId("sla-next").disabled = true;
    refresh(true);
  };
  byId("sla-prev").onclick = () => {
    if (slaCursors.length > 1) slaCursors.pop();
    byId("sla-next").disabled = true;
    byId("sla-prev").disabled = slaCursors.length === 1;
    refresh(true);
  };
  const workspace = document.querySelector("main");
  function workspaceDivider(id, horizontal) {
    const handle = byId(id);
    const axis = horizontal ? "rows" : "columns";
    const storageKey = "watermark.workspace." + axis;
    const minimum = Number(handle.getAttribute("aria-valuemin"));
    const maximum = Number(handle.getAttribute("aria-valuemax"));
    let share = 50;
    let drag = null;

    function resize(value) {
      share = Math.max(minimum, Math.min(maximum, Math.round(value * 10) / 10));
      workspace.style.setProperty("--" + axis + "-first", share + "fr");
      workspace.style.setProperty("--" + axis + "-second", 100 - share + "fr");
      handle.setAttribute("aria-valuenow", String(share));
      handle.setAttribute(
        "aria-valuetext",
        share + (horizontal ? "% top" : "% left"),
      );
    }
    const stored = localStorage.getItem(storageKey);
    resize(stored && Number.isFinite(Number(stored)) ? Number(stored) : 50);

    handle.onpointerdown = (event) => {
      if (!event.isPrimary || event.button !== 0) return;
      event.preventDefault();
      handle.focus({ preventScroll: true });
      const first = byId("repository").getBoundingClientRect();
      const second = byId(
        horizontal ? "orchestration" : "inspectors",
      ).getBoundingClientRect();
      const dimension = horizontal ? "height" : "width";
      drag = {
        share,
        extent: first[dimension] + second[dimension],
        start: horizontal ? event.clientY : event.clientX,
      };
      handle.setPointerCapture(event.pointerId);
      workspace.dataset.resizing = axis;
    };
    handle.onpointermove = (event) => {
      if (!drag || !handle.hasPointerCapture(event.pointerId)) return;
      const pointer = horizontal ? event.clientY : event.clientX;
      resize(drag.share + (100 * (pointer - drag.start)) / drag.extent);
    };
    handle.onlostpointercapture = () => {
      drag = null;
      delete workspace.dataset.resizing;
      localStorage.setItem(storageKey, String(share));
    };
    handle.onkeydown = (event) => {
      const targets = { Home: minimum, End: maximum };
      targets[horizontal ? "ArrowUp" : "ArrowLeft"] = share - 5;
      targets[horizontal ? "ArrowDown" : "ArrowRight"] = share + 5;
      if (!Object.hasOwn(targets, event.key)) return;
      event.preventDefault();
      resize(targets[event.key]);
      localStorage.setItem(storageKey, String(share));
    };
    handle.ondblclick = () => {
      resize(50);
      localStorage.setItem(storageKey, String(share));
    };
  }
  workspaceDivider("workspace-columns", false);
  workspaceDivider("workspace-rows", true);

  const repository = byId("repository");
  const divider = byId("tree-divider");
  const toggle = byId("tree-toggle");
  const savedWidth = Number(localStorage.getItem("watermark.treeWidth"));
  if (savedWidth > 0)
    repository.style.setProperty("--tree-width", savedWidth + "px");

  function setTreeOpen(open) {
    repository.classList.toggle("tree-closed", !open);
    toggle.setAttribute("aria-expanded", String(open));
    toggle.textContent = open ? "Hide files" : "Show files";
  }
  setTreeOpen(localStorage.getItem("watermark.treeClosed") !== "true");
  toggle.onclick = () => {
    const open = repository.classList.contains("tree-closed");
    setTreeOpen(open);
    localStorage.setItem("watermark.treeClosed", String(!open));
  };
  function resizeTree(width) {
    const maximum = Math.floor(repository.clientWidth * 0.65);
    const size = Math.min(maximum, Math.max(100, Math.round(width)));
    repository.style.setProperty("--tree-width", size + "px");
    return size;
  }
  new ResizeObserver(() => {
    divider.setAttribute("aria-valuemin", "100");
    divider.setAttribute(
      "aria-valuemax",
      String(Math.floor(repository.clientWidth * 0.65)),
    );
    divider.setAttribute(
      "aria-valuenow",
      String(byId("project-tree").offsetWidth),
    );
  }).observe(byId("project-tree"));
  divider.onpointerdown = (e) => {
    if (e.button !== 0) return;
    divider.setPointerCapture(e.pointerId);
    divider.classList.add("dragging");
  };
  divider.onpointermove = (e) => {
    if (divider.hasPointerCapture(e.pointerId))
      resizeTree(e.clientX - repository.getBoundingClientRect().left);
  };
  divider.onlostpointercapture = () => {
    divider.classList.remove("dragging");
    localStorage.setItem(
      "watermark.treeWidth",
      String(byId("project-tree").offsetWidth),
    );
  };
  divider.onkeydown = (e) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    const current = byId("project-tree").offsetWidth;
    const width = {
      Home: 100,
      End: repository.clientWidth,
      ArrowLeft: current - 16,
      ArrowRight: current + 16,
    }[e.key];
    localStorage.setItem("watermark.treeWidth", String(resizeTree(width)));
  };
  refresh();
  setInterval(() => {
    if (!document.hidden) refresh();
  }, 4000);
})();

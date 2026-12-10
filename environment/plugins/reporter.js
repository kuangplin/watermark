// Airflow loads this base-layout component once, including on client-side navigation.
globalThis.WatermarkRunReporter = () => null;

if (window.parent !== window) {
  const port = __CONSOLE_PORT__;
  const origins = new Set(
    ["127.0.0.1", "localhost", "[::1]"].map(
      (host) => "http://" + host + ":" + port,
    ),
  );
  const parentOrigin =
    window.location.ancestorOrigins?.[0] ||
    (document.referrer && new URL(document.referrer).origin);
  if (origins.has(parentOrigin)) {
    // Airflow's native components use the root theme class. Scope this to the console embed.
    const root = document.documentElement;
    const matchConsole = () => {
      root.classList.remove("light");
      if (!root.classList.contains("dark")) root.classList.add("dark");
      if (root.style.colorScheme !== "dark") root.style.colorScheme = "dark";
    };
    matchConsole();
    new MutationObserver(() => {
      if (
        !root.classList.contains("dark") ||
        root.classList.contains("light") ||
        root.style.colorScheme !== "dark"
      )
        matchConsole();
    }).observe(root, { attributes: true, attributeFilter: ["class", "style"] });
    let selected;
    const report = () => {
      const match = window.location.pathname.match(
        /^\/dags\/([^/]+)\/runs\/([^/]+)(?:\/|$)/,
      );
      const key = match && match[1] + "/" + match[2];
      if (key === selected) return;
      selected = key;
      if (!match) return;
      try {
        window.parent.postMessage(
          {
            type: "watermark.airflow.run",
            dag_id: decodeURIComponent(match[1]),
            run_id: decodeURIComponent(match[2]),
          },
          parentOrigin,
        );
      } catch (error) {
        if (!(error instanceof URIError)) throw error;
      }
    };
    report();
    if (window.navigation)
      window.navigation.addEventListener("currententrychange", report);
    else window.setInterval(report, 350);
  }
}

# browser

Start the [demo or a deployed project](../../ONBOARDING.md#open-the-console) with Airflow available. Use a development environment with Playwright and Chromium installed. To use another installation, set `PLAYWRIGHT_MODULE` to the Playwright package path and `CHROME_PATH` to the Chromium or Chrome executable. From the checkout run the following for the project Console.

```sh
WATERMARK_BROWSER_TEST_URL=http://127.0.0.1:58176/watermark node --test tests/browser/*.cjs
```

Omit the URL override for the demo Console on port 58175. The tests exercise the shared pane dividers, navigation, resizing and missed-handoff display.

## Directory map

| Entry | Purpose |
|---|---|
| [sla-activity.cjs](sla-activity.cjs) | Verify Activity can show a missed handoff without an Airflow run. |
| [workspace-layout.cjs](workspace-layout.cjs) | Run against a locally started Console with Playwright and Chromium installed. |

// Verify Activity can show a missed handoff without an Airflow run.
const assert = require("node:assert/strict");
const { test } = require("node:test");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");

test("SLA activity shows file waits, missed deadlines and recovery", async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH,
  });
  try {
    const page = await browser.newPage();
    const interval = "2026-12-10T03:00:00+00:00";
    const deadline = "2026-12-10T03:10:00+00:00";
    let completed = null;
    await page.route(/\/api\/sla(?:\?|$)/, (route) => {
      const params = new URL(route.request().url()).searchParams;
      const older = params.has("cursor") && params.get("cursor") === "older";
      const recovered = params.get("state") === "recovered";
      const rows =
        (!completed || recovered) &&
        (!params.get("product") || params.get("product") === "equipment") &&
        (!params.get("scope") || params.get("scope") === "file")
          ? [
              {
                product: "equipment",
                interval_end: older ? "2026-12-09" : interval,
                scope: "file",
                deadline,
                state: completed ? "recovered" : "late",
                completed_at: completed,
                detail: completed ? "File captured" : "Missing input",
              },
            ]
          : [];
      return route.fulfill({
        json: { rows, next_cursor: rows.length && !older ? "older" : null },
      });
    });
    await page.goto(
      process.env.WATERMARK_BROWSER_TEST_URL ||
        "http://127.0.0.1:58175/watermark",
      {
        waitUntil: "domcontentloaded",
      },
    );
    const mode = page.getByRole("combobox", { name: "Log source" });
    assert.equal(await mode.locator('option[value="sla"]').count(), 1);
    await mode.selectOption("sla");
    const activity = page.locator("#activity");
    await activity.getByText(/Missing input/).waitFor();
    for (const value of ["equipment", interval, deadline, "File", "Late"])
      assert.ok((await activity.innerText()).includes(value), value);
    await page.getByRole("button", { name: "Next SLA page" }).click();
    await activity.getByText(/2026-12-09/).waitFor();
    assert.ok(
      await page.getByRole("button", { name: "Next SLA page" }).isDisabled(),
    );
    await page.getByRole("button", { name: "Previous SLA page" }).click();
    await activity.getByText(new RegExp("Interval end 2026-12-10")).waitFor();
    await page.getByRole("searchbox", { name: "Product" }).fill("other");
    await activity.getByText(/No open incidents/).waitFor();
    await page.getByRole("searchbox", { name: "Product" }).fill("equipment");
    await page.getByLabel("Deadline scope").selectOption("file");
    await activity.getByText(/Missing input/).waitFor();
    completed = "2026-12-10T03:15:00+00:00";
    await page.locator("#refresh").click();
    await activity.getByText(/No open incidents/).waitFor();
    await page.getByLabel("Deadline state").selectOption("recovered");
    await activity.getByText(/File captured/).waitFor();
    assert.ok((await activity.innerText()).includes("Recovered"));
    assert.ok((await activity.innerText()).includes(completed));
  } finally {
    await browser.close();
  }
});

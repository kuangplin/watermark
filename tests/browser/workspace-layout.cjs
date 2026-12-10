// Run against a locally started Console with Playwright and Chromium installed.
const assert = require("node:assert/strict");
const { test } = require("node:test");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");

test("shared dividers move all four edges and survive navigation and resizing", async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH,
  });
  try {
    const page = await browser.newPage({
      viewport: { width: 2382, height: 1345 },
    });
    await page.goto(
      process.env.WATERMARK_BROWSER_TEST_URL ||
        "http://127.0.0.1:58175/watermark",
      { waitUntil: "domcontentloaded" },
    );
    const columns = page.getByRole("separator", {
      name: "Workspace column widths",
    });
    const rows = page.getByRole("separator", { name: "Workspace row heights" });
    assert.equal(await columns.count(), 1, "missing shared column divider");
    assert.equal(await rows.count(), 1, "missing shared row divider");
    const bounds = (id) => page.locator(id).boundingBox();
    const close = (a, b) =>
      assert.ok(Math.abs(a - b) < 1.5, a + " should match " + b);
    async function aligned() {
      const [repo, airflow, source, logs] = await Promise.all(
        ["#repository", "#orchestration", "#inspectors", "#activity-panel"].map(
          bounds,
        ),
      );
      close(repo.x, airflow.x);
      close(repo.width, airflow.width);
      close(repo.y, source.y);
      close(repo.height, source.height);
      close(source.x, logs.x);
      close(source.width, logs.width);
      close(airflow.y, logs.y);
      close(airflow.height, logs.height);
      return { repo, airflow, source, logs };
    }
    const original = await aligned();
    await page
      .locator("#airflow-frame")
      .waitFor({ state: "visible", timeout: 30000 });
    const colBox = await columns.boundingBox();
    const y = original.airflow.y + original.airflow.height * 0.75;
    await page.mouse.move(colBox.x + colBox.width / 2, y);
    await page.mouse.down();
    await page.mouse.move(original.repo.width * 0.75, y, { steps: 8 });
    await page.mouse.up();
    const narrower = await aligned();
    assert(narrower.repo.width < original.repo.width - 150);
    const rowBox = await rows.boundingBox();
    const x = original.airflow.x + original.airflow.width * 0.2;
    await page.mouse.move(x, rowBox.y + rowBox.height / 2);
    await page.mouse.down();
    await page.mouse.move(
      x,
      original.airflow.y + original.airflow.height * 0.35,
      { steps: 8 },
    );
    await page.mouse.up();
    const taller = await aligned();
    assert(taller.repo.height > original.repo.height + 100);
    await columns.focus();
    await page.keyboard.press("ArrowRight");
    await rows.focus();
    await page.keyboard.press("ArrowUp");
    const keyed = await aligned();
    assert(keyed.repo.width > taller.repo.width);
    assert(keyed.repo.height < taller.repo.height);
    const inner = page.getByRole("separator", {
      name: "Source inspector height",
    });
    const beforeInner = await bounds("#source-inspector");
    await inner.focus();
    await page.keyboard.press("ArrowDown");
    assert((await bounds("#source-inspector")).height > beforeInner.height);
    await page.getByRole("button", { name: "Hide files", exact: true }).click();
    assert.equal(await page.locator("#project-tree").isVisible(), false);
    await page.getByRole("button", { name: "Show files", exact: true }).click();
    assert(await page.locator("#project-tree").isVisible());
    await aligned();
    const saved = await Promise.all(
      [columns, rows].map((el) => el.getAttribute("aria-valuenow")),
    );
    const reload = async () => {
      await page.reload({ waitUntil: "domcontentloaded" });
      await page.waitForFunction(() =>
        document.querySelector("#sync-status").textContent.includes("Polled"),
      );
    };
    await reload();
    assert.deepEqual(
      await Promise.all(
        [columns, rows].map((el) => el.getAttribute("aria-valuenow")),
      ),
      saved,
    );
    await page.setViewportSize({ width: 1500, height: 900 });
    await aligned();
    await page.getByRole("button", { name: "Expand", exact: true }).click();
    assert.equal(await columns.isVisible(), false);
    await page.locator("#airflow-expand").click();
    await aligned();
    await page.setViewportSize({ width: 650, height: 900 });
    assert.equal(await rows.isVisible(), false);
    assert.equal(await columns.isVisible(), false);
    assert(await page.locator("#inspectors").isVisible());
    await page.setViewportSize({ width: 2382, height: 1345 });
    await aligned();
    for (const [handle, key] of [
      [columns, "End"],
      [rows, "Home"],
    ]) {
      await handle.focus();
      await page.keyboard.press(key);
      assert.equal(
        await handle.getAttribute("aria-valuenow"),
        await handle.getAttribute(
          key === "End" ? "aria-valuemax" : "aria-valuemin",
        ),
      );
    }
  } finally {
    await browser.close();
  }
});

test("the source header and definition picker share a flush panel rail", async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH,
  });
  try {
    const page = await browser.newPage();
    const url = new URL(
      process.env.WATERMARK_BROWSER_TEST_URL ||
        "http://127.0.0.1:58175/watermark",
    );
    url.searchParams.set("file", "cli.py");
    await page.goto(url.toString(), { waitUntil: "domcontentloaded" });
    const picker = page.getByText("Jump to definition", { exact: true });
    await picker.waitFor();
    const dimensions = await page
      .locator(".source-heading")
      .evaluate((heading) => ({
        background: getComputedStyle(heading).backgroundColor,
        panelBackground: getComputedStyle(
          document.querySelector("#source-inspector .panelhead"),
        ).backgroundColor,
        width: heading.getBoundingClientRect().width,
        paneWidth: heading.parentElement.clientWidth,
        fileShadow: getComputedStyle(heading.querySelector(".tab")).boxShadow,
      }));
    assert.equal(dimensions.background, dimensions.panelBackground);
    assert.equal(dimensions.width, dimensions.paneWidth);
    assert.equal(dimensions.fileShadow, "none");
    await picker.click();
    await page.getByRole("button", { name: "main", exact: true }).click();
    assert.ok(
      await page.locator(".editor").evaluate((editor) => editor.scrollTop > 0),
    );
  } finally {
    await browser.close();
  }
});

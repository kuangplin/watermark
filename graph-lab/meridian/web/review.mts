// Run against server.py using the same Chrome installation as the existing department review.
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { chromium, type Page } from "playwright-core";

const root = process.env.MERIDIAN_URL ?? "http://127.0.0.1:8765/";
const folder = process.env.MERIDIAN_SHOTS;
if (folder) await mkdir(folder, { recursive: true });
const browser = await chromium.launch({ channel: "chrome" });
const issues: string[] = [];
async function audit(page: Page, name: string) {
  await page.evaluate(() => document.fonts.ready);
  const overflow = await page.evaluate(() =>
    [...document.querySelectorAll<HTMLButtonElement>(".tabs button,button.primary,button.outline,nav button")]
      .filter((b) => b.clientWidth && b.scrollWidth > b.clientWidth + 2)
      .map((b) => b.innerText),
  );
  assert.deepEqual(overflow, [], name + " clipped a control");
  const width = await page.evaluate(() => document.body.scrollWidth - window.innerWidth);
  assert.ok(width <= 1, name + " overflowed the viewport by " + width);
  assert.equal(await page.getByRole("alert").count(), 0, name);
  if (folder) await page.screenshot({ path: folder + "/" + name + ".png", fullPage: true });
}
async function flow(width: number) {
  const page = await browser.newPage({ viewport: { width, height: width < 600 ? 844 : 960 } });
  page.setDefaultTimeout(12000);
  page.on("pageerror", (error) => issues.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") issues.push(message.text());
  });
  page.on("response", (response) => {
    if (response.status() >= 400) issues.push(String(response.status()) + " " + response.url());
  });
  const click = async (name: string) => page.getByRole("button", { name, exact: true }).click();
  const text = async (value: string) => page.getByText(value, { exact: true }).first().waitFor();
  const choose = async (name: string, value: string) =>
    page.getByLabel(name, { exact: true }).selectOption({ value });
  async function open(name: string) {
    const menu = page.getByRole("button", { name: "Toggle navigation" });
    if (await menu.isVisible()) await menu.click();
    await page
      .locator("nav")
      .getByRole("button", { name: new RegExp(name + "$") })
      .click();
  }
  const inspect = async (name: string) => audit(page, name + "-" + width);
  try {
    await page.goto(root + "#meridian");
    await text("Ledger $665");
    await inspect("legacy");
    await choose("Reporting period", "W1");
    await text("Ledger $360");
    await text("A match by coincidence");
    await choose("Reporting period", "W2");
    await text("Ledger $305");
    await click("Trace line L5");
    await page.getByText(/Grouping the credits first gives \$115/).waitFor();
    await choose("Sale line", "L1");
    await page.getByText(/Grouping the credits first gives \$140/).waitFor();
    await page.keyboard.press("Escape");
    await click("SQL");
    await page.locator("pre").filter({ hasText: "LEFT JOIN refunds" }).waitFor();
    await click("Rows");
    await page.getByRole("table").waitFor();
    await click("Query plan");
    await page.locator("pre").filter({ hasText: "JOIN" }).waitFor();
    await open("Warehouse");
    await click("Profile");
    await text("Key candidate");
    await inspect("warehouse");
    await choose("Data product", "refunds");
    await click("Proposed links");
    await text("Adopted");
    await open("Pipelines");
    await text("Delivery stages");
    await click("Transform");
    await page.locator("pre").waitFor();
    await click("Column lineage");
    await page.locator("td").filter({ hasText: "resolved" }).first().waitFor();
    await inspect("pipelines");
    await open("Data products");
    await text("refined_refunds");
    await click("Verification");
    await text("SQL standards");
    await inspect("products");
    await click("Impact");
    await text("28 metrics · 5 owners");
    await click("Net sales");
    await page.getByText(/15 source products/).waitFor();
    await click("Impact");
    await choose("Impact source", "refunds");
    await text("28 metrics · 5 owners");
    await inspect("impact");
    await click("Return on ad spend");
    await page.getByText(/source products found in/).waitFor();
    assert.equal(await page.getByLabel("Business metric").inputValue(), "return_on_ad_spend");
    await choose("Business metric", "net_sales");
    await open("Metrics");
    await text("$360");
    await choose("Business metric", "stock_on_hand");
    await text("28");
    assert.equal(await page.getByLabel("Metric breakdown").locator('option[value="week_id"]').count(), 0);
    await choose("Business metric", "net_sales");
    await choose("Metric breakdown", "category");
    await text("$185");
    await inspect("metrics");
    await click("Generated SQL");
    await page.locator("pre").filter({ hasText: "GROUP BY" }).waitFor();
    await open("Knowledge graph");
    await page.getByText(/source products found in/).waitFor();
    await inspect("knowledge");
    await click("R2RML");
    await page.locator("pre").filter({ hasText: "rr:subjectMap" }).waitFor();
    await open("Virtual graph");
    await text("10 bindings");
    await choose("SPARQL variable", "amount");
    await text("refined_refunds.amount");
    await click("Ontop SQL");
    await page.locator("pre").filter({ hasText: "refined_refunds" }).waitFor();
    await inspect("virtual");
    if (width >= 1200 && (await page.getByRole("button", { name: "Run Ontop" }).count())) {
      await click("Run ID");
      const id = await page.locator("dd").first().innerText();
      await click("Run Ontop");
      await text("Virtual · live run");
      assert.notEqual(id, await page.locator("dd").first().innerText());
    }
    await open("Agent");
    await text("Verified");
    await text("$65");
    await inspect("agent");
    await choose("Example question", "Why did online net sales decline last week?");
    await text("Contribution to the change");
    await page.getByRole("textbox", { name: "Business question" }).fill("Revenue recently");
    await click("Ask");
    await text("Ambiguous");
    await open("Operations");
    await text("9 / 9 passed");
    await inspect("operations");
    await click("Policy impact");
    await text("$265");
    await open("Compare paths");
    await text("Double count");
    await inspect("compare");
    await click("Apply allocation weights");
    await text("Corrected");
    await open("Failure lab");
    await click("Finance");
    await click("Run experiment");
    await text("Fault detected");
    await inspect("failure");
    await click("Restore and verify");
    await text("Restored and checked");
    await click("Next experiment");
    assert.ok(await page.getByRole("button", { name: "Run experiment" }).isDisabled());
    await open("Migration desk");
    await click("Inventory reports");
    await text("Inventoried");
    for (const [role, step, status] of [
      ["engineer", "Check publications", "Adopted"],
      ["analyst", "Run in parallel", "Parallel run"],
      ["finance", "Approve the differences", "Finance approved"],
      ["steward", "Certify the definition", "Certified"],
      ["operator", "Move a consumer", "1 of 3 consumers moved · simulated roles"],
      ["operator", "Move a consumer", "2 of 3 consumers moved · simulated roles"],
      ["operator", "Move a consumer", "Cut over"],
      ["steward", "Deprecate old views", "Deprecated"],
      ["operator", "Retire old views", "Retired"],
      ["finance", "Propose posting date", "Review policy impact"],
      ["steward", "Review policy impact", "Activate v2"],
      ["operator", "Activate v2", "Restore v1"],
      ["operator", "Restore v1", "Propose posting date"],
      ["operator", "Restore legacy routes", "Adopted"],
    ] as const) {
      await choose("Act as", role);
      await click(step);
      await text(status);
      if (status.startsWith("1 of")) {
        assert.equal(await page.getByText("Retire old views", { exact: true }).count(), 0);
        await inspect("migration");
        await page.reload();
        await text("Partial cutover");
      }
    }
    const saved = page.waitForEvent("download");
    await click("Download review");
    const file = await saved;
    assert.equal(file.suggestedFilename(), "meridian-review.md");
    assert.match(await readFile(await file.path(), "utf8"), /operator · rollback/);
    await click("Decision log");
    await page.getByText(/#15 · Rollback/).waitFor();
    await click("Field guide");
    await text("Lesson 1");
    await page.locator(".option").nth(1).click();
    await text("Lessons · 1/22");
    await click("Next lesson");
    await text("Lesson 2");
    await inspect("guide");
    await click("Open exercise");
    await text("Ledger $665");
    await click("Field guide");
    await text("Lesson 2");
    await click("Reset");
    await click("Reset exercise");
    await text("Ledger $665");
    await click("Field guide");
    await text("Lessons · 0/22");
    console.log("Meridian passed at", width, "px");
  } catch (error) {
    console.error(
      "At",
      page.url(),
      (await page.locator("main").innerText()).slice(0, 950),
      await page.getByRole("alert").allTextContents(),
    );
    throw error;
  } finally {
    await page.close();
  }
}
try {
  await flow(1440);
  await flow(390);
  assert.deepEqual(issues, []);
} finally {
  await browser.close();
}

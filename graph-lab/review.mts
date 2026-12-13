// Start server.py first. Only the last request uses a deliberately broken response.
import { chromium } from "playwright-core";
import assert from "node:assert/strict";

const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage();
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("http://127.0.0.1:8765/#department");
  const screen = page.locator(".dept");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await screen.getByText("$665", { exact: true }).waitFor();
  const proof = screen.getByText(/Last verified run/);
  const original = await proof.innerText();
  for (const [measure, total] of Object.entries({
    "Net sales": "$665",
    "Gross sales": "$810",
    Discounts: "$80",
    Returns: "$65",
    Transactions: "4",
    Shoppers: "3",
    "Units sold": "8",
    "Average order value": "$166.25",
    "Refund rate": "8.02%",
  })) {
    await page.getByLabel("Measure").selectOption(measure);
    assert.equal(await screen.locator(".wmPanel h1").innerText(), total);
  }
  for (const [group, count] of Object.entries({
    Total: 1,
    Store: 2,
    Department: 3,
    Tier: 3,
    Event: 2,
    Promotion: 2,
    Campaign: 3,
    Week: 2,
  })) {
    await page.getByLabel("Group by").selectOption(group);
    assert.equal(await screen.locator(".segment").count(), count);
  }
  await button("Virtual rows").click();
  assert.equal(await screen.locator("tbody tr").count(), 7);
  for (const name of [
    "SPARQL",
    "Ontop SQL",
    "Metric SQL",
    "R2RML",
    "Ontology",
    "Contracts",
    "Releases",
  ]) {
    await button(name).click();
    assert.ok((await screen.locator("pre").innerText()).length > 100);
  }
  await button("Run & verify").click();
  await button("Run & verify").waitFor({ timeout: 120000 });
  assert.equal(await page.getByRole("alert").count(), 0);
  const fresh = await proof.innerText();
  assert.notEqual(original, fresh);
  await page.route("**/api/watermark", (route) =>
    route.fulfill({ json: { results: {} } }),
  );
  await button("Run & verify").click();
  await page.getByRole("alert").waitFor();
  assert.equal(await proof.innerText(), fresh);
  assert.deepEqual(errors, []);
  console.log(
    "Passed all measures, groupings, tabs, live verification and invalid-response recovery.",
  );
} finally {
  await browser.close();
}

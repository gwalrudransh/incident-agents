import { expect, test, type Page } from "@playwright/test";
import { SERVICE, signUp } from "./helpers";

// SHOTS=dir saves a screenshot per step (used to build docs/demo.gif)
let n = 0;
const shot = async (page: Page) => {
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${String(n++).padStart(3, "0")}.png` });
};

test("bad deploy end to end", async ({ page, request }) => {
  await request.post("http://localhost:8090/faults/reset");
  // an open incident absorbs repeat alerts, so reject anything still waiting for approval
  for (const inc of await (await request.get("http://localhost:8000/incidents", { headers: SERVICE })).json()) {
    if (inc.status !== "awaiting_approval") continue;
    const d = await (await request.get(`http://localhost:8000/incidents/${inc.id}`, { headers: SERVICE })).json();
    if (d.pending_approval) {
      await request.post(`http://localhost:8000/incidents/${inc.id}/approval`, {
        headers: SERVICE,
        data: { decision: "reject", reason: "e2e cleanup", args_hash: d.pending_approval.args_hash },
      });
    }
  }
  const before = await (await request.get("http://localhost:8000/incidents", { headers: SERVICE })).json();

  await signUp(page);
  await page.getByRole("button", { name: "Bad deploy", exact: true }).click();
  await expect(page.getByText("Bad deploy injected")).toBeVisible();
  await shot(page);

  // a new incident row appears and gets selected
  const rows = page.getByTestId("incident-row");
  await expect(rows).toHaveCount(before.length + 1, { timeout: 150_000 });
  await rows.first().click();
  await shot(page);

  const status = page.getByTestId("status");
  await expect(status).toHaveText("Awaiting approval", { timeout: 150_000 });
  await expect(page.getByText(/bad deploy in orders-svc/)).toBeVisible();
  await expect(page.getByTestId("approval")).toContainText("to_version=1.2");
  await expect(page.getByTestId("approval")).toContainText("Written by the AI model. Check it before you approve.");
  await shot(page);

  await page.getByRole("button", { name: "Approve fix" }).click();
  await page.waitForTimeout(1500);
  await shot(page);
  await expect(status).toHaveText("Resolved", { timeout: 240_000 });
  await shot(page);

  await page.getByRole("tab", { name: "Report" }).click();
  await expect(page.getByTestId("report")).toContainText("Root cause");
  await shot(page);
  await page.getByRole("tab", { name: "Trace" }).click();
  await expect(page.getByText(/tool calls/)).toBeVisible();
  await shot(page);
});

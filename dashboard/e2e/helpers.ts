import { expect, type Page } from "@playwright/test";

export const SERVICE = { Authorization: `Bearer ${process.env.SERVICE_TOKEN ?? "local-dev-service-token"}` };
export const PASSWORD = "correct horse battery";

export async function signUp(page: Page, name = "Ada Tester") {
  const email = `e2e-${Date.now()}-${Math.floor(Math.random() * 1e6)}@example.com`;
  await page.goto("/");
  await page.getByRole("button", { name: "Create an account" }).click();
  await page.getByLabel("Name").fill(name);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  await expect(page.getByTestId("who")).toContainText(name);
  return { email, name };
}

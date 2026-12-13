import { expect, test } from "@playwright/test";
import { PASSWORD, signUp } from "./helpers";

test("sign up, stay signed in after a reload, sign out, sign back in", async ({ page }) => {
  const { email, name } = await signUp(page);
  await page.reload();
  await expect(page.getByTestId("who")).toContainText(name);

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();

  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByTestId("who")).toContainText(name);
});

test("a wrong password says so, and a short password is caught before it is sent", async ({ page }) => {
  const { email } = await signUp(page);
  await page.getByRole("button", { name: "Sign out" }).click();

  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("not the password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveText("Wrong email or password");

  await page.getByRole("button", { name: "Create an account" }).click();
  await page.getByLabel("Name").fill("Short");
  await page.getByLabel("Email").fill("short@example.com");
  await page.getByLabel("Password").fill("abc");
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveText("Use at least 8 characters for the password");
});

test("a guest can look but not break things or approve", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Continue as guest, read only" }).click();
  await expect(page.getByTestId("who")).toContainText("Guest, read only");
  await expect(page.getByRole("button", { name: "Bad deploy", exact: true })).toBeDisabled();
  await expect(page.getByText("Create an account to break things")).toBeVisible();
});

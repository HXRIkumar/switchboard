import { expect, test } from "@playwright/test";

test.beforeEach(({ page }) => {
  page.on("pageerror", (error) => {
    throw error;
  });
});

test("a recall goes from the customer's message to an approved refund", async ({ page }) => {
  await page.goto("/inbox");
  await page.getByRole("button", { name: "New" }).click();
  await page.getByRole("button", { name: "Recall, needs a person" }).click();
  await page.getByLabel("Message").fill("My stove from FH-485079 was recalled. Do I get my money back?");
  await page.getByRole("button", { name: "Start" }).click();

  const decision = page.getByRole("region", { name: "Decision needed" });
  await expect(decision).toContainText("Urgent");
  await decision.getByLabel("Your name").fill("Dana Whitfield");

  // Sending the prepared reply without the refund would tell the customer something untrue.
  await decision.getByRole("button", { name: "Reply without refund" }).click();
  await expect(decision.getByRole("alert")).toContainText("none would be issued");

  await decision.getByLabel("Refund amount in dollars").fill("120");
  await expect(decision.getByLabel("Reply to the customer")).toHaveValue(/\$120\.00/);
  await decision.getByRole("button", { name: "Approve refund" }).click();
  await expect(page.getByRole("region", { name: "Conversation", exact: true })).toContainText("approved a refund of $120.00");
  await expect(decision).toBeHidden();
});

test("a reply leads to its trace, and the browser can go back", async ({ page }) => {
  await page.goto("/inbox");
  await page.getByRole("button", { name: "New" }).click();
  await page.getByLabel("From").fill("malik.haddad@example.com");
  await page.getByLabel("Message").fill("Where is FH-489230?");
  await page.getByRole("button", { name: "Start" }).click();
  await page.getByRole("link", { name: "How this was answered" }).click();

  await expect(page.getByRole("region", { name: "Run", exact: true })).toContainText("Where is FH-489230?");
  await expect(page.getByRole("button", { name: "action: ok" })).toBeVisible();
  await expect(page.getByRole("button", { name: "escalate: not used" })).toBeDisabled();
  await page.getByRole("button", { name: /^track_order/ }).click();
  await expect(page.getByRole("complementary", { name: "Details" })).toContainText("FH-489230");
  await page.goBack();
  await expect(page.getByRole("region", { name: "Conversation", exact: true })).toContainText("FH-489230");
});

test("the evaluation shows its results and a failing conversation", async ({ page }) => {
  await page.goto("/evals");
  await expect(page.getByText("Task success").first()).toBeVisible();
  await page.getByRole("button", { name: /attempts passed/ }).first().click();
  await expect(page.getByRole("dialog")).toContainText("Judged statements");
});

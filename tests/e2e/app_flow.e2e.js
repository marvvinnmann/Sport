// End-to-end test of the Android app in a Pixel 7 emulation (driven by tests/test_e2e_app.py).
// Phase "select": register -> Best Suggestions -> add to test slip -> save -> My Picks shows it upcoming.
// Phase "settled": log in -> My Picks shows the pick settled -> notification -> deep link -> stats updated.
const { chromium, devices } = require("playwright");

const [, , base, phase, shotsDir] = process.argv;
const out = { phase, errors: [] };

(async () => {
  const launchOpts = process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : {};
  const browser = await chromium.launch(launchOpts);
  const ctx = await browser.newContext({ ...devices["Pixel 7"], colorScheme: "dark" });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => out.errors.push("pageerror: " + e.message));
  page.on("console", (m) => { if (m.type() === "error" && !m.text().includes("favicon")) out.errors.push("console: " + m.text()); });
  const shot = async (n) => { if (shotsDir) await page.screenshot({ path: `${shotsDir}/${phase}_${n}.png`, fullPage: true }); };
  const login = async (mode) => {
    await page.goto(base + "#/login");
    if (mode === "register") await page.getByRole("button", { name: "Create account" }).first().click();
    await page.getByTestId("username").fill("e2e_user");
    await page.getByTestId("password").fill("e2e-password-1");
    await page.getByTestId("submit-login").click();
    await page.waitForURL(/#\/$/, { timeout: 15000 });
  };
  try {
    if (phase === "select") {
      await login("register");
      await page.goto(base + "#/suggestions");
      await page.getByRole("button", { name: "No bet" }).click(); // include every prediction
      await page.getByTestId("suggestion").first().waitFor({ timeout: 15000 });
      out.suggestions = await page.getByTestId("suggestion").count();
      out.event = (await page.locator("[data-testid=suggestion] .event-name").first().textContent()).trim();
      await page.getByTestId("add-to-slip").first().click();
      await page.goto(base + "#/slip");
      out.slip_legs = await page.getByTestId("slip-leg").count();
      await page.getByTestId("stake").fill("20");
      await shot("slip");
      await page.getByTestId("save-slip").click();
      await page.waitForURL(/#\/picks$/, { timeout: 15000 });
      await page.getByTestId("pick-row").first().waitFor({ timeout: 15000 });
      out.upcoming = await page.getByTestId("pick-row").count();
      await shot("mypicks");
    } else {
      await login("login");
      await page.goto(base + "#/picks");
      for (const tab of ["Won", "Lost", "Void"]) {
        await page.getByRole("tab", { name: new RegExp("^" + tab) }).click();
        const n = await page.getByTestId("pick-row").count();
        if (n) { out.settled_tab = tab; out.settled_rows = n; break; }
      }
      await page.goto(base + "#/notifications");
      await page.getByTestId("notification").first().waitFor({ timeout: 15000 });
      out.notifications = await page.locator("[data-testid=notification] b").allTextContents();
      await shot("notifications");
      await page.getByTestId("notification").filter({ hasText: "Pick " }).first().click();
      await page.waitForURL(/#\/picks\/[\w-]+$/, { timeout: 15000 });
      await page.getByText("Selections (frozen when saved)").waitFor({ timeout: 15000 });
      await page.getByText("verified final score").first().waitFor({ timeout: 15000 });
      out.detail_text = (await page.locator("main").textContent()).replace(/\s+/g, " ").slice(0, 400);
      await shot("detail");
      await page.goto(base + "#/performance");
      await page.getByText("Settled picks").waitFor({ timeout: 15000 });
      out.performance_text = (await page.locator(".kpis").first().textContent()).replace(/\s+/g, " ");
      await shot("performance");
    }
  } catch (e) {
    out.failure = String(e && e.message || e);
    await shot("failure").catch(() => {});
  }
  await browser.close();
  console.log(JSON.stringify(out));
})();

import { chromium } from "playwright-core";
const browser = await chromium.launch({ channel: "chrome" });
try {
  for (const width of [1366, 390]) {
    const page = await browser.newPage({
      viewport: { width, height: width === 390 ? 844 : 800 },
    });
    page.on("pageerror", console.error);
    page.on("response", (r) => {
      if (r.status() >= 400) console.error(r.status(), r.url());
    });
    await page.goto("http://127.0.0.1:3000");
    await page.waitForSelector("#tags span", {
      timeout: 8000,
      state: "attached",
    });
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({ path: width + ".png" });
    await page.locator("#ideas button").first().click();
    await page.waitForSelector(".bot button", { timeout: 8000 });
    await page.locator(".bot button").click();
    await page
      .getByText("Order placed!", { exact: false })
      .waitFor({ timeout: 8000 });
    await page.close();
  }
} finally {
  await browser.close();
}

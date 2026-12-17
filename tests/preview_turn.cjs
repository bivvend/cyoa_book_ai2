// Optional browser regression: start --serve, install playwright-core locally,
// then run node --test tests/preview_turn.cjs with Chrome installed.
const test = require("node:test");
const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");

test("one choice, one forward turn, one landing", async t => {
  const browser = await chromium.launch({ channel: "chrome" });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 1366, height: 768 }, hasTouch: true });
  const origin = "http://127.0.0.1:8000";
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("console", message => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("request", request => {
    if (!request.url().startsWith(origin + "/preview") || request.method() !== "GET") {
      errors.push(request.url());
    }
  });
  await page.clock.install({ time: 0 });
  await page.goto(origin + "/preview", { waitUntil: "networkidle" });
  await page.clock.pauseAt(10000);
  const section = page.locator(".spread > article h1");
  const sheet = page.locator(".spread > aside");
  const buttons = page.locator(".spread > article button");
  const leaf = page.locator(".turn");
  const note = "The key opens the bell tower.";
  await page.evaluate(() => {
    window.landings = [];
    new MutationObserver(records => {
      for (const change of records) {
        for (const node of change.addedNodes) {
          if (node.matches("article")) window.landings.push(node.querySelector("h1").textContent);
        }
      }
    }).observe(document.querySelector(".spread"), { childList: true });
  });

  async function midway(from, to) {
    await leaf.waitFor({ state: "attached" });
    await page.clock.runFor(360);
    assert.equal(await leaf.count(), 1);
    assert.equal(await section.textContent(), from);
    assert.equal((await sheet.textContent()).includes(note), from === "8");
    assert.equal(await leaf.locator(".roll h1").first().textContent(), to);
    assert.equal(await leaf.locator("[id]").count(), 0);
    assert.ok(await leaf.evaluate(el => el.inert && el.ariaHidden === "true"));
  }

  const expected = [];
  async function landed(to) {
    await page.clock.fastForward(1000);
    await page.locator(".spread:not([inert])").waitFor();
    expected.push(to);
    assert.deepEqual(await page.evaluate(() => window.landings), expected);
    assert.equal(await leaf.count(), 0);
    assert.equal(await page.locator(".page").count(), 2);
    assert.ok(await section.evaluate(el => el === document.activeElement));
    assert.equal((await sheet.textContent()).includes(note), to === "8");
  }

  // Exercise the lock before image decode as well as during motion.
  await buttons.last().evaluate(button => { button.click(); button.click(); });
  await midway("17", "8");
  await buttons.first().evaluate(button => button.click());
  await landed("8");

  await page.keyboard.press("Tab");
  await page.keyboard.down("Enter");
  await page.keyboard.down("Enter");
  await page.keyboard.up("Enter");
  await midway("8", "17");
  await landed("17");

  const original = await sheet.elementHandle();
  await buttons.first().tap();
  await midway("17", "31");
  await page.setViewportSize({ width: 1024, height: 768 });
  // Chromium dispatches the native resize asynchronously, outside the
  // simulated frame clock. The turn must settle while that clock is paused.
  await leaf.waitFor({ state: "detached", timeout: 3000 });
  await landed("31");
  assert.ok(await original.evaluate(el => el.isConnected));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await buttons.first().click();
  await section.filter({ hasText: "17" }).waitFor();
  await landed("17");
  assert.ok(await original.evaluate(el => el.isConnected));
  assert.deepEqual(errors, []);
});

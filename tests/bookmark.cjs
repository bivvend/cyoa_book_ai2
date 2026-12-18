// Run against --serve for a rules-enabled adventure. No story choice reaches the server.
const test = require("node:test");
const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");
const url = "http://127.0.0.1:8000/play";

test("the anchored bookmark turns both ways and restores the reader's place", async t => {
  const browser = await chromium.launch({ channel: "chrome" });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 1366, height: 768 }, hasTouch: true });
  page.setDefaultTimeout(6000);
  const errors = [], calls = [];
  page.on("pageerror", error => errors.push(error.message));
  const character = {
    stats: { Focus: { current: 7, initial: 9 } },
    equipment: Array.from({ length: 24 }, (_, i) => "Equipment " + i),
    notes: Array.from({ length: 32 }, (_, i) => "Note " + i),
  };
  const view = { revision: 0, section: "start", paragraphs: ["Start"],
    ended: false, choices: [{ id: "start:1", text: "Go on." }], character };
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path.startsWith("/api/illustrations/")) return route.continue();
    calls.push(path);
    if (path === "/api/sheet") return route.fulfill({ json: character });
    if (path === "/api/choice") {
      view.revision++;
      view.section = "later";
      view.paragraphs = Array(25).fill("A long passage of text.");
      view.choices = [{ id: "later:2", text: "Win the fight." }];
    }
    return route.fulfill({ json: view });
  });
  await page.clock.install({ time: 0 });
  await page.goto(url, { waitUntil: "networkidle" });
  await page.clock.pauseAt(10000);
  const ribbon = page.locator(".bookmark");
  if (!await ribbon.count()) return t.skip("Serve an adventure with combat.json");
  const phase = () => page.locator("main").getAttribute("data-phase");
  const turn = page.locator(".turn");
  const rules = page.locator(".spread > .rules .ink");
  const clickTwice = el => el.evaluate(node => { node.click(); node.click(); });
  assert.equal(await ribbon.isVisible(), false);
  await page.locator(".ruby").tap();
  await page.clock.runFor(3000);
  const spot = await ribbon.boundingBox();
  const book = await page.locator(".book").boundingBox();
  assert.ok(spot.y < book.y + book.height && spot.y + spot.height <= 768 && spot.width >= 44);
  await ribbon.focus();
  await page.keyboard.press("Enter");
  await turn.waitFor();
  await page.clock.runFor(320);
  assert.deepEqual(await ribbon.boundingBox(), spot);
  assert.ok(await ribbon.isDisabled());
  await clickTwice(ribbon);
  await page.clock.runFor(800);
  assert.equal(await phase(), "rules");
  assert.equal(await ribbon.innerText(), "Return");
  assert.ok(await rules.evaluate(el => document.activeElement === el && !el.scrollTop));
  await rules.evaluate(el => el.scrollTop = el.scrollHeight);
  const offset = await rules.evaluate(el => el.scrollTop);
  await clickTwice(ribbon);
  await turn.waitFor();
  await page.clock.runFor(300);
  assert.equal(await phase(), "returning");
  assert.deepEqual(await ribbon.boundingBox(), spot);
  assert.equal(await turn.locator(".roll .ink").first().evaluate(el => el.scrollTop), offset);
  await page.clock.runFor(800);
  assert.equal(await phase(), "title");
  assert.deepEqual(calls, ["/api/sheet"]);
  assert.equal(await ribbon.innerText(), "Rules");

  await page.setViewportSize({ width: 1024, height: 768 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.locator(".begin").tap();
  await page.locator(".choice").first().tap();
  await page.locator(".spread:not([inert])").waitFor();
  const story = page.locator(".narrative .ink");
  const notes = page.locator(".notes");
  await story.evaluate(el => el.scrollTop = 150);
  await page.getByRole("tab", { name: "Notes" }).tap();
  await notes.evaluate(el => el.scrollTop = 190);
  await ribbon.tap();
  assert.equal(await phase(), "rules");
  assert.equal(await rules.evaluate(el => el.scrollTop), 0);
  await rules.evaluate(el => el.scrollTop = el.scrollHeight);
  assert.equal(await notes.evaluate(el => el.scrollTop), 190);
  assert.equal(await page.evaluate(() => scrollY), 0);
  await notes.evaluate(el => el.scrollTop = 0);
  await page.getByRole("tab", { name: "Character" }).tap();
  await ribbon.tap();
  assert.equal(await phase(), "title");
  assert.equal(await page.locator(".begin").innerText(), "Continue the adventure");
  await page.locator(".begin").tap();
  await page.locator('[data-phase="reading"]').waitFor();
  assert.equal(await story.evaluate(el => el.scrollTop), 150);
  assert.equal(await page.getByRole("tab", { selected: true }).innerText(), "Notes");
  assert.equal(await notes.evaluate(el => el.scrollTop), 190);
  assert.deepEqual(calls, ["/api/sheet", "/api/game", "/api/choice", "/api/game"]);
  assert.deepEqual(errors, []);
});

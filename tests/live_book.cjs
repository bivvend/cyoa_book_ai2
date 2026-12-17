// With --serve running and playwright-core installed: node --test tests/live_book.cjs
// Intercept every API request so this test cannot advance the user's session.
const test = require("node:test");
const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");

test("live book submits once, lands once and only reads to recover", async t => {
  const browser = await chromium.launch({ channel: "chrome" });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 1024, height: 768 }, hasTouch: true });
  page.setDefaultTimeout(5000);
  const requests = [];
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const view = {
    revision: 5, section: "S01_test", ended: false, pending: false,
    paragraphs: ["Some **bold**, *italic* and ___both___. <img src=x>", ...Array(12).fill("More prose.")],
    illustration: "/api/illustrations/missing",
    choices: [{ id: "S01_test:3", text: "Try the door." }],
    character: { stats: { SKILL: { current: 9 } }, equipment: ["Rope"], notes: ["Secret note"] },
  };
  let offline = true;
  let result = "accept";
  await page.route("**/api/**", async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === view.illustration) return route.fulfill({ status: 404 });
    requests.push([path, request.postDataJSON()]);
    if (path === "/api/choice") {
      if (result === "stale") return route.fulfill({ status: 409 });
      if (result === "reject") return route.fulfill({ status: 400 });
      ++view.revision;
      if (result === "lost") {
        offline = true;
        return route.abort();
      }
    }
    if (offline) return route.abort();
    return route.fulfill({ json: view });
  });

  const retry = page.getByRole("button", { name: "Retry" });
  const choice = page.locator(".spread > article .choice");
  const sheet = page.locator(".spread > aside");
  const read = () => page.locator(".spread:not([inert]) > article h1").waitFor();
  const posts = () => requests.filter(([path]) => path === "/api/choice").map(([, body]) => body);
  await page.goto("http://127.0.0.1:8000/play");
  await retry.waitFor();
  offline = false;
  await retry.click();
  await read();
  await page.waitForLoadState("networkidle");
  assert.equal(await page.locator("img").count(), 0);
  assert.equal(await page.locator("strong em").innerText(), "both");
  assert.match(await page.locator("p").first().innerText(), /<img src=x>/);
  assert.deepEqual(posts(), []);
  assert.equal(await sheet.innerText(), "Adventure Sheet");
  const firstNumber = await page.locator("h1").innerText();
  assert.match(firstNumber, /^\d+$/);

  await page.evaluate(() => {
    window.turns = 0;
    new MutationObserver(changes => {
      for (const change of changes) {
        for (const node of change.addedNodes) if (node.matches(".turn")) ++window.turns;
      }
    }).observe(document.querySelector(".spread"), { childList: true });
  });
  view.illustration = null;
  await choice.dblclick();
  await page.locator(".turn").waitFor({ state: "attached" });
  assert.equal(await page.locator(".turn .sheet .hand, .turn img").count(), 0);
  assert.equal(await page.locator(".turn .roll h1").first().textContent(), firstNumber);
  await read();
  assert.equal(await page.locator("h1").innerText(), firstNumber);
  assert.deepEqual(posts(), [{ choice_id: "S01_test:3", revision: 5 }]);
  assert.equal(await page.locator("article .ink").evaluate(el => el.scrollTop), 0);
  assert.equal(await page.evaluate(() => document.activeElement.tagName), "H1");

  // Changed elsewhere: the previous choices must not be replayed.
  ++view.revision;
  view.section = "S01_elsewhere";
  result = "stale";
  await choice.tap();
  await read();
  const otherNumber = await page.locator("h1").innerText();
  assert.match(otherNumber, /^\d+$/);
  assert.equal(requests.at(-1)[0], "/api/game");
  result = "reject";
  await choice.click();
  await read();
  assert.equal(requests.at(-1)[0], "/api/game");

  result = "lost";
  await choice.click();
  await retry.waitFor();
  assert.ok(await choice.isDisabled());
  assert.equal(await page.locator("h1").innerText(), otherNumber);
  assert.equal(requests.at(-1)[0], "/api/game");
  offline = false;
  view.choices = [];
  await retry.click();
  await read();
  assert.ok((await page.locator("article").innerText()).includes(`No actions available in section ${otherNumber}.`));
  assert.deepEqual(posts().map(body => body.revision), [5, 6, 7, 7]);
  assert.equal(await page.evaluate(() => window.turns), 1);
  view.ended = true;
  view.paragraphs = ["**The End**"];
  await page.reload();
  await read();
  assert.equal(await page.locator("article p").innerText(), "The End");
  assert.equal(await page.locator("h1").innerText(), otherNumber);
  assert.equal(await page.locator("button").count(), 0);
  assert.equal(posts().length, 4);
  // Reduced motion can finish before the second click of a double-click.
  await page.emulateMedia({ reducedMotion: "reduce" });
  result = "accept";
  view.ended = false;
  view.paragraphs = ["Here again."];
  view.choices = [{ id: "S01_elsewhere:1", text: "Look again." }];
  await page.reload();
  await choice.dblclick({ delay: 80 });
  await read();
  assert.equal(posts().length, 5);
  assert.deepEqual(errors, []);
});

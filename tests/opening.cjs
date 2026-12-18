// Run with --serve, Chrome and playwright-core. This test never posts a choice.
const test = require("node:test");
const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");
const url = "http://127.0.0.1:8000/play";

test("cover, title and first paper leaf are separate and read-only", async t => {
  const browser = await chromium.launch({ channel: "chrome" });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 1366, height: 768 }, hasTouch: true });
  const game = async () => (await page.request.get(new URL("/api/game", url).href)).json();
  const before = await game();
  const requests = [];
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/**", route => {
    const request = route.request();
    if (!request.url().includes("/illustrations/")) requests.push(request.method());
    return request.method() === "GET" ? route.continue() : route.abort();
  });
  await page.clock.install({ time: 0 });
  await page.goto(url, { waitUntil: "networkidle" });
  await page.clock.pauseAt(10000);
  const phase = () => page.locator("main").getAttribute("data-phase");
  const ruby = page.getByRole("button", { name: /^Open / });
  await ruby.waitFor();
  assert.equal(await phase(), "closed");
  assert.equal(await page.getByRole("button").count(), 1);
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await page.clock.runFor(1350);
  assert.equal(await phase(), "opening");
  await page.evaluate(() => {
    document.querySelector(".ruby").click();
    document.querySelector(".begin").click();
  });
  await page.clock.runFor(1500);
  await page.clock.fastForward(60000);
  assert.equal(await phase(), "title");
  assert.equal(await page.locator(".begin").evaluate(el => el === document.activeElement), true);
  assert.equal(await page.locator(".sheet").isVisible(), false);
  assert.deepEqual(requests, []);
  await page.keyboard.press("Space");
  await page.locator(".turn").waitFor({ state: "attached" });
  await page.clock.runFor(290);
  assert.equal(await phase(), "turning");
  assert.equal(await page.locator(".turn .title-leaf").count(), 4);
  assert.equal(await page.locator(".turn .roll article").count(), 4);
  const labels = before.character.items?.map(i => i.counted ? i.quantity + " " + i.label : i.label);
  assert.deepEqual(await page.locator(".spread .equipment li").allTextContents(), labels ?? before.character.equipment);
  await page.locator(".book > .title-leaf .begin").evaluate(el => el.click());
  await page.clock.runFor(1000);
  assert.equal(await phase(), "reading");
  assert.equal(await page.evaluate(() => document.activeElement.tagName), "H1");
  assert.deepEqual(requests, ["GET"]);
  assert.deepEqual(await game(), before);
  await page.reload();
  await page.locator('[data-phase="reading"]').waitFor();
  assert.deepEqual(requests, ["GET", "GET"]);
  assert.deepEqual(await game(), before);
  assert.deepEqual(errors, []);
});

test("different session, missing emblem, long title, touch and interrupted motion", async t => {
  const browser = await chromium.launch({ channel: "chrome" });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 1024, height: 768 }, hasTouch: true });
  const title = "Chimewake: The Keeper’s Last Voyage Beyond the Seven Wandering Clouds";
  const info = { title, session: "new", adventure: "other", progress: true, emblem: "/missing.png", endpaper: "/missing.png" };
  await page.route(url, async route => {
    const response = await route.fetch();
    const body = (await response.text()).replace(/data-cover="[^"]*"/,
      'data-cover="' + JSON.stringify(info).replaceAll('"', "&quot;") + '"');
    await route.fulfill({ response, body });
  });
  await page.addInitScript(() => sessionStorage.setItem("gamebook.reader", '["other","old"]'));
  await page.goto(url, { waitUntil: "networkidle" });
  assert.equal(await page.locator(".stamp").innerText(), "C");
  assert.equal(await page.locator(".rosette").textContent(), "C");
  assert.equal(await page.locator(".teaser").textContent(), "");
  for (const heading of await page.locator(".lettering h1").all()) {
    assert.equal(await heading.getAttribute("aria-label"), title);
    assert.ok(await heading.evaluate(el => el.scrollWidth <= el.clientWidth &&
      el.offsetHeight - 2 * parseFloat(getComputedStyle(el).paddingTop) <= el.parentElement.clientHeight));
  }
  await page.getByRole("button", { name: "Open " + title }).tap();
  await page.setViewportSize({ width: 1100, height: 740 });
  await page.locator('[data-phase="title"]').waitFor();
  await page.getByRole("button", { name: "Continue the adventure" }).waitFor();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.locator(".begin").tap();
  await page.locator('[data-phase="reading"]').waitFor();
  assert.equal(await page.locator(".turn").count(), 0);
  await page.reload();
  await page.locator(".ruby").tap();
  assert.equal(await page.locator("main").getAttribute("data-phase"), "title");
});

test("inside cover frames the whole image without a monogram or lettering", async t => {
  const browser = await chromium.launch({ channel: "chrome" });
  t.after(() => browser.close());
  const page = await browser.newPage({ reducedMotion: "reduce" });
  const info = { title: "A Night at Sea", endpaper: "/preview/assets/cover.webp" };
  await page.route(url, async route => {
    const response = await route.fetch();
    const body = (await response.text()).replace(/data-cover="[^"]*"/,
      'data-cover="' + JSON.stringify(info).replaceAll('"', "&quot;") + '"');
    await route.fulfill({ response, body });
  });
  for (const [width, height] of [[1366, 768], [1024, 768]]) {
    await page.setViewportSize({ width, height });
    await page.goto(url);
    await page.locator(".ruby").click();
    const art = page.locator(".endpaper .frame > img");
    await art.waitFor();
    assert.equal(await page.locator(".rosette").count(), 0);
    assert.equal(await page.locator(".endpaper").textContent().then(text => text.trim()), "");
    assert.ok(await art.evaluate(img => {
      const rect = img.getBoundingClientRect();
      const board = img.closest(".endpaper").getBoundingClientRect();
      return Math.abs(rect.width / rect.height - img.naturalWidth / img.naturalHeight) < .002 &&
        rect.height > board.height * .7 && rect.top > board.top && rect.bottom < board.bottom &&
        rect.left > board.left && rect.right < board.right;
    }));
  }
});

test("a cached pre-cover script cannot hide the book; failed imports offer a reload", async t => {
  const browser = await chromium.launch({ channel: "chrome" });
  t.after(() => browser.close());
  const page = await browser.newPage();
  page.setDefaultTimeout(7000);
  await page.route("**/preview/assets/book.js", route =>
    route.fulfill({ contentType: "text/javascript", body: "// stale player" }));
  await page.route("**/opening.js", route => route.abort(), { times: 1 });
  await page.goto(url);
  const reload = page.getByRole("link", { name: "Reload the book" });
  await reload.click();
  await page.getByRole("button", { name: /^Open / }).waitFor();
  assert.equal(await reload.isVisible(), false);
});

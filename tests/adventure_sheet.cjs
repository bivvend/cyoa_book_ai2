// Run alongside preview_turn.cjs. Replace only the isolated preview's data module.
const test = require("node:test");
const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");

test("the turning leaf retains the selected journal and both scroll positions", async t => {
  const browser = await chromium.launch({ channel: "chrome" });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 1366, height: 768 }, hasTouch: true });
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", request => {
    if (request.url().includes("/api/")) errors.push(request.url());
  });
  const gear = Array.from({ length: 40 }, (_, i) => `Bundle ${i + 1}: rope and a spare lantern`);
  gear[1] = "A very long name " + "x".repeat(150);
  const notes = Array.from({ length: 100 }, (_, i) => `Day ${i + 1}. The watch changes at midnight.`);
  notes[49] = "The north gate is locked.\n\n" + "Follow the river towards the old mill. ".repeat(40) + "End of entry.";
  const sample = {
    section: "17", paragraphs: Array(24).fill("The wind rises over the mountain."),
    choices: [{ id: "17:1", text: "Continue" }], ended: false,
    character: { stats: { SKILL: { current: 0, initial: 9 } }, equipment: gear, notes },
  };
  await page.route("**/assets/preview.js", route => route.fulfill({
    contentType: "text/javascript",
    body: `const view = ${JSON.stringify(sample)};
      export function read() { return view; }
      let moved = false;
      export function select() {
        if (moved) return {...view, character: {stats: {}, equipment: ["Lantern"], notes: []}};
        moved = true;
        return {...view, section: "18", character: {...view.character,
          notes: [...view.character.notes, "New on landing."]}};
      }`,
  }));
  await page.clock.install({ time: 0 });
  await page.goto("http://127.0.0.1:8000/preview", { waitUntil: "networkidle" });
  await page.clock.pauseAt(10000);
  const sheet = page.locator(".spread > aside");
  const equipment = sheet.locator(".equipment");
  const journal = sheet.locator(".notes");
  const left = page.locator(".spread > article .ink");
  const selected = sheet.getByRole("tab", { selected: true });
  const offset = list => list.evaluate(el => el.scrollTop);
  const halfway = list => list.evaluate(el => el.scrollTop = Math.floor((el.scrollHeight - el.clientHeight) / 2));
  async function checkList(list, expected) {
    assert.deepEqual(await list.locator("li").allTextContents(), expected);
    assert.equal(await offset(list), 0);
    assert.ok(await list.evaluate(el => el.scrollWidth === el.clientWidth && el.scrollHeight > el.clientHeight));
    assert.ok(await list.evaluate(el => {
      const top = el.firstElementChild.getBoundingClientRect().top;
      el.scrollTop = el.scrollHeight;
      const box = el.getBoundingClientRect();
      return Math.abs(top - box.top) < 1 && el.lastElementChild.getBoundingClientRect().bottom <= box.bottom + 1;
    }));
    return halfway(list);
  }
  const leftY = await halfway(left);
  assert.ok(leftY > 0);
  const stats = await sheet.locator(".scores").boundingBox();
  const gearY = await checkList(equipment, gear);
  assert.deepEqual(await sheet.locator(".scores").boundingBox(), stats);
  await selected.focus();
  await page.keyboard.press("ArrowRight");
  assert.equal(await selected.innerText(), "Notes");
  await page.keyboard.press("Tab");
  assert.ok(await journal.evaluate(el => document.activeElement === el));
  const notesY = await checkList(journal, notes);
  for (let i = 0; i < 2; ++i) {
    await selected.press("ArrowLeft");
    assert.equal(await offset(equipment), gearY);
    await selected.press("ArrowRight");
    assert.equal(await offset(journal), notesY);
    assert.equal(await offset(left), leftY);
  }

  await page.locator(".choice").evaluate(el => el.click());
  await page.locator(".turn").waitFor({ state: "attached" });
  await page.clock.runFor(360);
  assert.equal(await page.locator(".turn [id]").count(), 0);
  assert.ok(await page.locator(".turn").evaluate(el => el.inert && el.ariaHidden === "true"));
  const copies = await page.locator("aside").evaluateAll(sheets => sheets.map(el => [
    el.querySelector('[aria-selected="true"]').textContent, el.querySelector(".notes").scrollTop,
    el.querySelector(".equipment").scrollTop, el.querySelector(".notes").childElementCount,
  ]));
  assert.deepEqual(copies, Array(4).fill(["Notes", notesY, gearY, 100]));
  await page.clock.fastForward(1000);
  await page.locator(".spread:not([inert])").waitFor();
  assert.equal(await selected.innerText(), "Notes");
  assert.equal(await offset(journal), notesY);
  assert.equal(await journal.locator("li").last().textContent(), "New on landing.");
  assert.equal(await page.getByRole("tab").count(), 2);
  await selected.press("Home");
  assert.equal(await offset(equipment), gearY);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.locator(".choice").click();
  assert.equal(await page.locator(".turn").count(), 0);
  assert.equal(await offset(equipment), 0);
  assert.equal(await equipment.innerText(), "Lantern");
  await selected.press("End");
  assert.equal(await offset(journal), 0);
  assert.equal(await journal.locator("li").count(), 0);
  assert.deepEqual(errors, []);
});

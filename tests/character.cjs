// Run with python tests/sheet_build.py, not against a reader's save.
const test = require("node:test");
const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");

test("live sheet actions preserve the book, focus and independent scrollports", async t => {
  if (!process.env.SHEET_TEST_URL) return t.skip("Run via python tests/sheet_build.py with a disposable session");
  const browser = await chromium.launch({ channel: "chrome" });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport:{width:1440, height:960}, hasTouch:true, reducedMotion:"reduce" });
  page.setDefaultTimeout(4500);
  const base = process.env.SHEET_TEST_URL;
  const view = async () => (await page.request.get(base + "/api/game")).json();
  const errors = [], posts = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", r => { if (r.url().endsWith("/api/action")) posts.push(r.postDataJSON()); });
  const shot = async name => {
    if (process.env.SHEET_SHOTS) {
      await page.mouse.move(0,0);
      await page.waitForTimeout(350); // Let Chrome clear its transient touch highlight.
      await page.screenshot({path:process.env.SHEET_SHOTS + "/" + name + ".png"});
    }
  };
  const control = id => page.locator('.spread > .sheet [data-control="' + id + '"]');
  const dialog = page.locator("dialog");
  const input = dialog.locator("input");
  const confirm = dialog.locator("[type=submit]");
  const idle = () => page.locator('[data-phase="reading"] .spread:not([inert])').waitFor();
  const focus = () => page.evaluate(() => document.activeElement.dataset.control);
  const act = async (id, method="click") => {
    const reply = page.waitForResponse(r => r.url().endsWith("/api/action"));
    await control(id)[method]();
    assert.equal((await reply).status(), 200);
    await idle();
  };
  const accept = async () => {
    const reply = page.waitForResponse(r => r.url().endsWith("/api/action"));
    await confirm.click();
    assert.equal((await reply).status(), 200);
    await idle();
  };
  const reduce = async n => {
    await control("endurance").tap();
    await input.fill(String(n));
    await accept();
  };
  await page.goto(base + "/play", {waitUntil:"networkidle"});
  await page.locator(".ruby").tap();
  await page.locator(".begin").tap();
  await idle();
  await page.evaluate(() => document.fonts.ready);
  assert.equal(await page.locator(".ink-equipped").count(), 3);
  assert.equal(await control("skill").count(), 0);
  assert.equal(await control("coins").count(), 0);
  await control("cakes").tap();
  assert.match(await dialog.innerText(), /already full/);
  assert.equal(await confirm.isVisible(), false);
  await page.keyboard.press("Escape");
  await dialog.waitFor({state:"hidden"});
  assert.equal(await focus(), "cakes");
  await control("endurance").focus();
  await page.keyboard.press("Tab");
  assert.equal(await page.locator(".control-tip").textContent(), "Reduce FORTUNE");
  await control("endurance").press("Enter");
  assert.equal(await input.inputValue(),"1");
  for (const bad of ["0","-1","1.5","21",""]) {
    await input.fill(bad);
    assert.ok(await confirm.isDisabled());
  }
  await page.keyboard.press("Escape");
  await dialog.waitFor({state:"hidden"});
  assert.equal(await focus(), "endurance");
  assert.equal(posts.length,0);
  await control("endurance").tap();
  await input.fill("4");
  assert.match(await dialog.innerText(),/20 → 16/);
  await shot("sheet-reduce");
  await accept();
  await shot("sheet-armour");
  await control("cakes").tap();
  assert.match(await dialog.innerText(),/16 → 20/);
  assert.match(await dialog.innerText(),/2 remaining/);
  await shot("sheet-food");
  await dialog.getByText("Cancel").tap();
  await dialog.waitFor({state:"hidden"});
  assert.equal(posts.length,1);
  const before = await view();
  await page.locator(".bookmark").tap();
  await page.locator('[data-phase="rules"]').waitFor();
  assert.equal(await page.locator(".sheet [data-control]:enabled").count(),0);
  await control("axe").evaluate(el=>el.click());
  await page.locator(".bookmark").press("Enter");
  await page.locator(".begin").tap();
  await idle();
  assert.deepEqual(await view(),before);

  const original = await page.locator(".narrative").elementHandle();
  await act("axe","dblclick");
  assert.equal(posts.length,2);
  assert.equal(await focus(),"axe");
  assert.equal(await control("axe").locator(".ink-unequip").count(),1);
  assert.equal(await control("sabre").locator(".ink-equip").count(),1);
  assert.deepEqual((await view()).character.equipped,{weapon:"axe",armour:["cap","coat"]});
  await act("coat","tap");
  assert.deepEqual((await view()).character.equipped.armour,["cap"]);
  await control("coat").press("Enter");
  await idle();
  await control("cakes").press("Enter");
  await accept();
  await reduce(2);
  await control("cakes").tap();
  assert.match(await dialog.innerText(),/18 → 20/);
  await accept();
  assert.equal(await page.getByText("Give the boy an oatcake.").count(),0);
  assert.equal(await focus(),"cap");
  assert.equal(await original.evaluate(el => el.isConnected),true);
  assert.equal((await view()).character.stats.ENDURANCE.current,20);

  // Another client moves first. Then lose the response to an accepted action.
  await page.request.post(base+"/api/action",{data:{action:"unequip",id:"cap",revision:(await view()).revision}});
  const n = posts.length;
  const stale = page.waitForResponse(r=>r.status()===409);
  await control("coat").tap();
  await stale;
  await idle();
  assert.equal(await control("cap").locator(".ink-equip").count(),1);
  await page.route("**/api/action", async route => {
    await route.fetch();
    await route.abort();
  },{times:1});
  await control("cap").tap();
  await idle();
  assert.equal(posts.length,n+2);
  assert.equal(await control("cap").locator(".ink-unequip").count(),1);
  await page.setViewportSize({width:1024,height:768});
  await page.getByText("Gather supplies from the boathouse.").tap();
  await idle();
  const list = page.locator(".equipment");
  const story = page.locator(".narrative .ink");
  await list.evaluate(el=>el.scrollTop=el.scrollHeight);
  await story.evaluate(el=>el.scrollTop=90);
  const offsets = async () => Promise.all([list,story].map(el=>el.evaluate(x=>x.scrollTop)));
  const saved = await offsets();
  assert.ok(saved.every(n=>n>0));
  await act("helm","tap");
  assert.deepEqual(await offsets(),saved);
  assert.deepEqual((await view()).character.equipped.armour,["cap","coat","helm"]);
  await page.reload();
  await idle();
  assert.equal(await page.locator(".ink-equipped").count(), 4);
  assert.deepEqual(errors,[]);
});

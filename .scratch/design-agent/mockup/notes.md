<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Design check mock-up

Open [index.html](index.html) in Chromium. The mock-up uses example figures and a local example project. The illustrated harbour is the existing GridSpine port artwork. The page is self-contained.

| Try | What to check |
| --- | --- |
| Ask either suggested question or try **Reach 3 hours of loss of load a year** | The right-hand assistant offers one editable approval. A goal accepts hours or percent. A blank goal explains why Start is disabled at the field and at Start. The 8 h example reaches the goal. The 3 h example misses it. |
| Start a design check | In the accelerated example, the progress bar and candidate chart advance on their own. The later steps show their names, time remaining and time since the last update. The approval tells you that the real check stops if someone changes the project. The example estimate is about 3 h, with a 12 h ceiling. |
| Review more battery space | The active check keeps its approved limits. A new approval is required to run with an extra 20 m². You can keep the original limit. |
| Use the checked design | Inspect the labelled new battery on the harbour image. Confirm use to add it to the example project. Undo restores the previous project, including after a reload. |
| Compare scenarios | From the harbour page or the assistant, ask **Try the battery with 2, 6 and 8 hours**. Reorder the three scenarios before approving the set once. The chart and table compare them with the unchanged 4 h base case. The last approved comparison stays available while you edit a new draft. |
| Open Review screens | Inspect the working, failed, stopped, deadline, project-changed and undecided states. The reviewer controls can advance an example step or simulate another editor changing the project. Guided hides the project menu. Expert adds technical detail. |

The design and scenario results are illustrative. In the app, a result can be used only after the fixed design passes its independent reliability and grid checks. The mock-up uses local storage to resume from the last shown step. Undo during a later check restores the project and stops that check.

<details>
<summary>Re-run the browser regression probes</summary>

Serve this directory on loopback and copy the script below into a Node project with Playwright. Run it with the URL of `index.html` as its first argument. Set `CHROMIUM_EXECUTABLE` when using an installed system Chromium.

```js
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE, args:['--no-sandbox']});
  const results = [];
  const button = (p, name) => p.getByRole('button', {name, exact:true});
  const review = (p, name) => p.locator('#reviewer').getByRole('button', {name,exact:true});
  async function check(name, fn) {
    const context = await browser.newContext({viewport:{width:1280,height:960}});
    const p = await context.newPage();
    p.setDefaultTimeout(4500);
    try {
      await p.goto(process.argv[2]);
      await fn(p);
      results.push(true); console.log('PASS',name);
    } catch(e) {
      results.push(false); console.log('FAIL',name,String(e.message).split('\n')[0]);
    } finally { await context.close(); }
  }
  async function ask(p, text) {
    await p.locator('#request').fill(text);
    await button(p,'Review what to check').click();
  }
  async function preview(p,name) {
    await button(p,'Review screens').click();
    await review(p,name).click();
  }
  await check('Guided hides the project menu and places composer in the right assistant', async p => {
    assert.equal(await p.getByRole('navigation',{name:'Project pages'}).isVisible(),false);
    assert.equal(await p.getByRole('complementary',{name:'Assistant panel'}).locator('#ask').count(),1);
  });
  await check('all starter questions enter runnable approvals', async p => {
    for (const key of ['cost','reliability']) {
      await p.locator('[data-example="'+key+'"]').click();
      await button(p,'Review what to check').click();
      assert.equal(await button(p,'Start').isEnabled(),true);
      await button(p,'Back to assistant').click();
    }
    assert.equal(await p.locator('[data-example="grid"]').count(),0);
  });
  await check('hours are read from the example and editable as percent', async p => {
    await ask(p,'Reach 3 hours of loss of load a year');
    assert.match(await p.locator('#annual-hours').innerText(),/3 h a year/);
    assert.equal(await button(p,'Start').isEnabled(),true);
    await p.locator('#reliability').fill('99%');
    assert.match(await p.locator('#annual-hours').innerText(),/87.6 h a year/);
  });
  await check('missing reliability is explained at the field and Start', async p => {
    await ask(p,'Check whether the load that must stay on can run without the grid.');
    assert.equal(await button(p,'Start').isEnabled(),false);
    assert.match(await p.locator('#reliability').getAttribute('aria-describedby'),/goal-error/);
    assert.equal(await p.getByText('Enter your reliability goal to start.',{exact:true}).count(),2);
  });
  await check('12 h ceiling and changed-project rule appear on approval', async p => {
    await p.locator('[data-example="reliability"]').click();
    await button(p,'Review what to check').click();
    assert.equal(await p.locator('aside #approval').count(),1);
    assert.equal(await p.locator('#time').getAttribute('max'),'12');
    assert.match(await p.locator('#approval').innerText(),/changes the project, the check stops/);
  });
  await check('search starts a changing progress bar, with no Pause or normal Next step', async p => {
    await p.clock.install();
    await p.locator('[data-example="reliability"]').click();
    await button(p,'Review what to check').click();
    await button(p,'Start').click();
    const start = Number(await p.locator('progress').getAttribute('value',{timeout:4500}));
    await p.clock.runFor(5000);
    assert.ok(Number(await p.locator('progress').getAttribute('value')) > start);
    assert.equal(await button(p,'Pause').count(),0);
    assert.equal(await button(p,'Next step').isVisible(),false);
    assert.match(await p.locator('main').innerText(),/Last update|since the last update/);
    assert.ok(await p.locator('main svg circle[data-design]').count() > 0);
  });
  await check('space expansion prompts new approval without changing the site', async p => {
    await preview(p,'Question');
    assert.equal(await p.locator('aside').getByText('Can the battery use more space?',{exact:true}).count(),1);
    await button(p,'Review more space').click();
    assert.equal(await p.locator('aside #approval').count(),1);
    assert.match(await p.locator('#changes').inputValue(),/20 m²/);
    assert.equal(await p.getByText('Base case · Example figures',{exact:true}).isVisible(),true);
  });
  await check('checked result has a labelled site, green goal bar, and actual Undo', async p => {
    await preview(p,'Checked design');
    assert.equal(await p.getByRole('heading',{name:'The harbour stays supplied with one new battery'}).isVisible(),true);
    assert.equal(await p.getByRole('img',{name:/harbour site/}).isVisible(),true);
    assert.equal(await p.locator('.bar.goal-met').count(),1);
    await button(p,'Use this design').click();
    await button(p,'Confirm use in this example').click();
    assert.equal(await p.getByText('Base case · New battery added',{exact:true}).isVisible(),true);
    await button(p,'Undo').click();
    assert.equal(await p.getByText('Base case · Example figures',{exact:true}).isVisible(),true);
    await button(p,'Use this design').click();
    await button(p,'Confirm use in this example').click();
    await button(p,'See current result').click();
    await button(p,'Find a better design').click();
    await button(p,'Start').click();
    await button(p,'Undo last use').click();
    assert.equal(await p.getByRole('heading',{name:'The project changed'}).isVisible(),true);
    assert.equal(await p.getByText('Base case · Example figures',{exact:true}).isVisible(),true);
  });
  await check('scenario request → one approval with editable order → base chart and table', async p => {
    await button(p,'Compare scenarios').click();
    assert.equal(await p.locator('#request').inputValue(),'Try the battery with 2, 6 and 8 hours');
    await button(p,'Review what to check').click();
    assert.equal(await p.locator('aside #scenario-approval').count(),1);
    await button(p,'Move 6 h earlier').click();
    assert.deepEqual(await p.locator('#scenario-approval ol li strong').allInnerTexts(),['6 h','2 h','8 h']);
    await button(p,'Approve and compare').click();
    assert.deepEqual(await p.locator('main tbody tr th').allInnerTexts(),['Base case · 4 h','Scenario · 6 h','Scenario · 2 h','Scenario · 8 h']);
    assert.equal(await p.getByRole('figure',{name:'Scenario reliability comparison'}).isVisible(),true);
    assert.equal(await p.getByText('Base case · Example figures',{exact:true}).isVisible(),true);
  });
  await check('an approved scenario comparison survives an abandoned draft and reload', async p => {
    const reviewComparison = async () => {
      await button(p,'Compare scenarios').click();
      await button(p,'Review what to check').click();
    };
    const comparedOrder = () => p.locator('main tbody tr th').allInnerTexts();
    const previousOrder = ['Base case · 4 h','Scenario · 6 h','Scenario · 2 h','Scenario · 8 h'];

    await reviewComparison();
    await button(p,'Move 6 h earlier').click();
    await button(p,'Approve and compare').click();
    assert.deepEqual(await comparedOrder(),previousOrder);

    await reviewComparison();
    await button(p,'Move 8 h earlier').click();
    await p.getByRole('radio',{name:'Side by side'}).check();
    await p.reload();
    assert.deepEqual(await p.locator('#scenario-approval ol li strong').allInnerTexts(),['2 h','8 h','6 h']);
    assert.equal(await p.getByRole('radio',{name:'Side by side'}).isChecked(),true);
    assert.equal(await button(p,'Open scenario comparison').isVisible(),true);
    await button(p,'Back to assistant').click();
    await p.reload();
    assert.equal(await button(p,'Open scenario comparison').isVisible(),true);
    await button(p,'Open scenario comparison').click();
    assert.deepEqual(await comparedOrder(),previousOrder);
    assert.match(await p.locator('main').innerText(),/Scenarios ran in this order: 6, 2, 8 h/);

    await reviewComparison();
    await button(p,'Move 8 h earlier').click();
    await button(p,'Approve and compare').click();
    await p.reload();
    assert.deepEqual(await comparedOrder(),['Base case · 4 h','Scenario · 2 h','Scenario · 8 h','Scenario · 6 h']);
    assert.equal(await p.getByText('Base case · Example figures',{exact:true}).isVisible(),true);
  });
  await browser.close();
  console.log(`${results.filter(Boolean).length}/${results.length} probes passed`);
  if (results.includes(false)) process.exitCode=1;
})().catch(e=>{ console.error(e); process.exitCode=1; });
```
</details>

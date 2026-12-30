// Compares expected.json with axe-core in Chromium, default configuration, on every page of every variant,
// and proves by hand-driven checks that the defects axe cannot see are really there.
// `--variant broken|fixed|partial` checks one variant.
import { readFileSync } from 'node:fs';
import { availableParallelism } from 'node:os';
import AxeBuilder from '@axe-core/playwright';
import { chromium } from 'playwright';
import { startShop } from '../src/server.js';

const key = JSON.parse(readFileSync(new URL('../expected.json', import.meta.url), 'utf8'));

const only = process.argv.includes('--variant') ? process.argv[process.argv.indexOf('--variant') + 1] : null;
if (only && !key.variants[only]) throw new Error(`Unknown variant ${only}`);
const variants = only ? [only] : Object.keys(key.variants);
// Pages scanned at once per variant; the variants run side by side.
const WORKERS = Math.max(1, Math.min(6, Math.floor((availableParallelism() * 3) / 4 / variants.length)));

function journey(page, base) {
  const click = (id) => page.getByTestId(id).click();
  return {
    login: async () => {
      await page.goto(`${base}/login`);
      await page.getByTestId('email').fill('robin@example.test');
      await page.getByTestId('password').fill('pebble-demo');
      await click('login-submit');
      await page.waitForURL('**/account');
    },
    'add-to-cart': async () => {
      await page.goto(`${base}/products/oak-stool`);
      await click('add-to-cart');
      await page.waitForURL('**/cart');
    },
    delivery: async () => {
      await page.goto(`${base}/checkout/delivery`);
      for (const f of ['postcode', 'town', 'fullname', 'street']) await page.getByTestId(f).fill('Sample');
      await click('delivery-submit');
      await page.waitForURL('**/checkout/payment');
    },
    payment: async () => {
      await click('payment-submit');
      await page.waitForURL('**/checkout/confirmation');
    },
  };
}

/** One line per node axe reported, matched to the key by element identity rather than by selector text. */
async function compare(page, expected) {
  const axe = await new AxeBuilder({ page }).analyze();
  if (axe.testEngine.version !== key.axeCore) throw new Error(`axe-core ${axe.testEngine.version}, key is for ${key.axeCore}`);
  const scope = async (frame) => (frame ? (await page.$(frame)).contentFrame() : page);
  const problems = [];
  const open = [];
  for (const f of expected) {
    const n = await (await scope(f.frame?.selector)).locator(f.selector).count();
    if (n === 1) open.push(f);
    else problems.push(`key selector matches ${n} elements: ${f.id} ${f.selector}`);
  }
  let matched = 0;
  for (const result of ['violations', 'incomplete']) {
    for (const rule of axe[result]) {
      for (const node of rule.nodes) {
        const kind = result === 'violations' ? 'violation' : 'incomplete';
        const target = node.target;
        const frameEl = target.length > 1 ? await page.$(target[0]) : null;
        const where = frameEl ? await frameEl.contentFrame() : page;
        let hit = -1;
        for (const [i, f] of open.entries()) {
          if (f.rule !== rule.id || f.result !== kind || f.impact !== node.impact || Boolean(f.frame) !== Boolean(frameEl)) continue;
          if (f.frame && !(await page.evaluate(([a, sel]) => a === document.querySelector(sel), [frameEl, f.frame.selector]))) continue;
          if (await where.evaluate(([a, b]) => document.querySelector(a) === document.querySelector(b), [target.at(-1), f.selector])) hit = i;
        }
        if (hit < 0) problems.push(`unexpected ${kind}: ${rule.id} (${node.impact}) ${target.join(' > ')}`);
        else {
          open.splice(hit, 1);
          matched += 1;
        }
      }
    }
  }
  problems.push(...open.map((f) => `missing ${f.result}: ${f.id} ${f.rule} (${f.impact}) ${f.selector}`));
  return { matched, problems };
}

const focused = (page) => page.evaluate(() => document.activeElement.id);
const byHand = {
  'mug-misleading-alt': async (page) => /blanket/.test(await page.locator('img.product-photo').getAttribute('alt')),
  'help-topic-trap': async (page) => {
    await page.locator('#topic').focus();
    for (const press of ['Tab', 'Tab', 'Shift+Tab']) await page.keyboard.press(press);
    return (await focused(page)) === 'topic';
  },
  'delivery-focus-order': async (page) => {
    const seen = [];
    await page.locator('#postcode').focus();
    for (let i = 0; i < 4; i += 1) {
      seen.push(await focused(page));
      await page.keyboard.press('Tab');
    }
    const tops = await page.evaluate((ids) => ids.map((id) => document.getElementById(id).getBoundingClientRect().top), seen);
    return seen.join() === 'postcode,town,fullname,street' && tops[0] > tops[1] && tops[1] > tops[2] && tops[2] < tops[3];
  },
};

async function checkVariant(variant) {
  // One browser each: a browser opens pages one at a time, and axe opens one for every scan.
  const browser = await chromium.launch();
  const shop = await startShop({ variant, port: 0, partnerPort: 0 });
  const lines = [];
  let matched = 0;
  let failed = 0;
  const report = (page, result) => {
    matched += result.matched;
    failed += result.problems.length;
    lines.push(...result.problems.map((p) => `  ${variant} ${page}: ${p}`));
  };
  try {
    const { pages } = key.variants[variant];
    const queue = [...pages];
    const scan = async (page, actions, entry) => {
      await page.context().clearCookies(); // a new visitor for every page
      for (const step of entry.setup) await actions[step]();
      if (entry.requiresLogin || entry.setup.length === 0 || new URL(page.url()).pathname !== entry.path) {
        const response = await page.goto(shop.url + entry.path);
        if (response.status() !== entry.status || new URL(page.url()).pathname !== entry.path) {
          report(entry.id, { matched: 0, problems: [`answered ${response.status()} at ${page.url()}`] });
        }
      }
      report(entry.id, await compare(page, entry.findings));
      for (const defect of entry.notDetectable) {
        const there = await byHand[defect.id](page);
        report(entry.id, { matched: 0, problems: there ? [] : [`not present: ${defect.id}`] });
      }
      if (entry.clientRoute && entry.id !== 'explore') {
        // The same view reached by pushState must give the same findings as the full page load.
        await page.goto(`${shop.url}/explore`);
        await page.locator(`[data-to="${entry.path}"]`).click();
        await page.waitForURL(`**${entry.path}`);
        report(`${entry.id} (pushState)`, { ...(await compare(page, entry.findings)), matched: 0 });
      }
    };
    await Promise.all(Array.from({ length: WORKERS }, async () => {
      const context = await browser.newContext();
      const page = await context.newPage();
      page.setDefaultTimeout(20_000);
      const actions = journey(page, shop.url);
      for (let entry = queue.shift(); entry; entry = queue.shift()) await scan(page, actions, entry);
      await context.close();
    }));
  } finally {
    await browser.close();
    await shop.close();
  }
  const { totals } = key.variants[variant];
  lines.unshift(`${variant}: ${totals.pages} pages, ${matched}/${totals.violations + totals.incomplete} expected findings matched, ${failed} problems`);
  return { lines, failed, chromium: browser.version() };
}

const results = await Promise.all(variants.map(checkVariant));
const failed = results.some((r) => r.failed);
console.log(results.flatMap((r) => r.lines).join('\n'));
console.log(`axe-core ${key.axeCore}, Chromium ${results[0].chromium}: ${failed ? 'FAILED' : 'key and axe agree'}`);
process.exit(failed ? 1 : 0);

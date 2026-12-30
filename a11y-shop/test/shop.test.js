import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { readFileSync } from 'node:fs';
import { startShop } from '../src/server.js';

const key = JSON.parse(readFileSync(new URL('../expected.json', import.meta.url), 'utf8'));
const shops = {};
before(async () => {
  for (const variant of ['broken', 'fixed', 'partial']) shops[variant] = await startShop({ variant, port: 0, partnerPort: 0, slowMs: 50 });
});
after(() => Promise.all(Object.values(shops).map((s) => s.close())));

/** A visitor with a cookie jar of one cookie; redirects are not followed. */
function visitor(shop) {
  let cookie = '';
  const ask = async (path, options = {}) => {
    const res = await fetch(shop.url + path, { redirect: 'manual', ...options, headers: { cookie } });
    cookie = res.headers.get('set-cookie')?.split(';')[0] ?? cookie;
    return res;
  };
  return { get: ask, post: (path, fields = {}) => ask(path, { method: 'POST', body: new URLSearchParams(fields) }) };
}
const steps = {
  login: (v) => v.post('/login', { email: 'robin@example.test', password: 'pebble-demo', next: '/account' }),
  'add-to-cart': (v) => v.post('/cart/add', { slug: 'oak-stool' }),
  delivery: (v) => v.post('/checkout/delivery'),
  payment: (v) => v.post('/checkout/payment'),
};
const load = async (shop, entry) => {
  const v = visitor(shop);
  for (const step of entry.setup) await steps[step](v);
  const res = await v.get(entry.path);
  return { status: res.status, html: await res.text() };
};

for (const variant of ['broken', 'fixed', 'partial']) {
  test(`${variant}: every page answers as the key says, identically for two visitors`, async () => {
    for (const entry of key.variants[variant].pages) {
      const [one, two] = [await load(shops[variant], entry), await load(shops[variant], entry)];
      assert.equal(one.status, entry.status, entry.path);
      assert.equal(one.html === two.html, entry.deterministic, entry.path);
      assert.ok(!one.html.includes('<!--'), `${entry.path} has a comment`);
      const controls = (one.html.match(/<(a|button|input|select|textarea)\b[^>]*>/g) || []).filter((t) => !t.includes('type="hidden"'));
      for (const tag of controls) assert.equal(tag.includes('data-testid='), entry.dataAttributes, `${entry.path} ${tag}`);
      assert.equal(one.html.includes('data-component='), entry.dataAttributes, entry.path);
      const ids = one.html.replace(/<template[\s\S]*?<\/template>/g, '').match(/data-testid="[^"]*"/g) || [];
      assert.equal(new Set(ids).size, ids.length, `${entry.path} repeats a data-testid`);
      assert.ok(!/(src|href)="(https?:)?\/\/(?!127\.0\.0\.1)/.test(one.html), `${entry.path} points off this machine`);
    }
  });
}

test('checkout: signed out goes to login and back, then each step needs the one before', async () => {
  const v = visitor(shops.fixed);
  const to = async (res) => (await res).headers.get('location');
  assert.equal(await to(v.get('/account')), '/login?next=%2Faccount');
  assert.equal(await to(v.get('/checkout/delivery')), '/login?next=%2Fcheckout%2Fdelivery');
  assert.equal((await v.post('/login', { email: 'robin@example.test', password: 'no' })).status, 401);
  assert.equal(await to(v.post('/login', { email: 'robin@example.test', password: 'pebble-demo', next: '//evil.test' })), '/account');
  assert.equal(await to(v.get('/checkout/delivery')), '/cart');
  assert.equal(await to(steps['add-to-cart'](v)), '/cart');
  assert.equal(await to(v.get('/checkout/payment')), '/checkout/delivery');
  assert.equal(await to(steps.delivery(v)), '/checkout/payment');
  assert.equal(await to(v.get('/checkout/confirmation')), '/cart');
  assert.equal(await to(steps.payment(v)), '/checkout/confirmation');
  assert.match(await (await v.get('/checkout/confirmation')).text(), /PL-1001/);
  assert.equal(await to(v.post('/logout')), '/');
  assert.equal(await to(v.get('/account')), '/login?next=%2Faccount');
});

test('failure routes and health', async () => {
  const v = visitor(shops.partial);
  assert.deepEqual(await (await v.get('/health')).json(), { status: 'ok', variant: 'partial' });
  assert.equal((await fetch(`${shops.partial.partnerUrl}/health`)).status, 200);
  assert.equal((await v.get('/test/redirect')).headers.get('location'), '/about');
  assert.match((await v.get('/test/download')).headers.get('content-disposition'), /attachment/);
  const never = await v.get('/test/never', { signal: AbortSignal.timeout(500) });
  assert.equal(never.status, 200);
  await assert.rejects(never.text(), { name: 'TimeoutError' });
});

test('the test routes page is not linked from any other page', async () => {
  for (const entry of key.variants.fixed.pages.filter((p) => p.id !== 'test-routes')) {
    assert.ok(!(await load(shops.fixed, entry)).html.includes('/test'), entry.path);
  }
});

test('an unknown variant is refused', async () => {
  await assert.rejects(startShop({ variant: 'nope' }), /Unknown variant/);
});

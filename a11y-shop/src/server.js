import http from 'node:http';
import { randomUUID } from 'node:crypto';
import { pathToFileURL } from 'node:url';
import { ASSETS } from './assets.js';
import { product } from './catalogue.js';
import { VARIANTS } from './variants.js';
import { PAGES, changing, chat, login, notFound, productPage, serverError, slowPage } from './pages.js';

const USER = { email: 'robin@example.test', password: 'pebble-demo' };
const HOST = '127.0.0.1';

const send = (res, status, body, type = 'text/html; charset=utf-8', headers = {}) => {
  res.writeHead(status, { 'Content-Type': type, 'Cache-Control': 'no-store', ...headers });
  res.end(body);
};
const redirect = (res, to, status = 303) => send(res, status, '', 'text/plain', { Location: to });
const safeNext = (next) => (/^\/(?![/\\])/.test(next || '') ? next : '/account');

async function form(req) {
  let body = '';
  for await (const chunk of req) {
    body += chunk;
    if (body.length > 10_000) break;
  }
  return new URLSearchParams(body);
}

/** Why this session may not see a checkout or account page yet: the path to go to instead, or null. */
function gate(path, session) {
  if (path !== '/account' && !path.startsWith('/checkout/')) return null;
  if (!session.user) return `/login?next=${encodeURIComponent(path)}`;
  if (path === '/checkout/confirmation') return session.ordered ? null : '/cart';
  if (path.startsWith('/checkout/') && !Object.keys(session.cart).length) return '/cart';
  if (path === '/checkout/payment' && !session.delivery) return '/checkout/delivery';
  return null;
}

async function post(path, req, res, session, ctx) {
  const data = await form(req);
  if (path === '/login') {
    if (data.get('email') !== USER.email || data.get('password') !== USER.password) {
      return send(res, 401, login({ ...ctx, query: data, error: true }));
    }
    session.user = USER.email;
    return redirect(res, safeNext(data.get('next')));
  }
  if (path === '/logout') {
    Object.assign(session, { user: null, cart: {}, delivery: false, ordered: false });
    return redirect(res, '/');
  }
  if (path === '/cart/add' && product(data.get('slug'))) {
    session.cart[data.get('slug')] = (session.cart[data.get('slug')] || 0) + 1;
    return redirect(res, '/cart');
  }
  if (path === '/checkout/delivery' || path === '/checkout/payment') {
    const instead = gate(path, session);
    if (instead) return redirect(res, instead);
    if (path === '/checkout/delivery') {
      session.delivery = true;
      return redirect(res, '/checkout/payment');
    }
    Object.assign(session, { cart: {}, delivery: false, ordered: true });
    return redirect(res, '/checkout/confirmation');
  }
  return send(res, 404, notFound(ctx));
}

export async function startShop({ variant = 'broken', port = 4310, partnerPort = 4311, slowMs = 5000 } = {}) {
  const active = VARIANTS[variant];
  if (!active) throw new Error(`Unknown variant "${variant}": use ${Object.keys(VARIANTS).join(', ')}`);
  const on = (id) => active.has(id);
  const sessions = new Map();
  const health = (res) => send(res, 200, JSON.stringify({ status: 'ok', variant }), 'application/json');
  const asset = (res, path) => send(res, 200, ASSETS[path][1], ASSETS[path][0]);

  const partnerServer = http.createServer((req, res) => {
    const { pathname } = new URL(req.url, 'http://partner');
    if (pathname === '/health') return health(res);
    if (ASSETS[pathname]) return asset(res, pathname);
    if (pathname === '/widget/chat') return send(res, 200, chat({ on }));
    return send(res, 404, 'Not found', 'text/plain');
  });

  const handle = async (req, res) => {
    const url = new URL(req.url, 'http://shop');
    const path = url.pathname;
    if (path === '/health') return health(res);
    if (ASSETS[path]) return asset(res, path);

    let id = /(?:^|;\s*)shop_session=([\w-]+)/.exec(req.headers.cookie || '')?.[1];
    if (!sessions.has(id)) {
      id = randomUUID();
      sessions.set(id, { user: null, cart: {}, delivery: false, ordered: false });
      res.setHeader('Set-Cookie', `shop_session=${id}; Path=/; HttpOnly; SameSite=Lax`);
    }
    const session = sessions.get(id);
    // The widget is addressed by the name the visitor used, so localhost and 127.0.0.1 both work.
    const name = /^localhost(:|$)/.test(req.headers.host || '') ? 'localhost' : HOST;
    const ctx = { on, session, query: url.searchParams, partner: `http://${name}:${partnerServer.address().port}` };

    if (req.method === 'POST') return post(path, req, res, session, ctx);
    if (path === '/test/error') return send(res, 500, serverError(ctx));
    if (path === '/test/redirect') return redirect(res, '/about', 302);
    if (path === '/test/changing') return send(res, 200, changing(ctx));
    if (path === '/test/slow') return setTimeout(() => send(res, 200, slowPage(ctx)), slowMs);
    if (path === '/test/download') {
      return send(res, 200, 'product,price\r\nReading lamp,48.00\r\nEnamel mug,12.50\r\n', 'text/csv',
        { 'Content-Disposition': 'attachment; filename="price-list.csv"' });
    }
    if (path === '/test/never') {
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' });
      return res.write('<!DOCTYPE html>\n<html lang="en"><head><title>Still loading</title></head><body><main><h1>Still loading</h1>');
    }
    const instead = gate(path, session);
    if (instead) return redirect(res, instead);
    const slug = /^\/products\/([\w-]+)$/.exec(path)?.[1];
    const html = slug ? productPage({ ...ctx, slug }) : Object.hasOwn(PAGES, path) && PAGES[path](ctx);
    return html ? send(res, 200, html) : send(res, 404, notFound(ctx));
  };
  const shopServer = http.createServer((req, res) => {
    handle(req, res).catch((error) => {
      console.error(error);
      if (!res.headersSent) send(res, 500, 'Unexpected error', 'text/plain');
    });
  });

  const listen = (server, p) => new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(p, HOST, resolve);
  });
  await listen(partnerServer, partnerPort);
  try {
    await listen(shopServer, port);
  } catch (error) {
    partnerServer.close();
    throw error;
  }
  return {
    url: `http://${HOST}:${shopServer.address().port}`,
    partnerUrl: `http://${HOST}:${partnerServer.address().port}`,
    close: () => Promise.all([shopServer, partnerServer].map((s) => new Promise((done) => {
      s.close(done);
      s.closeAllConnections();
    }))),
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  // Trimmed because `set SHOP_VARIANT=fixed && npm start` in cmd leaves a trailing space.
  const env = (name, fallback) => (process.env[name] || '').trim() || fallback;
  const port = Number(env('SHOP_PORT', 4310));
  try {
    const variant = env('SHOP_VARIANT', 'broken');
    const shop = await startShop({ variant, port, partnerPort: Number(env('SHOP_PARTNER_PORT', port + 1)) });
    console.log(`Pebble Lane (${variant}) on ${shop.url}, partner widget on ${shop.partnerUrl}. Ctrl+C stops it.`);
  } catch (error) {
    console.error(error.message);
    process.exit(2);
  }
}

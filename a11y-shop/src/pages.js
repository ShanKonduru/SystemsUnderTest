import { PRODUCTS, product } from './catalogue.js';

export const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

// ---- shared components -------------------------------------------------------------------------

const link = (href, text, testid, extra = '') => `<a href="${href}" data-testid="${testid}"${extra}>${text}</a>`;

const header = (on) => `<header class="site-header" data-component="site-header">
<a class="brand" href="/" data-testid="brand">Pebble Lane</a>
<nav aria-label="Main">
${link('/products', 'Products', 'nav-products')}
${link('/explore', 'Explore', 'nav-explore')}
${link('/help', 'Help', 'nav-help')}
${link('/contact', 'Contact', 'nav-contact')}
${link('/account', 'Account', 'nav-account')}
${link('/cart', 'Cart', 'nav-cart')}
</nav>
<form class="search" role="search" action="/products">
<input type="search" name="q" aria-label="Search products" data-testid="search-input">
<button type="submit" class="icon-button"${on('header-search-name') ? '' : ' aria-label="Search"'} data-testid="search-button"><svg viewBox="0 0 20 20" width="20" height="20" aria-hidden="true"><circle cx="8" cy="8" r="6" fill="none" stroke="#222" stroke-width="2"/><path d="M13 13l6 6" stroke="#222" stroke-width="2"/></svg></button>
</form>
</header>`;

const footer = `<footer class="site-footer" data-component="site-footer">
<nav aria-label="Footer">
${link('/about', 'About us', 'footer-about')}
${link('/delivery-returns', 'Delivery and returns', 'footer-returns')}
${link('/gift-cards', 'Gift cards', 'footer-gift-cards')}
${link('/login', 'Sign in', 'footer-login')}
</nav>
<p>Pebble Lane is a fictitious shop. Nothing here is for sale.</p>
</footer>`;

const card = (on, p) => `<article class="card" data-component="product-card">
<img src="/assets/${p.slug}.svg"${on('card-image-alt') ? '' : ` alt="${p.alt}"`} width="320" height="200">
<h3>${link(`/products/${p.slug}`, p.name, `card-link-${p.slug}`)}</h3>
<p>&pound;${p.price}</p>
</article>`;

const field = (id, label, control, style = '') =>
  `<div class="field"${style ? ` style="${style}"` : ''}><label for="${id}">${label}</label>${control}</div>`;
const input = (id, extra = '') => `<input id="${id}" name="${id}" data-testid="${id}"${extra}>`;
const button = (text, testid) => `<button type="submit" class="button" data-testid="${testid}">${text}</button>`;

const steps = (current) => `<ol class="steps" data-component="checkout-steps">${['Delivery', 'Payment', 'Confirmation']
  .map((s) => `<li${s === current ? ' aria-current="step"' : ''}>${s}</li>`).join('')}</ol>`;

function layout(on, { title, main, lang = true, before = '', landmark = 'main', bare = false }) {
  const open = landmark === 'main' ? '<main id="content" class="page">' : '<section id="content" class="page" aria-labelledby="page-title">';
  const html = `<!DOCTYPE html>
<html${lang ? ' lang="en"' : ''}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
${title ? `<title>${title} - Pebble Lane</title>\n` : ''}<link rel="stylesheet" href="/assets/shop.css">
<script src="/assets/shop.js" defer></script>
</head>
<body>
<a class="skip" href="#content" data-testid="skip-link">Skip to content</a>
${header(on)}
${before}${open}
${main}
</${landmark}>
${footer}
</body>
</html>
`;
  return bare ? html.replace(/ data-(testid|component)="[^"]*"/g, '') : html;
}

const frame = (title, body) => `<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>${title}</title><link rel="stylesheet" href="/assets/shop.css"></head>
<body>
${body}
</body>
</html>
`;

// ---- pages: each takes ({ on, session, query, partner }) and returns HTML ------------------------

const home = ({ on }) => layout(on, {
  title: 'Home',
  before: on('home-notice-region')
    ? '<div class="notice" data-component="notice-strip">Free delivery on orders over &pound;50.</div>\n'
    : '<section class="notice" aria-label="Notice" data-component="notice-strip">Free delivery on orders over &pound;50.</section>\n',
  main: `<div class="hero" data-component="hero"><h1>Things for a quiet house</h1><p>Lamps, mugs, blankets and stools.</p></div>
<h2>Featured</h2>
<div class="cards">
${PRODUCTS.slice(0, 2).map((p) => card(on, p)).join('\n')}
</div>
<p>${link('/products', 'See all products', 'all-products')}</p>`,
});

const products = ({ on, query }) => {
  const q = (query.get('q') || '').trim();
  const found = PRODUCTS.filter((p) => p.name.toLowerCase().includes(q.toLowerCase()));
  return layout(on, {
    title: 'Products',
    main: `<h1>Products</h1>
<p class="promo ${on('promo-over-image') ? 'promo-photo' : 'promo-plain'}" data-component="promo-banner">Two mugs for the price of one this season.</p>
<h2>${q ? `Results for ${esc(q)}` : 'All products'}</h2>
${found.length ? `<div class="cards">\n${found.map((p) => card(on, p)).join('\n')}\n</div>` : '<p>No products match.</p>'}`,
  });
};

// The mug's photo carries another product's description in every variant (see the README).
const productPage = ({ on, slug }) => {
  const p = product(slug);
  if (!p) return null;
  const alt = slug === 'enamel-mug' ? product('wool-blanket').alt : p.alt;
  return layout(on, {
    title: p.name,
    main: `<h1>${p.name}</h1>
<img class="product-photo" src="/assets/${p.slug}.svg" alt="${alt}" width="320" height="200">
<p>${p.text}</p>
<p>&pound;${p.price}</p>
<p class="${on('product-stock-contrast') ? 'stock' : 'stock-dark'}" id="stock">In stock, sent within two days</p>
<form method="post" action="/cart/add"><input type="hidden" name="slug" value="${p.slug}">${button('Add to cart', 'add-to-cart')}</form>`,
  });
};

const cart = ({ on, session }) => {
  const lines = Object.entries(session.cart);
  const total = lines.reduce((sum, [slug, n]) => sum + Number(product(slug).price) * n, 0).toFixed(2);
  return layout(on, {
    title: 'Cart',
    main: `<h1>Your cart</h1>
${lines.length ? `<table data-component="cart-summary"><thead><tr><th scope="col">Product</th><th scope="col">Quantity</th><th scope="col">Price</th></tr></thead>
<tbody>${lines.map(([slug, n]) => `<tr><td>${product(slug).name}</td><td>${n}</td><td>&pound;${product(slug).price}</td></tr>`).join('')}</tbody></table>
<p>Total: &pound;${total}</p>
<p>${link('/checkout/delivery', 'Go to checkout', 'go-to-checkout')}</p>` : '<p>Your cart is empty.</p>'}
<form action="/cart">${on('cart-coupon-label') ? '<div class="field"><span class="field-label">Coupon code</span>' + input('coupon') + '</div>' : field('coupon', 'Coupon code', input('coupon'))}
${button('Apply', 'apply-coupon')}</form>
<div class="cart-extra"${on('cart-extra-hidden') ? ' aria-hidden="true"' : ''}>${link('/gift-cards', 'Add a gift card', 'cart-gift-card')}</div>`,
  });
};

const login = ({ on, query, error }) => layout(on, {
  title: 'Sign in',
  landmark: on('login-no-main') ? 'section' : 'main',
  main: `<h1 id="page-title">Sign in</h1>
${error ? '<p class="error" role="alert">That email and password do not match.</p>\n' : ''}<form class="fields" method="post" action="/login">
<input type="hidden" name="next" value="${esc(query.get('next') || '/account')}">
${field('email', 'Email', input('email', ' type="email" autocomplete="username" required'))}
${field('password', 'Password', input('password', ' type="password" autocomplete="current-password" required'))}
<div>${button('Sign in', 'login-submit')}</div>
</form>`,
});

const account = ({ on }) => layout(on, {
  title: 'Account',
  main: `<h1>Your account</h1>
<p>Signed in as Robin Sample.</p>
<h2>Address</h2>
<p>1 Example Street, Sampleton <a class="edit-address" href="/contact"${on('account-edit-link') ? '' : ' aria-label="Change address"'} data-testid="edit-address"><svg viewBox="0 0 20 20" width="20" height="20" aria-hidden="true"><path d="M3 17l2-5 9-9 3 3-9 9z" fill="#0b4f7a"/></svg></a></p>
<h2>Orders</h2>
<p>No earlier orders.</p>
<form method="post" action="/logout">${button('Sign out', 'logout')}</form>`,
});

// Visual order (CSS order) is name, street, town, postcode; source order differs in every variant.
const delivery = ({ on }) => layout(on, {
  title: 'Delivery',
  main: `<h1>Delivery</h1>
${steps('Delivery')}
<form class="fields" method="post" action="/checkout/delivery">
${field('postcode', 'Postcode', input('postcode', ' required'), 'order:4')}
${field('town', 'Town', input('town', ' required'), 'order:3')}
${field('fullname', 'Full name', input('fullname', ' required'), 'order:1')}
${field('street', 'Street', input('street', ' required'), 'order:2')}
<div style="order:5">${button('Continue to payment', 'delivery-submit')}</div>
</form>`,
});

const payment = ({ on }) => layout(on, {
  title: on('payment-no-title') ? '' : 'Payment',
  main: `<h1>Payment</h1>
${steps('Payment')}
<form method="post" action="/checkout/payment">
<fieldset><legend>How would you like to pay?</legend>
<p><input type="radio" id="pay-test" name="method" value="test" checked data-testid="pay-test"> <label for="pay-test">Pretend card (no details needed)</label></p>
<p><input type="radio" id="pay-later" name="method" value="later" data-testid="pay-later"> <label for="pay-later">Pretend invoice</label></p>
</fieldset>
<p>${button('Place order', 'payment-submit')}</p>
</form>`,
});

const confirmation = ({ on }) => {
  const h = on('confirmation-heading') ? 'h4' : 'h2';
  return layout(on, {
    title: 'Order confirmed',
    main: `<h1>Thank you</h1>
${steps('Confirmation')}
<p data-testid="order-number">Order PL-1001 is confirmed. No payment was taken.</p>
<${h} class="next-steps">What happens next</${h}>
<p>Nothing: this is a pretend order.</p>
<p>${link('/products', 'Keep browsing', 'keep-browsing')}</p>`,
  });
};

const contact = ({ on }) => layout(on, {
  title: 'Contact',
  main: `<h1>Contact us</h1>
<form class="fields" action="/contact">
${field('sender', 'Your email', input('sender', ' type="email"'))}
<div class="field">${on('contact-message-label') ? '<span class="field-label">Message</span>' : '<label for="message">Message</label>'}<textarea id="message" name="message" rows="4" data-testid="message"></textarea></div>
<div>${button('Send', 'contact-submit')}</div>
</form>
<h2>Find the shop</h2>
<iframe class="store-map" src="/frames/store-map"${on('contact-map-frame-title') ? '' : ' title="Shop map"'} width="360" height="300" data-component="store-map"></iframe>`,
});

const help = ({ on, partner }) => layout(on, {
  title: 'Help',
  lang: !on('help-no-lang'),
  main: `<h1>Help</h1>
${field('topic', 'Find a topic', input('topic', ' autocomplete="off"'))}
<ul class="topics"><li>Tracking an order</li><li>Returning something</li><li>Changing an address</li></ul>
<p>${link('/delivery-returns', 'Read about delivery and returns', 'help-returns')}</p>
<h2>Chat</h2>
<iframe class="partner-chat" src="${partner}/widget/chat" title="Chat with us" width="360" height="260" data-component="partner-chat"></iframe>`,
});

const about = ({ on }) => layout(on, {
  title: 'About us',
  main: `<h1>About us</h1>
<p>Pebble Lane is a made-up shop with a made-up history.</p>
<h2>What we sell</h2>
<p>Four products, none of them real. ${link('/products', 'Browse the products', 'about-products')}.</p>`,
});

const returns = ({ on }) => layout(on, {
  title: 'Delivery and returns',
  main: `<h1>Delivery and returns</h1>
<h2>Delivery times</h2>
<table><caption>Days to arrive</caption><thead><tr><th scope="col">Service</th><th scope="col">Days</th></tr></thead>
<tbody><tr><td>Standard</td><td>4</td></tr><tr><td>Express</td><td>1</td></tr></tbody></table>
<h2>Where we deliver</h2>
<div class="field">${on('returns-country-label') ? '<span class="field-label">Country</span>' : '<label for="country">Country</label>'}<select id="country" name="country" data-testid="country"><option>United Kingdom</option><option>Ireland</option></select></div>
<h2>Returns</h2>
<p>Send anything back within 30 days.</p>`,
});

const giftCards = ({ on }) => layout(on, {
  title: 'Gift cards',
  bare: true,
  main: `<h1>Gift cards</h1>
<p>Pick an amount and we will pretend to send it.</p>
<form class="fields" action="/gift-cards">
<div class="field"><label for="amount">Amount</label><select id="amount" name="amount"><option>10</option><option>25</option></select></div>
<div>${button('Choose', 'gift-choose')}</div>
</form>`,
});

const VIEWS = {
  '/explore': ['Explore', () => '<h1>Explore</h1>\n<p>Short reads about how our things are made.</p>'],
  '/explore/materials': ['Materials', () => '<h1>Materials</h1>\n<p>Brass, enamel, wool and oak.</p>'],
  '/explore/care': ['Care', (on) => `<h1>Care</h1>\n<p>Wash wool by hand.</p>\n<p class="${on('explore-care-contrast') ? 'tip' : 'tip-dark'}" id="care-tip">Oil oak once a year.</p>`],
};
const explore = (path) => ({ on }) => layout(on, {
  title: VIEWS[path][0],
  main: `<div data-views data-component="explore-switcher">
${link('/explore', 'Overview', 'view-overview', ' data-to="/explore"')}
${link('/explore/materials', 'Materials', 'view-materials', ' data-to="/explore/materials"')}
<button type="button" class="button" data-to="/explore/care" data-testid="view-care">Care</button>
</div>
<div id="view">${VIEWS[path][1](on)}</div>
${Object.entries(VIEWS).map(([p, [t, body]]) => `<template data-path="${p}" data-title="${t} - Pebble Lane">${body(on)}</template>`).join('\n')}`,
});

const testRoutes = ({ on }) => layout(on, {
  title: 'Test routes',
  main: `<h1>Test routes</h1>
<ul>
<li>${link('/test/missing', 'Not found (404)', 'route-missing')}</li>
<li>${link('/test/error', 'Server error (500)', 'route-error')}</li>
<li>${link('/test/never', 'Never finishes loading', 'route-never')}</li>
<li>${link('/test/slow', 'Slow (5 seconds)', 'route-slow')}</li>
<li>${link('/test/redirect', 'Redirect to About us', 'route-redirect')}</li>
<li>${link('/test/download', 'Download a price list', 'route-download')}</li>
<li>${link('/test/changing', 'Changes on every load', 'route-changing')}</li>
</ul>`,
});

const message = (title, text) => ({ on }) => layout(on, { title, main: `<h1>${title}</h1>\n<p>${text}</p>` });
export const notFound = message('Page not found', 'There is nothing at this address.');
export const serverError = message('Something went wrong', 'This page always answers with an error.');
export const slowPage = message('Slow page', 'This page took five seconds to answer.');

export const changing = ({ on }) => {
  const token = () => Math.random().toString(36).slice(2, 8);
  const items = PRODUCTS.map((p) => p.name).sort(() => Math.random() - 0.5);
  return layout(on, {
    title: 'Changes on every load',
    main: `<h1>This page changes on every load</h1>
<p id="n-${token()}">Loaded at ${new Date().toISOString()}, token ${token()}.</p>
<ul>${items.map((name) => `<li id="i-${token()}">${name}</li>`).join('')}</ul>`,
  });
};

export const storeMap = ({ on }) => frame('Shop map', `<div data-component="store-map"><h1>Shop map</h1>
<img class="map-image" src="/assets/map.svg"${on('map-image-alt') ? '' : ' alt="The shop is at the crossing of Mill Road and Pebble Lane"'} width="320" height="200"></div>`);

export const chat = ({ on }) => frame('Chat', `<div data-component="partner-chat"><h1>Chat</h1>
<label for="chat-text">Your question</label> <input id="chat-text" data-testid="chat-text">
<button type="button" class="icon-button chat-send"${on('chat-send-name') ? '' : ' aria-label="Send"'} data-testid="chat-send"><svg viewBox="0 0 20 20" width="20" height="20" aria-hidden="true"><path d="M2 3l16 7-16 7 4-7z" fill="#222"/></svg></button></div>`);

export const PAGES = {
  '/': home,
  '/products': products,
  '/cart': cart,
  '/login': login,
  '/account': account,
  '/checkout/delivery': delivery,
  '/checkout/payment': payment,
  '/checkout/confirmation': confirmation,
  '/contact': contact,
  '/help': help,
  '/about': about,
  '/delivery-returns': returns,
  '/gift-cards': giftCards,
  '/test-routes': testRoutes,
  '/frames/store-map': storeMap,
  ...Object.fromEntries(Object.keys(VIEWS).map((p) => [p, explore(p)])),
};
export { login, productPage };

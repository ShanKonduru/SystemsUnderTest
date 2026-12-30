// The answer key, written by hand from what was seeded. It deliberately shares no code with src/ and is
// never filled in from axe output: tools/check.js compares the two. tools/build_expected.js expands it
// per variant and page into expected.json.

const EVERY = ['broken', 'fixed', 'partial'];
const BOTH = ['broken', 'partial'];
const BROKEN = ['broken'];
const PARTIAL = ['partial'];

const PRODUCT_PAGES = ['product-reading-lamp', 'product-enamel-mug', 'product-wool-blanket', 'product-oak-stool'];

// setup: what a visitor must have done first, in order. status: 200 unless given.
export const pages = [
  { id: 'home', path: '/' },
  { id: 'products', path: '/products' },
  { id: 'product-reading-lamp', path: '/products/reading-lamp' },
  { id: 'product-enamel-mug', path: '/products/enamel-mug' },
  { id: 'product-wool-blanket', path: '/products/wool-blanket' },
  { id: 'product-oak-stool', path: '/products/oak-stool' },
  { id: 'cart-empty', path: '/cart' },
  { id: 'cart-with-item', path: '/cart', setup: ['add-to-cart'] },
  { id: 'login', path: '/login' },
  { id: 'account', path: '/account', requiresLogin: true, setup: ['login'] },
  { id: 'checkout-delivery', path: '/checkout/delivery', requiresLogin: true, setup: ['login', 'add-to-cart'] },
  { id: 'checkout-payment', path: '/checkout/payment', requiresLogin: true, setup: ['login', 'add-to-cart', 'delivery'] },
  { id: 'checkout-confirmation', path: '/checkout/confirmation', requiresLogin: true, setup: ['login', 'add-to-cart', 'delivery', 'payment'] },
  { id: 'contact', path: '/contact' },
  { id: 'help', path: '/help' },
  { id: 'about', path: '/about', cleanWhenHeaderFixed: true },
  { id: 'delivery-returns', path: '/delivery-returns', note: 'Clean in broken and fixed when the header is fixed; the partial variant adds its new defect here.' },
  { id: 'gift-cards', path: '/gift-cards', cleanWhenHeaderFixed: true, dataAttributes: false, note: 'Served without data-testid and data-component, header and footer included.' },
  { id: 'explore', path: '/explore', clientRoute: 'start page' },
  { id: 'explore-materials', path: '/explore/materials', clientRoute: 'pushState from a link with an href' },
  { id: 'explore-care', path: '/explore/care', clientRoute: 'pushState from a button: no href anywhere leads here' },
  { id: 'test-routes', path: '/test-routes', inNavigation: false },
  { id: 'test-missing', path: '/test/missing', inNavigation: false, status: 404 },
  { id: 'test-error', path: '/test/error', inNavigation: false, status: 500 },
  { id: 'test-slow', path: '/test/slow', inNavigation: false, note: 'Answers after about 5 seconds.' },
  { id: 'test-changing', path: '/test/changing', inNavigation: false, deterministic: false },
];

// Routes with no page of their own to scan.
export const otherRoutes = [
  { path: '/test/never', behaviour: 'Sends the start of a page and never ends the response; load and DOMContentLoaded never fire.' },
  { path: '/test/redirect', behaviour: '302 to /about' },
  { path: '/test/download', behaviour: 'Attachment price-list.csv' },
  { path: '/health', behaviour: 'JSON {"status":"ok","variant":"<variant>"}, also on the partner port' },
];

const map = { selector: 'iframe.store-map', path: '/frames/store-map', origin: 'same' };
const chat = { selector: 'iframe.partner-chat', path: '/widget/chat', origin: 'partner' };

const cards = (page, slugs) => slugs.map((slug) => ({
  id: 'card-image-alt', rule: 'image-alt', impact: 'critical', result: 'violation', component: 'product-card',
  selector: `.card img[src="/assets/${slug}.svg"]`, pages: [page], variants: BROKEN,
}));

export const findings = [
  { id: 'header-search-name', rule: 'button-name', impact: 'critical', result: 'violation', component: 'site-header',
    selector: '.site-header .icon-button', pages: 'all', variants: BOTH },
  { id: 'home-notice-region', rule: 'region', impact: 'moderate', result: 'violation', component: 'notice-strip',
    selector: '.notice', pages: ['home'], variants: BOTH },
  ...cards('home', ['reading-lamp', 'enamel-mug']),
  ...cards('products', ['reading-lamp', 'enamel-mug', 'wool-blanket', 'oak-stool']),
  { id: 'product-stock-contrast', rule: 'color-contrast', impact: 'serious', result: 'violation', component: null,
    selector: '#stock', pages: PRODUCT_PAGES, variants: BOTH },
  { id: 'cart-coupon-label', rule: 'label', impact: 'critical', result: 'violation', component: null,
    selector: '#coupon', pages: ['cart-empty', 'cart-with-item'], variants: BROKEN },
  { id: 'cart-extra-hidden', rule: 'aria-hidden-focus', impact: 'serious', result: 'violation', component: null,
    selector: '.cart-extra', pages: ['cart-empty', 'cart-with-item'], variants: BOTH },
  { id: 'login-no-main', rule: 'landmark-one-main', impact: 'moderate', result: 'violation', component: null,
    selector: 'html', pages: ['login'], variants: BOTH },
  { id: 'account-edit-link', rule: 'link-name', impact: 'serious', result: 'violation', component: null,
    selector: 'a.edit-address', pages: ['account'], variants: BOTH },
  { id: 'payment-no-title', rule: 'document-title', impact: 'serious', result: 'violation', component: null,
    selector: 'html', pages: ['checkout-payment'], variants: BOTH },
  { id: 'confirmation-heading', rule: 'heading-order', impact: 'moderate', result: 'violation', component: null,
    selector: '.next-steps', pages: ['checkout-confirmation'], variants: BOTH },
  { id: 'contact-message-label', rule: 'label', impact: 'critical', result: 'violation', component: null,
    selector: '#message', pages: ['contact'], variants: BOTH },
  { id: 'contact-map-frame-title', rule: 'frame-title', impact: 'serious', result: 'violation', component: 'store-map',
    selector: 'iframe.store-map', pages: ['contact'], variants: BROKEN },
  { id: 'map-image-alt', rule: 'image-alt', impact: 'critical', result: 'violation', component: 'store-map',
    selector: 'img.map-image', frame: map, pages: ['contact'], variants: BOTH },
  { id: 'help-no-lang', rule: 'html-has-lang', impact: 'serious', result: 'violation', component: null,
    selector: 'html', pages: ['help'], variants: BROKEN },
  { id: 'chat-send-name', rule: 'button-name', impact: 'critical', result: 'violation', component: 'partner-chat',
    selector: 'button.chat-send', frame: chat, pages: ['help'], variants: BOTH },
  { id: 'explore-care-contrast', rule: 'color-contrast', impact: 'serious', result: 'violation', component: null,
    selector: '#care-tip', pages: ['explore-care'], variants: BOTH },
  { id: 'returns-country-label', rule: 'select-name', impact: 'critical', result: 'violation', component: null,
    selector: '#country', pages: ['delivery-returns'], variants: PARTIAL },

  { id: 'hero-heading-gradient', rule: 'color-contrast', impact: 'serious', result: 'incomplete', component: 'hero',
    selector: '.hero h1', pages: ['home'], variants: EVERY, reviewOutcome: 'pass: white on a gradient that is dark throughout' },
  { id: 'hero-text-gradient', rule: 'color-contrast', impact: 'serious', result: 'incomplete', component: 'hero',
    selector: '.hero p', pages: ['home'], variants: EVERY, reviewOutcome: 'pass: white on a gradient that is dark throughout' },
  { id: 'promo-over-image', rule: 'color-contrast', impact: 'serious', result: 'incomplete', component: 'promo-banner',
    selector: '.promo', pages: ['products'], variants: BROKEN, reviewOutcome: 'fail: white on a pale picture' },
];

// Present in every variant: the fixed variant corrects only what axe can detect.
export const notDetectable = [
  { id: 'mug-misleading-alt', wcag: '1.1.1', selector: 'img.product-photo', pages: ['product-enamel-mug'],
    description: 'The photo of the blue mug has the alt text of the red blanket.' },
  { id: 'help-topic-trap', wcag: '2.1.2', selector: '#topic', pages: ['help'],
    description: 'Tab and Shift+Tab never leave the topic field.' },
  { id: 'delivery-focus-order', wcag: '2.4.3', selector: 'form.fields', pages: ['checkout-delivery'],
    description: 'Focus goes postcode, town, full name, street; the fields are shown as full name, street, town, postcode.' },
];

// Differences between the key and axe that were accepted on purpose.
export const exceptions = [];

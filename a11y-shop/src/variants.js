// Which seeded defects each start-up variant switches on. The answer key (key/seeded.js) is written
// separately and never imports this file, so that a mistake here shows up in `npm run check`.
const ALL = [
  'header-search-name',
  'home-notice-region',
  'card-image-alt',
  'promo-over-image',
  'product-stock-contrast',
  'cart-coupon-label',
  'cart-extra-hidden',
  'login-no-main',
  'payment-no-title',
  'confirmation-heading',
  'account-edit-link',
  'contact-message-label',
  'contact-map-frame-title',
  'map-image-alt',
  'help-no-lang',
  'chat-send-name',
  'explore-care-contrast',
];
const FIXED_IN_PARTIAL = [
  'card-image-alt',
  'promo-over-image',
  'cart-coupon-label',
  'contact-map-frame-title',
  'help-no-lang',
];
const NEW_IN_PARTIAL = ['returns-country-label'];

export const VARIANTS = {
  broken: new Set(ALL),
  fixed: new Set(),
  partial: new Set([...ALL.filter((d) => !FIXED_IN_PARTIAL.includes(d)), ...NEW_IN_PARTIAL]),
};

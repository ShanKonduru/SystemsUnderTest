import { PRODUCTS } from './catalogue.js';

const css = `
* { box-sizing: border-box; }
body { margin: 0; font: 16px/1.5 "Segoe UI", Arial, sans-serif; color: #222; background: #fff; }
a { color: #0b4f7a; }
.skip { position: absolute; left: 8px; top: -60px; background: #fff; padding: 8px; }
.skip:focus { top: 8px; }
.site-header { display: flex; flex-wrap: wrap; gap: 16px; align-items: center; padding: 12px 24px; border-bottom: 1px solid #bbb; background: #fff; }
.site-header nav a, .site-footer a { margin-right: 12px; }
.brand { font-weight: 700; font-size: 20px; text-decoration: none; }
.search { display: flex; gap: 4px; margin-left: auto; }
.icon-button { width: 40px; height: 40px; border: 1px solid #555; background: #fff; cursor: pointer; }
.page { max-width: 960px; margin: 0 auto; padding: 24px; }
.notice { padding: 8px 24px; background: #eef3f6; color: #222; }
.hero { padding: 40px 24px; color: #fff; background: linear-gradient(90deg, #123a52, #1f5c4a); }
.promo { padding: 28px 24px; font-size: 18px; color: #fff; }
.promo-photo { background-image: url(/assets/banner.svg); background-size: cover; }
.promo-plain { background: #123a52; }
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 16px; }
.card { border: 1px solid #bbb; padding: 12px; }
.card img { width: 100%; height: auto; }
.stock { color: #a9a9a9; }
.stock-dark { color: #3d3d3d; }
.tip { color: #9fb8a4; }
.tip-dark { color: #24522e; }
.fields { display: flex; flex-direction: column; gap: 12px; max-width: 420px; }
.field-label, .field label { display: block; font-weight: 600; }
input, select, textarea { font: inherit; padding: 6px; border: 1px solid #555; max-width: 100%; }
.button { font: inherit; padding: 8px 16px; border: 0; background: #0b4f7a; color: #fff; cursor: pointer; }
.error { color: #8c1010; font-weight: 600; }
table { border-collapse: collapse; }
th, td { border: 1px solid #bbb; padding: 6px 12px; text-align: left; }
iframe { border: 1px solid #555; display: block; }
.site-footer { border-top: 1px solid #bbb; padding: 16px 24px; }
`;

const js = `
const views = document.querySelector('[data-views]');
if (views) {
  const show = (path) => {
    const template = document.querySelector('template[data-path="' + path + '"]');
    if (!template) return;
    document.getElementById('view').replaceChildren(template.content.cloneNode(true));
    document.title = template.dataset.title;
  };
  views.addEventListener('click', (event) => {
    const control = event.target.closest('[data-to]');
    if (!control) return;
    event.preventDefault();
    history.pushState({}, '', control.dataset.to);
    show(control.dataset.to);
  });
  window.addEventListener('popstate', () => show(location.pathname));
}
const topic = document.getElementById('topic');
if (topic) {
  const options = [...document.querySelectorAll('.topics li')];
  topic.addEventListener('input', () => {
    options.forEach((li) => { li.hidden = !li.textContent.toLowerCase().includes(topic.value.toLowerCase()); });
  });
  topic.addEventListener('keydown', (event) => {
    if (event.key !== 'Tab') return;
    event.preventDefault();
    const match = options.find((li) => !li.hidden);
    if (match && topic.value) topic.value = match.textContent;
  });
}
`;

const svg = (body, w = 320, h = 200) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}">${body}</svg>`;

export const ASSETS = {
  '/assets/shop.css': ['text/css; charset=utf-8', css],
  '/assets/shop.js': ['text/javascript; charset=utf-8', js],
  '/assets/banner.svg': ['image/svg+xml', svg('<rect width="960" height="120" fill="#f2d9a8"/><circle cx="780" cy="50" r="90" fill="#fff6df"/><rect y="90" width="960" height="30" fill="#7fa88a"/>', 960, 120)],
  '/assets/map.svg': ['image/svg+xml', svg('<rect width="320" height="200" fill="#e4ecd9"/><path d="M0 120H320M140 0V200" stroke="#fff" stroke-width="14"/><circle cx="140" cy="120" r="10" fill="#8c1010"/>')],
  '/favicon.ico': ['image/svg+xml', svg('<circle cx="16" cy="16" r="14" fill="#0b4f7a"/>', 32, 32)],
  ...Object.fromEntries(PRODUCTS.map((p) => [`/assets/${p.slug}.svg`,
    ['image/svg+xml', svg(`<rect width="320" height="200" fill="#f1f1ee"/><rect x="100" y="40" width="120" height="120" rx="16" fill="${p.colour}"/>`)]])),
};

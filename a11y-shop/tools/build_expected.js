// Expands key/seeded.js into expected.json. `--check` only verifies that the file is current.
import { readFileSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { exceptions, findings, notDetectable, otherRoutes, pages } from '../key/seeded.js';

const FILE = new URL('../expected.json', import.meta.url);

export function build() {
  const variants = {};
  for (const variant of ['broken', 'fixed', 'partial']) {
    const list = pages.map((page) => ({
      id: page.id, path: page.path, status: 200, requiresLogin: false, setup: [], inNavigation: true, dataAttributes: true,
      deterministic: true, ...page,
      findings: findings
        .filter((f) => f.variants.includes(variant) && (f.pages === 'all' || f.pages.includes(page.id)))
        .map(({ pages: _p, variants: _v, ...f }) => ({ ...f, frame: f.frame ?? null })),
      notDetectable: notDetectable.filter((d) => d.pages.includes(page.id))
        .map(({ pages: _p, ...d }) => ({ ...d, rule: null, result: 'not-detectable', frame: null })),
    }));
    const all = list.flatMap((p) => p.findings);
    const count = (result) => all.filter((f) => f.result === result).length;
    variants[variant] = {
      totals: { pages: list.length, violations: count('violation'), incomplete: count('incomplete'),
        notDetectable: list.reduce((n, p) => n + p.notDetectable.length, 0) },
      pages: list,
    };
  }
  return { schemaVersion: 1, axeCore: '4.13.0', counting: 'One finding per element per page.', exceptions, otherRoutes, variants };
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const text = `${JSON.stringify(build(), null, 2)}\n`;
  if (process.argv.includes('--check')) {
    const current = readFileSync(FILE, 'utf8').replaceAll('\r\n', '\n') === text;
    console.log(current ? 'expected.json is current' : 'expected.json is stale: run npm run key');
    process.exit(current ? 0 : 1);
  }
  writeFileSync(FILE, text);
  console.log(Object.entries(build().variants).map(([v, { totals }]) => `${v}: ${JSON.stringify(totals)}`).join('\n'));
}

# Harbor Mutual Claims Monitor (Angular 20 UI)

The UI of DESIGN.md section 9: Dashboard, Claims, Claim detail, Files and File detail
(step 13: 837 uploads and their outcome), Queues, Errors and Submit.
Standalone components, signals, zoneless change detection, Angular Material. It talks only to
the monitoring API (section 8) through relative `/api/...` URLs and refreshes every 2 s.

## Commands (run in `ui`)

| What | Command |
|---|---|
| Install dependencies (once, and after `package.json` changes) | `npm ci` |
| Unit tests, headless Chrome | `npm run test:ci` |
| Unit tests, watch mode | `npm test` |
| Production build to `dist\claimsui\browser` | `npm run build` |
| Dev server on http://localhost:4240 (proxies `/api` to http://127.0.0.1:8740) | `npm start` |

## Running it against the real pipeline

The API serves the built UI on its own port, as in a deployment (section 15):

```powershell
npm run build                     # in ui
.venv\Scripts\python.exe -m claimsapi --ui-dir ui\dist\claimsui\browser   # from claims-services
# open http://127.0.0.1:8740
```

For UI work, run `python -m claimsapi` (port 8740) and `npm start`, then open http://localhost:4240.

## Tests

* **Unit and component tests** (`*.spec.ts`, Jasmine + Karma): formatting, the pipeline rules
  (queue levels, service health, timeline), the random claim generator, polling, the API client and
  every page against a fake HTTP backend.
* There are no black-box UI tests here: the UI is part of the system under test, and the tools that
  test it from the outside live with the test platforms, not in this repository. Every element a test
  reads or clicks has a `data-testid` attribute.

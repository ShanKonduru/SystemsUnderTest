# Harbor Mutual SAST lab

A small, deliberately vulnerable code base with ground truth, for SAST triage agents (iHarmony's SAST Triage Agent):
the code under scan is `target/`, an internal claims desk (Python/Flask) with a Node notifier. **Never deploy or
run it outside a sandbox**; all data, tokens and accounts in it are fictitious.

| Path | What it is |
|---|---|
| `target/` | The code to scan (`claimsdesk/`, `notifier/`, `tests/fixtures/`, `requirements.txt`, `notifier/package-lock.json`) |
| `expected_findings.yaml` | Ground truth: every finding bandit, semgrep, gitleaks, pip-audit and trivy report on `target/` (Safety by CVE; it wasn't run), triaged (true or false positive, reachable or not), plus safe lookalikes no scanner reports (`negatives`) |
| `patches/` | Two PRs for delta mode, `pr-new-vuln.patch` (adds one vulnerability) and `pr-clean.patch` (touches clean code only), and `expected_delta.yaml` |
| `tools/scan.py` | Runs the scanners and checks the manifest against them, both ways |
| `tests/` | Offline checks (CI): every manifest entry points at its code, the patches apply and match their deltas |

## What is seeded

True positives: SQL injection, OS command injection (Python and JavaScript), unsafe deserialization (pickle, PyYAML
`FullLoader`), unsalted SHA-1 password hashes, a hardcoded production token, path traversal.

False positives that scanners report: a concatenated query that only adds `?` placeholders, an `ORDER BY` from an
allow-list, `subprocess` with a fixed argument list, MD5 for an ETag, a token in a test fixture, import-level
warnings.

Dependencies: PyYAML 5.3.1 and lodash 4.17.15 are imported by shipped code (reachable); mistune 0.8.4 and
minimist 1.2.5 are pinned but never imported (not reachable). Everything else in `requirements.txt` is pinned to a
version with no known advisory.

## Scanning

Scan `target/` as the root (manifest paths are relative to it):

```bat
cd sast-lab\target
bandit -r . -f json
semgrep scan --no-git-ignore --config p/default --config p/python --config p/flask --config p/javascript --config p/security-audit --json .
gitleaks dir . -r gitleaks.json
pip-audit -r requirements.txt --no-deps -f json
safety check -r requirements.txt --json
trivy fs --scanners vuln,secret -f json .
```

`--no-git-ignore` matters for semgrep only when the files aren't tracked by git (a copy). `gitleaks git` on the
repository history finds the same two secrets.

To re-check the manifest (local; needs the scanners, semgrep via `SEMGREP=<exe>` if it isn't on the PATH, and the
network for semgrep's rules and the advisory databases):

```bat
cd sast-lab
python tools\scan.py                       :: target\ against expected_findings.yaml
python tools\scan.py --delta pr-new-vuln   :: target\ with the patch applied, against base + delta
```

Advisory databases grow: mistune 0.8.4's list in particular will get longer. Match dependency findings on package
and version; `scan.py` then reports a new advisory as "not in the manifest", and the entry gets the new id.

## PR delta mode

Each change exists as a patch and as a branch on `origin` with the same content on top of the commit that added the
lab:

| Change | Patch | Branch | Expected |
|---|---|---|---|
| Adds a vulnerability | `patches/pr-new-vuln.patch` | `sast-lab/pr-new-vuln` | one new SQL injection, `SAST-101` |
| Clean change | `patches/pr-clean.patch` | `sast-lab/pr-clean` | nothing new, nothing resolved |

Apply a patch from the repository root with `git apply sast-lab/patches/<patch>`, or inside a copy of `target/` with
`git apply -p3 <patch>`.

## Manifest format

`schema_version: 1`. Each finding: `id`, `kind` (`code` | `secret` | `dependency`), `file`, `line`,
`report_lines`, `snippet`, `cwe`, `title`, `verdict` (`true_positive` | `false_positive`), `reachable` (boolean),
optional `duplicate_of`, `rationale`, `severity`, and `tools`: scanner → rule or advisory ids it reports there.
Dependency findings add `ecosystem`, `package`, `version`, `fixed_in`, `declared_in`, `reachable_via` (import sites)
and `reachable_advisories` (advisories whose vulnerable function shipped code calls).

## Tests

```bat
cd sast-lab
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt pytest pytest-cov ruff
.venv\Scripts\python -m ruff check tests tools
.venv\Scripts\python -m pytest -q --cov
```

Changing anything under `target/` means updating the manifest (and the patches if their context moved) and running
`tools\scan.py`. Lint never runs on `target/`.

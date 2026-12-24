# Harbor Mutual claims desk

A small internal service for claims adjusters: claim search, PDF exports, batch and rule imports, document
downloads and adjuster accounts (Flask, SQLite), plus a Node notifier that mails claim notices.

```bat
python -m pip install -r requirements.txt
set CLAIMS_DB=claims.db
set CLAIMS_SECRET_KEY=<random>
python -m claimsdesk
```

The notifier: `cd notifier && npm ci && node index.js <claim-id> <recipient>`.

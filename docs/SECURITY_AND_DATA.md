# Security, secrets, and CSV operations

## Start with the trust boundary

This is a **public-read demo**, not a private multi-user production system. All GET endpoints—including imported power readings, operational data, and investigations—can be read by anyone who reaches the site. Do not upload confidential data to a public deployment. A deployment containing real sensitive data needs an authenticated private gateway/SSO protecting the **entire application**, authorization per user/role, audit logging, and a security review. Admin-token protection below only protects changes, not public reading. It is not a substitute for SSO, rate limiting, or a WAF. No software can guarantee complete security.

The application runs on the hosting provider's infrastructure. HTTPS encrypts traffic between browser and TLS terminator; a vault restricts access to credentials. Neither hides secrets or plaintext data from a sufficiently privileged infrastructure operator or a compromised application while it is processing the data. Similarly, a configured external LLM receives the anomaly context sent to it; leave `LLM_API_KEY` empty or set `LLM_DISABLED=true` if this is not acceptable. Do not commit production data or credentials to GitHub.

## What is implemented

- Public GET requests; API-changing methods require `Authorization: Bearer <APP_ADMIN_TOKEN>` (minimum 32 characters). If no token is configured, writes are disabled. `/healthz` remains public. The browser prompts for the administrator token the first time it receives a 401 and stores it in that tab's session storage; close the tab to clear it. This is a shared admin secret, not individual identities. Do not type your LLM API key into the prompt. JS or browser extensions with access to the tab could see this token.
- Exact-origin CORS (blank means no cross-origin browser access); `nosniff` and no-store on API responses; non-root container user. API key stays on the server and the configured LLM URL must use HTTPS. HTTPS for the app must be provided and enforced by the hosting ingress; the Python server itself does not terminate TLS.
- The sample database is SQLite and **not application-level encrypted**. For sensitive deployments use managed PostgreSQL with encrypted storage and backups, private networking, least-privilege credentials and certificate-verified TLS (`sslmode=verify-full`, configured trusted CA and matching hostname). Confirm these settings with your actual database provider. SQLAlchemy bind parameters protect ordinary queries from SQL injection; this is not a substitute for a full audit.
- 100 MiB default CSV file cap (`MAX_CSV_UPLOAD_MB`), configurable. The parser caps file bytes, but the web framework spools multipart requests before this check. Configure ingress request-size limits, timeouts, rate limiting, and disk quotas as well. Ingress limits must be slightly larger than the file limit for multipart overhead. Never assume unlimited uploads are safe.
- `.env`, local DB, untracked CSVs and `private_data/` are ignored by Git. The explicitly allowlisted synthetic sample CSVs can be committed even in a new repository; already tracked files remain tracked. Git ignore is not a security boundary and does not remove previously committed secrets. Check `git status` and GitHub secret scanning; rotate any credential that was ever committed.

## Create and use separate secrets (Windows)

1. Generate a unique token **on your own computer** with your project's venv:
   ```powershell
   .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
   Save it in your password manager or vault. Don't paste it into a GitHub issue, code, command history, README, screenshot, video, or chat.
2. For local use, copy `.env.example` to `.env` and privately set `APP_ADMIN_TOKEN` there; the file is ignored by Git. Restart the backend. For a public deployed demo, the same token must be provisioned **on that deployed server**, not in the React build. Keep `PUBLIC_DEMO_WRITE_ENABLED=false`.
3. In Infriqa or its underlying cloud platform, use the deployment's **secret / environment variable settings**, or connect a supported managed secrets vault. Create secrets named `APP_ADMIN_TOKEN`, `LLM_API_KEY` (optional), and `DATABASE_URL` (if externally provisioned). Mark them secret and restrict who can read/update them. Inject them **only into the backend runtime** as variables with those names. If Infriqa offers a vault reference or managed identity, grant the service identity read access only to the specific secrets. The exact UI and whether direct vault integration is supported depend on your Infriqa account; verify in the current portal rather than assuming it exists.
4. Restart/redeploy as required. Try opening the app; an upload prompts for the **admin token**, not your LLM key. Open DevTools / the built frontend and confirm there is no LLM key. Don't expose keys with `VITE_` names: Vite embeds those in public JavaScript.
5. Restrict LLM provider keys to the smallest available permissions, set spend limits/alerts, use separate dev and production credentials, and rotate/revoke on suspected disclosure. Configure ingress throttling and alerts: the app has no built-in distributed rate limiter or account lockout. Rotating `APP_ADMIN_TOKEN` logs out existing tabs after their next write. Rotate database credentials with your provider.

Never claim this token makes public GET data private. For private API access, put the whole app behind SSO/access proxy or implement and independently audit proper authentication and authorization.

## Import formats and semantics

In **Utilities**, choose a CSV and, when prompted, supply the configured admin token. Request failures can also come from host/proxy upload caps or timeouts. Two formats:

1. `building_id,timestamp,consumption_kwh` (optional `temperature_c,occupancy_est,source`): creates or updates campus energy readings. Duplicate building/timestamp pairs update existing values, so back up first. Timestamps are interpreted as UTC if no timezone is supplied. See sample files. This drives existing building views, forecasts and anomaly workflows.
2. Historical power file: `Date` and exactly one target `Electricity_kW` or `Cooling_kW`. Dates supported include `YYYY-MM-DD HH:MM:SS` and `DD-MM-YYYY HH:MM`. Every original column is stored in compressed form with the normalized target. Entries are assigned to **CS Block** for demonstration at the user’s request; the original files do not establish their real-world building. The source timezone is unknown and remains unspecified. kW is not kWh; values are not converted or used in the existing energy totals, anomaly detection, or trained 5-building model. Importing the same metric and timestamp again updates it; duplicates within a single file are rejected. Check the import audit and rejection samples. The original feature columns remain in the database; the UI summarizes the data. The public `GET /api/energy/power-datasets/readings?metric=cooling&include_original=true` also returns original columns, so do not upload confidential records to a public app.

The two supplied files each contain 28,161 rows. They were imported into the workspace's local SQLite database; **that database and the files are intentionally not committed**. To populate a separate Windows or Infriqa database, upload both files again via its Utilities page or run the following from the project root against that database (set `DATABASE_URL` securely in the environment first if importing remotely):

```powershell
.\.venv\Scripts\python.exe scripts\import_power_data.py "C:\path\to\electricity_kw_test.csv" "C:\path\to\cooling_kw_test.csv"
```

Cloud deployment is not automatically populated by the local database. Persistent managed PostgreSQL or another supported persistent store is needed to retain imports across container replacements. Back it up, test restoration, verify TLS, and restrict network access. SQLite container fallback may disappear on redeploy. `Base.metadata.create_all` creates the new table but does not perform general schema migrations; back up before deployment and use a proper migration system for future changes.

## Deployment checklist

- Enforce HTTPS and secure TLS at ingress; protect the origin so clients cannot bypass it. Set a correct maximum request body, request timeout, WAF and rate limits.
- For sensitive data, enforce authentication on every route at a trusted gateway, and implement user/role-level access; keep DB private and encrypt storage and backups. Audit access and test restores.
- Set runtime secrets, use a separate least-privilege DB account, disable publicly exposed database ports, and avoid default sample passwords outside local development.
- Public demo means public API: verify using an incognito browser. Verify unauthenticated POST returns 401 (or 503 if not configured) and authorized POST works over HTTPS.
- Configure alerts, secret rotation, patching, dependency scanning, backups, and an incident response plan. A successful test suite is not a penetration test or proof of complete security.

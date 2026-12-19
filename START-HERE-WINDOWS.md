# Start CampusMind AI on Windows

This package contains the complete application source, trained ML artifacts, a prebuilt frontend, and a local SQLite database populated with demo data and the two supplied historical datasets. It does **not** contain Python, Node.js, virtual environments, npm dependencies, `.env`, admin tokens, or Git history.

## Run locally

1. Extract the ZIP and open PowerShell in the extracted `campusmind-ai` folder (the one containing `Dockerfile`). Install Python if necessary. A Python version compatible with the dependencies, such as Python 3.12, is recommended.
2. Run:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
   Copy-Item .env.example .env
   ```

   If you already have an `.env`, **do not overwrite it**; keep or back it up instead. `.env` contains private settings and is ignored by Git.
3. To enable uploads and other changes, generate a new private admin token:

   ```powershell
   .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
   notepad .env
   ```

   Copy the generated token into the `APP_ADMIN_TOKEN=` line in `.env`, save, and close the editor. Never commit or share the token. The admin token is separate from an optional LLM provider API key.
4. Start the backend from the same folder:

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
   ```

   When startup is complete, visit **http://127.0.0.1:8000**. The included prebuilt frontend is served by the backend. Keep the terminal open. The first startup may take time while the ML model loads. Stop with Ctrl+C. If port 8000 is busy, choose another port and open that port in the browser.

5. Open **Utilities → Imported historical power datasets**. Electricity and cooling each show 28,161 records assigned to **CS Block** for demonstration. The original building and timezone were not provided; the assignment is not verified source metadata. Power is in kW and is kept separate from kWh totals and forecasts.

You do not need Node.js to view the included frontend build. If you edit the frontend, install Node.js LTS and rebuild:

```powershell
cd frontend
npm.cmd ci
npm.cmd run build
cd ..
```

Restart the backend, then refresh the page. To run the test suite from the project root:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

## Data, GitHub and deployment

- `data/campusmind.db` is the populated local database; `private_data/` holds your original source CSVs. **Treat the ZIP, database, and CSVs as private.** The app itself is public-read by default, so anyone who can reach a deployment can read its API data; protect the entire app with an authenticated gateway before using sensitive data.
- The local database, `private_data/`, and new untracked CSVs are ignored by Git, and `data/` and `private_data/` are excluded from Docker build context. The three explicitly allowlisted synthetic sample CSVs can be committed even in a new repository. Never force-add private data or commit `.env`. Check `git status` before pushing. Git ignore does not remove files already committed in a previous repository.
- Git and Docker do **not** transfer the populated local database or your private source CSVs to the cloud. Configure a persistent database in the deployed service and upload the two CSVs through its Utilities page. Configure the administrator token as a runtime secret first. Hosted storage, TLS, authentication and backup settings must be configured separately.
- The included database is SQLite and is not encrypted at rest. Your hosting provider may be able to access data and secrets during processing. See `docs/SECURITY_AND_DATA.md` for security limitations, the 100 MiB default upload limit, secrets, and deployment instructions.
- This ZIP has no `.git` directory. To update your existing GitHub repository, first back up local changes, then copy or compare the project files into your existing Git working tree. Avoid overwriting an existing database you want to retain. Review and commit only the intended source changes.

# Masar handoff · 25 December 2026

The course checkpoint extends this handoff. See evaluation/README.md for the experiment and updated test instructions. The test count below refers to the original archive.

## Start on Windows

1. Extract the whole ZIP to a new writable folder. Keep the files together.
2. Install Python 3.11 or newer with the Python launcher or add Python to PATH. Python 3.12 is the tested version.
3. Double-click **Start Masar.cmd**. The first launch creates a private Python environment and downloads dependencies, so it needs internet access. Later launches reuse the environment.
4. Open http://127.0.0.1:8765/ and keep the terminal open. Press Ctrl+C to stop. If another copy is running, close that copy first or change the port in the launcher.

## First use

- **Local only** — upload a readable PDF, DOCX, TXT or Markdown CV up to 10 MB. Basic contact extraction, CV review, editing and PDF export work locally. Scanned image PDFs need OCR first.
- **Automatic matching** — open AI settings, connect OpenRouter, then use **Discover → Match from CV**. With AI connected, uploading a CV can start a paid search. No profile form is required. Review search ideas and adjust filters if needed. Missing locations default to remote.
- **Check all emails** compares recruiting addresses with public source pages. It does not verify inbox delivery or send a test message.
- **Applications** — select roles, prepare drafts and review them. Email sending requires SMTP setup, approval and a separate send confirmation. Gmail uses an app password and encrypted port 465. External application forms require manual completion.

## What travels with this copy

This archive contains the current working source, including changes beyond base commit 8e74e37, UI assets, tests, dependency manifest, lockfile and launchers. The package version is still 0.3.0. The extracted files are the handoff version. Cloning the upstream repository may give a different version.

No Git history, Python environment, API keys, mail passwords, personal CVs, saved applications, databases or generated PDFs are included. The new installation starts empty. On the original computer, keep the existing project directory intact. If you need a private migration, stop both servers and back up data/ and output/ separately. The database can reference absolute CV paths, so a moved installation may need the CV uploaded again. Replacing a CV resets pending approvals.

Keep the server on loopback. Enter secrets in Settings each time the process restarts. Hosted discovery sends relevant CV content to the chosen provider. AI extraction uses OpenRouter even if a different search provider is selected. Provider availability and rates can change.

## Developer handoff

- main.py runs the development server with reload. masar_app/app.py handles FastAPI, SQLite, search, source checks, SMTP and approval gates.
- masar_app/profile_extraction.py validates CV facts against source quotes and checks model price caps. masar_app/cv_studio.py owns the writing review and PDF export.
- static/index.html, app.js, profile-extraction.js, studio.js, styles.css and workspace.css are served directly. No frontend build is required.
- OpenRouter discovery defaults to deepseek/deepseek-v4.1-flash-1214. Solar Mini 4.5 and Inkling 2 Mini handle extraction. OpenAI and Ollama are optional alternatives.

With uv installed, run these commands from the extracted Masar folder to use the locked environment.

~~~sh
uv sync --frozen --extra dev
uv run --frozen --extra dev python -m pytest
uv run --frozen --extra dev python -m uvicorn masar_app.app:app --host 127.0.0.1 --port 8765
~~~

Without uv, use the Windows launcher or the pip instructions in README.md. For macOS or Linux, use python3.12 -m venv .venv and replace Windows Python paths with .venv/bin/python. Run python -m pytest inside the environment with the dev extra installed. Expect 26 tests. Node is optional for checking the three browser scripts with node --check.

For an acceptance check, use a fictional text CV, confirm it works with no name or email, review the CV locally, and check the demo shortlist. Use mocked providers for tests. Live search and email delivery require separate account setup.

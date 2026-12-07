# Signal Scout

Signal Scout is a local, dependency-free website scraper with a graphical web interface (GUI). You provide a list of domains you own or are authorized to assess; it visits their public website pages on your computer and gathers email addresses that are already publicly displayed there.

[![Checks](https://github.com/saimeeraa/signal-scout/actions/workflows/checks.yml/badge.svg)](https://github.com/saimeeraa/signal-scout/actions/workflows/checks.yml)

Repository: [github.com/saimeeraa/signal-scout](https://github.com/saimeeraa/signal-scout)

> **Responsible use:** Only scan domains you control or have explicit permission to assess. Signal Scout does not guess addresses, bypass access controls, or collect credentials.

## What it does

Signal Scout accepts a list of authorized domain names—not an email list—and checks a small, controlled set of public website pages for business email addresses that are already visible in page text or exposed through `mailto:` links. It produces a clean result list with the email, domain, source page, and discovery type.

The GUI runs on your own computer at `127.0.0.1`. The local server performs the website requests, while the browser GUI displays progress and results. No domain list or extracted results are uploaded to a Signal Scout cloud service.

## How it works

1. You paste domain names into the local GUI; the dashboard normalizes them and removes duplicates.
2. The local Python server tries normal HTTPS, `www`, and HTTP variants.
3. It reads `robots.txt` when available and stays on the same host.
4. It checks the home page and common contact/about/support/team/legal paths.
5. It extracts visible email patterns and `mailto:` links without generating or guessing addresses.
6. Duplicate addresses found on multiple pages are collapsed into one result.
7. Live activity, errors, source URLs, exports, and browser-local scan history make the work auditable.

## Why it is useful

- Quickly turns an authorized domain list into a reviewable contact file.
- Keeps the source page beside every result for verification.
- Makes failures understandable by showing DNS, HTTP, TLS, redirect, and no-result messages.
- Keeps earlier scans separate so results can be compared or exported later.
- Runs locally without an external enrichment account, API key, or npm dependency.
- Gives you a simple GUI instead of requiring command-line scraper knowledge.

## Data and privacy

The server listens on `127.0.0.1` only. Scan history is stored in the browser's local storage on the computer where the dashboard is used. The project does not include a database, analytics, or a remote data service.

## Features

- Paste domains one per line, separated by commas, or separated by spaces.
- Checks a bounded set of public home, contact, about, team, support, and legal pages.
- Extracts visible email text and `mailto:` links only.
- Shows live queued, page-checking, found, no-result, and error activity.
- Retries normal HTTPS, `www`, and HTTP variants with useful failure details.
- Collapses duplicate emails found across multiple pages.
- Stops long scans while retaining partial results.
- Saves completed scans in a separate browser-persistent **Saved history** tab.
- Copies or downloads results as CSV, JSON, TXT, or Markdown.
- Runs locally on Windows 11 with Python's standard library; no npm packages or API keys are required.

## Requirements

- Python 3.9 or newer
- A modern browser: Chrome, Edge, Firefox, or Safari
- No third-party Python packages, Node.js, database, or API key

## Run on Windows

Open PowerShell:

```powershell
cd "C:\path\to\email-finder-dashboard"
python server.py
```

You can also double-click `run.bat`. If the `python` command is unavailable, install Python from [python.org](https://www.python.org/downloads/windows/) and enable **Add Python to PATH** during setup.

## Run on Linux

Open a terminal:

```bash
cd /path/to/email-finder-dashboard
python3 server.py
```

You can also run `./run.sh` after making it executable:

```bash
chmod +x run.sh
./run.sh
```

On Debian/Ubuntu, install Python if needed with `sudo apt install python3`.

## Open and stop the dashboard

On either operating system, open [http://127.0.0.1:8765](http://127.0.0.1:8765), paste your authorized domain list, and select **Scan public pages**. Stop the server with `Ctrl+C`.

The server binds to `127.0.0.1` only, so it is available locally and is not exposed to the network by default.

## Scan boundaries

The scanner stays on the same host, uses a descriptive local user agent, respects `robots.txt` when available, applies a small request gap, limits each domain to eight pages, and caps each HTML response at 1.5 MB. Some sites will return no result because they hide contact details behind forms, JavaScript, login walls, or anti-bot systems.

## Disclaimer

This project is provided for authorized research and legitimate business workflows only. **We are not responsible for misuse of the software, unlawful scanning, privacy violations, spam, service disruption, blocked requests, inaccurate results, or any direct or indirect loss resulting from its use.** You are responsible for permission, legal compliance, data protection, and how exported contact data is handled.

## Development checks

```powershell
python -m py_compile server.py
node --check app.js
```

## Credits

Created and maintained by **Shaik Sai Meera**.

- Instagram: [shaiksaimeera](https://www.instagram.com/shaiksaimeera/)
- Facebook: [sai.nandigama](https://www.facebook.com/sai.nandigama)
- Personal website: [shaiksaimeera.in](https://shaiksaimeera.in/)

## License

MIT. See [LICENSE](LICENSE).

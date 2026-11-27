# cold_mailer

Schedules and sends personalised research-internship emails from an IITB webmail
account through GitHub Actions, one email per minute, inside 07:30-14:30 in each
professor's local time, skipping weekends and local holidays.

**This repo is public, so it holds code only.** The professor list, drafts, queue and
dashboard data are AES-GCM encrypted (`*.enc`, key in the `DATA_KEY` secret). Logs
show only internal IDs such as `P0123`.

## Layout
- `src/normalize.py`: Excel -> `data/professors.json` (local, git-ignored)
- `src/scrape_iimk.py`: fills missing IIM Kozhikode research areas from official profiles
- `src/holidays_build.py`: builds `holidays.csv`
- `src/crypto.py`: AES-GCM helpers (`python -m src.crypto genkey|encrypt|decrypt`)
- `src/scan.py`: pre-push leak scan (also installed as `.git/hooks/pre-push`)
- drafts, scheduler, runner and dashboard modules arrive in later steps
- `tests/`: `pytest`

## Setup
```
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m pytest
```
Secrets (GitHub -> Settings -> Secrets -> Actions): `SENDER_EMAIL`, `SMTP_USER`,
`SENDER_APP_TOKEN`, `DATA_KEY`, `DASHBOARD_PASSPHRASE`.

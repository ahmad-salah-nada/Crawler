download_ppd_reports
====================

Minimal CLI to enumerate and download Public Plans Data financial report PDFs (ACFR/Financial Reports, Actuarial Valuations, Investment Policies) using the site’s own AJAX endpoints.

Requirements
- Python 3.8+
- Install deps: `python3 -m pip install requests beautifulsoup4`

Quick Start
- Dry run (no downloads):
  - `python3 download_ppd_reports.py --states MA --limit-plans 1 --limit-years 1 --dry-run --manifest manifests/sample.csv --output downloads_sample`
- Download the same sample:
  - `python3 download_ppd_reports.py --states MA --limit-plans 1 --limit-years 1 --manifest manifests/sample.csv --output downloads_sample`
- Full run (all states/plans/years):
  - `python3 download_ppd_reports.py --manifest manifests/all.csv --output downloads`
  or
  - `python3 download_ppd_reports.py`

Output
- Files saved as: `output/<STATE>/<PLAN_NAME>/<YEAR>/<TYPE>.pdf`
- Manifests (CSV + JSON) include: state, plan_id, plan_name, year_token, resolved_year, type, url, filename, local_path

CLI Flags
- `--states` limit to specific states (e.g., `MA CA TX`).
- `--delay` seconds between requests (default 0.5).
- `--overwrite` replace existing files.
- `--manifest` CSV path (JSON written alongside).
- `--dry-run` enumerate only (no downloads).
- `--limit-plans`, `--limit-years` for quick smoke tests.

Why This Approach
- Uses the site’s own AJAX API (`admin-ajax.php` with `state-plans`, `plan-report-years`, `plan-reports`), so data is complete and stable.
- No headless browser needed: fast, simple, and reliable HTML parsing.
- Polite and safe: small delays, sanitized paths, `.part` files before rename.

Notes
- Be courteous with `--delay`. `robots.txt` allows the AJAX endpoint, but avoid excessive traffic.

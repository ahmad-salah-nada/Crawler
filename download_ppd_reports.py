#!/usr/bin/env python3
"""Fetch financial report PDFs from publicplansdata.org using its AJAX workflow."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Iterable, List, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://publicplansdata.org"
AJAX_URL = f"{BASE_URL}/wp-admin/admin-ajax.php"
DOWNLOAD_PAGE = f"{BASE_URL}/resources/download-avs-cafrs/"
USER_AGENT = "austinai-scraper/0.1 (+https://publicplansdata.org/)"

STATE_SELECTOR_ID = "ppd-download-state"
PLAN_SELECTOR_ID = "ppd-download-plan"
YEAR_SELECTOR_ID = "ppd-download-year"

REPORT_LINK_CLASS = "ppd-report-link"
# Filenames follow patterns like `AL_AL-ERS-TRS_CAFR_2001_1_2.pdf` or `..._2001.pdf`.
# Capture the 4-digit year nearest the extension while tolerating extra numeric suffixes.
REPORT_FILENAME_PATTERN = re.compile(r"_(\d{4})(?:_[0-9A-Za-z]+)*\.pdf$", re.IGNORECASE)

DEFAULT_DELAY = 0.1
DEFAULT_TIMEOUT = 20


@dataclass
class Report:
    state: str
    plan_id: str
    plan_name: str
    year_token: str
    report_type: str
    url: str
    filename: str
    resolved_year: Optional[str]

    def output_path(self, root: Path) -> Path:
        # Keep directory structure aligned with the year token requested from the API.
        # This prevents older filenames from being placed under earlier folders when
        # callers restrict downloads via --limit-years.
        year_segment = self.year_token or self.resolved_year or "unknown-year"
        safe_plan = sanitise(self.plan_name)
        safe_type = sanitise(self.report_type)
        return root / self.state / safe_plan / year_segment / f"{safe_type}.pdf"


def sanitise(name: str) -> str:
    name = name.strip().replace("/", "-")
    name = re.sub(r"[^A-Za-z0-9 ._-]", "_", name)
    name = re.sub(r"\s+", " ", name)
    return name.strip() or "unknown"


def build_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    return session


def fetch_states(session: requests.Session) -> List[tuple[str, str]]:
    resp = session.get(DOWNLOAD_PAGE, timeout=DEFAULT_TIMEOUT)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    select = soup.find("div", id=STATE_SELECTOR_ID)
    if not select:
        raise RuntimeError("Could not locate state selector block")
    options = select.find_all("option")
    states: List[tuple[str, str]] = []
    for option in options:
        value = str(option.get("value") or "").strip()
        if not value or value == "default":
            continue
        label = option.text.strip() or value
        states.append((value, label))
    if not states:
        raise RuntimeError("No states found in selector")
    return states


def fetch_plans(session: requests.Session, state: str, delay: float) -> List[tuple[str, str]]:
    params = {
        "action": "ppd_fetch_report_data",
        "type": "state-plans",
        "state": state,
    }
    resp = session.get(AJAX_URL, params=params, timeout=DEFAULT_TIMEOUT)
    time.sleep(delay)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    output = []
    for option in soup.find_all("option"):
        plan_id = str(option.get("value") or "").strip()
        if not plan_id:
            continue
        name = option.text.strip()
        output.append((plan_id, name))
    return output


def fetch_year_tokens(session: requests.Session, plan_id: str, delay: float) -> List[str]:
    params = {
        "action": "ppd_fetch_report_data",
        "type": "plan-report-years",
        "planid": plan_id,
    }
    resp = session.get(AJAX_URL, params=params, timeout=DEFAULT_TIMEOUT)
    time.sleep(delay)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    return [option.text.strip() for option in soup.find_all("option") if option.text.strip()]


def fetch_reports(session: requests.Session, plan_id: str, year_token: str, delay: float) -> List[Report]:
    params = {
        "action": "ppd_fetch_report_data",
        "type": "plan-reports",
        "planid": plan_id,
        "fy": year_token,
    }
    resp = session.get(AJAX_URL, params=params, timeout=DEFAULT_TIMEOUT)
    time.sleep(delay)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    reports: List[Report] = []
    links = soup.find_all("a", class_=REPORT_LINK_CLASS)
    for link in links:
        href = link.get("href")
        if not href:
            continue
        url = urljoin(BASE_URL, str(href))
        report_type = link.text.strip() or "report"
        filename = Path(url).name
        resolved_year = resolve_year_from_filename(filename)
        reports.append(Report(
            state="",
            plan_id=plan_id,
            plan_name="",
            year_token=year_token,
            report_type=report_type,
            url=url,
            filename=filename,
            resolved_year=resolved_year,
        ))
    return reports


def resolve_year_from_filename(filename: str) -> Optional[str]:
    match = REPORT_FILENAME_PATTERN.search(filename)
    if match:
        return match.group(1)
    return None


def download_file(session: requests.Session, url: str, destination: Path, overwrite: bool, delay: float) -> None:
    if destination.exists() and not overwrite:
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with session.get(url, timeout=DEFAULT_TIMEOUT, stream=True) as resp:
        resp.raise_for_status()
        tmp_path = destination.with_suffix(destination.suffix + ".part")
        with tmp_path.open("wb") as fh:
            for chunk in resp.iter_content(chunk_size=64 * 1024):
                if chunk:
                    fh.write(chunk)
        tmp_path.replace(destination)
    time.sleep(delay)


def write_manifest(reports: Iterable[Report], manifest_path: Path, output_root: Path) -> None:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with manifest_path.open("w", newline="") as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(["state", "plan_id", "plan_name", "year_token", "resolved_year", "type", "url", "filename", "local_path"])
        for report in reports:
            writer.writerow([
                report.state,
                report.plan_id,
                report.plan_name,
                report.year_token,
                report.resolved_year or "",
                report.report_type,
                report.url,
                report.filename,
                report.output_path(output_root).as_posix(),
            ])


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Download Public Plans Data financial reports via AJAX API")
    parser.add_argument("--states", nargs="*", help="Optional list of state abbreviations to restrict downloads")
    parser.add_argument("--output", type=Path, default=Path("downloads"), help="Directory for saved PDFs")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY, help="Delay between requests")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing files")
    parser.add_argument("--manifest", type=Path, default=Path("downloads/manifest.csv"), help="Path to manifest CSV")
    parser.add_argument("--dry-run", action="store_true", help="Collect metadata without downloading files")
    parser.add_argument("--limit-plans", type=int, default=None, help="Limit number of plans per state")
    parser.add_argument("--limit-years", type=int, default=None, help="Limit number of year tokens per plan")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    session = build_session()
    try:
        states = fetch_states(session)
    except Exception as exc:
        print(f"Failed to fetch state list: {exc}", file=sys.stderr)
        return 1

    selection = {state.strip().lower() for state in args.states} if args.states else None
    reports: List[Report] = []

    for state_code, state_label in states:
        if selection and state_code.lower() not in selection and state_label.lower() not in selection:
            continue
        plans = fetch_plans(session, state_code, args.delay)
        for index, (plan_id, plan_name) in enumerate(plans):
            if args.limit_plans is not None and index >= args.limit_plans:
                break
            year_tokens = fetch_year_tokens(session, plan_id, args.delay)
            for y_index, year_token in enumerate(reversed(year_tokens)):
                if args.limit_years is not None and y_index >= args.limit_years:
                    break
                plan_reports = fetch_reports(session, plan_id, year_token, args.delay)
                for report in plan_reports:
                    report.state = state_label
                    report.plan_name = plan_name
                    reports.append(report)
                    if not args.dry_run:
                        destination = report.output_path(args.output)
                        try:
                            download_file(session, report.url, destination, args.overwrite, args.delay)
                        except Exception as exc:
                            print(f"Failed to download {report.url}: {exc}", file=sys.stderr)
                            
    write_manifest(reports, args.manifest, args.output)
    manifest_json = args.manifest.with_suffix(".json")
    manifest_json.parent.mkdir(parents=True, exist_ok=True)
    with manifest_json.open("w") as fh:
        data = []
        for report in reports:
            d = asdict(report)
            d["local_path"] = report.output_path(args.output).as_posix()
            data.append(d)
        json.dump(data, fh, indent=2)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

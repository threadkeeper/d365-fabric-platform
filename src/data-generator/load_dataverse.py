#!/usr/bin/env python3
"""Throttled, idempotent Dataverse Web API Upsert loader for the 1/5 operational cohort.

Uses Dataverse alternate keys (`demo_policynumber` and `demo_eventcode`) so re-running
never creates duplicate records, and honors HTTP 429 `Retry-After` headers to respect
Dataverse Service Protection Limits.

Enterprise migration note:
For production migrations of hundreds of thousands to millions of active records from
on-premises Dynamics CRM, use Microsoft's OP2OL migration program (for CRM v9.0+) or
Fabric Data Factory Copy Activity (Dataverse destination in Upsert mode).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_MANIFEST_PATH = Path(__file__).resolve().parents[2] / "env-manifest.json"
DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "generated"


def acquire_dataverse_token(org_url: str) -> str:
    """Acquire an Entra access token scoped to Dataverse via Azure CLI without logging it."""
    resource = org_url.rstrip("/")
    az_bin = shutil.which("az") or shutil.which("az.cmd") or "az"
    result = subprocess.run(
        [az_bin, "account", "get-access-token", "--resource", resource, "--query", "accessToken", "-o", "tsv"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError(
            "Unable to acquire Dataverse access token via Azure CLI. "
            "Sign in first with: az login --tenant <ENTRA_TENANT_GUID>"
        )
    return result.stdout.strip()


def _upsert_with_retry(
    url: str,
    token: str,
    payload: dict[str, Any],
    max_retries: int = 5,
) -> int:
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json",
        "OData-MaxVersion": "4.0",
        "OData-Version": "4.0",
        "If-None-Match": "null",  # Allow standard upsert (create or update)
    }
    # Remove If-None-Match so PATCH acts as true idempotent Upsert
    headers.pop("If-None-Match")

    for attempt in range(1, max_retries + 1):
        req = urllib.request.Request(url=url, data=data, headers=headers, method="PATCH")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 503, 504) and attempt < max_retries:
                retry_after = exc.headers.get("Retry-After")
                sleep_seconds = float(retry_after) if retry_after and retry_after.isdigit() else min(30.0, 2.0**attempt)
                time.sleep(sleep_seconds)
                continue
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Dataverse upsert failed ({exc.code}) for {url}: {body[:300]}") from exc
    raise RuntimeError(f"Exceeded max retries ({max_retries}) for {url}")


def build_policy_upsert_body(row: dict[str, Any]) -> dict[str, Any]:
    """Map generated synthetic policy JSON to Dataverse Web API fields."""
    body: dict[str, Any] = {
        "demo_divisioncode": row["demo_divisioncode"],
        "demo_holdername": row["demo_holdername"],
        "demo_assetref": row["demo_assetref"],
        "demo_status": row["demo_status"],
        "demo_effectivedate": row["demo_effectivedate"],
        "demo_enddate": row["demo_enddate"],
        "demo_premiumamount": float(row["demo_premiumamount"]),
        "demo_coveragetier": row["demo_coveragetier"],
        "demo_archivestate": row["demo_archivestate"],
        "demo_notes": row["demo_notes"],
    }
    if row.get("demo_archivebatchid"):
        body["demo_archivebatchid"] = row["demo_archivebatchid"]
    return body


def build_event_upsert_body(row: dict[str, Any]) -> dict[str, Any]:
    """Map generated synthetic policy event JSON to Dataverse Web API fields."""
    quoted_pol = urllib.parse.quote(row["demo_policynumber"], safe="")
    return {
        "demo_eventtype": row["demo_eventtype"],
        "demo_eventdate": row["demo_eventdate"],
        "demo_eventamount": float(row["demo_eventamount"]),
        "demo_PolicyId@odata.bind": f"/demo_policies(demo_policynumber='{quoted_pol}')",
    }


def load_operational_slice(
    policies: list[dict[str, Any]],
    events: list[dict[str, Any]],
    org_url: str,
    api_version: str = "v9.2",
    dry_run: bool = True,
    limit: int | None = None,
    throttle_ms: int = 50,
    workers: int = 1,
) -> dict[str, int]:
    """Upsert the 1/5 operational policies and their child events into Dataverse."""
    selected_policies = policies[:limit] if limit else policies
    selected_policy_nums = {p["demo_policynumber"] for p in selected_policies}
    selected_events = [e for e in events if e["demo_policynumber"] in selected_policy_nums]

    base_url = f"{org_url.rstrip('/')}/api/data/{api_version}"

    if dry_run:
        return {
            "dry_run": 1,
            "policies_planned": len(selected_policies),
            "events_planned": len(selected_events),
            "policies_upserted": 0,
            "events_upserted": 0,
        }

    if "<YOUR_ORG>" in org_url or not org_url.startswith("https://"):
        raise ValueError("Refusing to load against placeholder or invalid Dataverse orgUrl.")

    token = acquire_dataverse_token(org_url)
    max_workers = max(1, int(workers))

    def _upsert_policy(row: dict[str, Any]) -> int:
        key = urllib.parse.quote(row["demo_policynumber"], safe="")
        url = f"{base_url}/demo_policies(demo_policynumber='{key}')"
        _upsert_with_retry(url, token, build_policy_upsert_body(row))
        if throttle_ms > 0:
            time.sleep(throttle_ms / 1000.0)
        return 1

    def _upsert_event(ev: dict[str, Any]) -> int:
        key = urllib.parse.quote(ev["demo_eventcode"], safe="")
        url = f"{base_url}/demo_policyevents(demo_eventcode='{key}')"
        _upsert_with_retry(url, token, build_event_upsert_body(ev))
        if throttle_ms > 0:
            time.sleep(throttle_ms / 1000.0)
        return 1

    policies_upserted = 0
    if max_workers == 1:
        for row in selected_policies:
            policies_upserted += _upsert_policy(row)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
            for done_cnt, _ in enumerate(pool.map(_upsert_policy, selected_policies), start=1):
                policies_upserted = done_cnt
                if done_cnt % 250 == 0 or done_cnt == len(selected_policies):
                    print(f"  Policies upserted: {done_cnt}/{len(selected_policies)}", file=sys.stderr, flush=True)

    events_upserted = 0
    if max_workers == 1:
        for ev in selected_events:
            events_upserted += _upsert_event(ev)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
            for done_cnt, _ in enumerate(pool.map(_upsert_event, selected_events), start=1):
                events_upserted = done_cnt
                if done_cnt % 500 == 0 or done_cnt == len(selected_events):
                    print(f"  Events upserted: {done_cnt}/{len(selected_events)}", file=sys.stderr, flush=True)

    return {
        "dry_run": 0,
        "policies_planned": len(selected_policies),
        "events_planned": len(selected_events),
        "policies_upserted": policies_upserted,
        "events_upserted": events_upserted,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Upsert 1/5 operational policies into Dataverse.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR, help="Directory containing generated JSONs.")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH, help="Path to local env-manifest.json.")
    parser.add_argument("--org-url", type=str, default=None, help="Override Dataverse org URL.")
    parser.add_argument("--limit", type=int, default=None, help="Optional cap on policies for smoke testing.")
    parser.add_argument("--throttle-ms", type=int, default=50, help="Delay between requests in milliseconds.")
    parser.add_argument("--workers", type=int, default=1, help="Concurrent worker threads (respects 429 Retry-After).")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Execute upserts against Dataverse (omit for safe --dry-run preview).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    policies = json.loads((args.data_dir / "dataverse_active_1of5_policies.json").read_text(encoding="utf-8"))
    events = json.loads((args.data_dir / "dataverse_active_1of5_events.json").read_text(encoding="utf-8"))

    org_url = args.org_url
    api_version = "v9.2"
    if org_url is None and args.manifest.exists():
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        org_url = manifest.get("dataverse", {}).get("orgUrl")
        api_version = manifest.get("dataverse", {}).get("apiVersion", "v9.2")
    if not org_url:
        org_url = "https://<YOUR_ORG>.crm.dynamics.com"

    result = load_operational_slice(
        policies=policies,
        events=events,
        org_url=org_url,
        api_version=api_version,
        dry_run=not args.execute,
        limit=args.limit,
        throttle_ms=args.throttle_ms,
        workers=args.workers,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

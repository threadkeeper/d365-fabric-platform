#!/usr/bin/env python3
"""Two-Phase Verified Dataverse Purge Runner (Dry-Run by Default).

Enforces every non-negotiable safety invariant before deleting any Dataverse row:
1. Archive Verification Gate: Refuses to run unless the batch manifest / ledger shows
   `verification_status == 'VERIFIED_READY_FOR_PURGE'` AND `source_sha256 == archive_sha256`
   (and optional recomputed checksum matches byte-for-byte).
2. Dry-Run by Default: Unless `--execute` is explicitly provided, ZERO HTTP DELETE calls
   are sent to Dataverse.
3. Live Reactivation Safety Guard: Re-checks each record's live `demo_status` and
   `demo_enddate` in Dataverse immediately prior to deletion so a policy reactivated
   during the archive-to-purge window is skipped safely.
4. Service Protection Limits: Honors HTTP 429 `Retry-After` headers with backoff.
5. Audit Receipt: Emits a deterministic purge receipt JSON for `nb_reconcile_1of5_5of5`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

ARCHIVE_ELIGIBLE_STATUSES = frozenset({"Expired", "Cancelled"})
DEFAULT_MANIFEST_PATH = Path(__file__).resolve().parents[3] / "env-manifest.json"


class ArchiveVerificationError(RuntimeError):
    """Raised when the Two-Phase Commit Archive Verification Gate fails."""


def compute_policies_sha256(policies: list[dict[str, Any]]) -> str:
    """Deterministic SHA-256 matching nb_archive_90d_and_verify & generate_policies."""
    canonical = sorted(
        (
            str(p.get("demo_policyid", "")),
            str(p.get("demo_policynumber", "")),
            str(p.get("demo_status", "")),
            str(p.get("demo_enddate", "")),
            f"{float(p.get('demo_premiumamount', 0.0)):.2f}",
            str(p.get("demo_notes", "")),
        )
        for p in policies
    )
    hasher = hashlib.sha256()
    for row in canonical:
        hasher.update(("|".join(row) + "\n").encode("utf-8"))
    return hasher.hexdigest()


def verify_archive_gate(
    batch_manifest: dict[str, Any],
    archived_snapshot_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate the cryptographic Archive Verification Gate before any purge may occur."""
    status = batch_manifest.get("verification_status")
    source_sha = batch_manifest.get("source_sha256")
    archive_sha = batch_manifest.get("archive_sha256")
    expected_count = int(batch_manifest.get("policy_count", -1))
    records = batch_manifest.get("records", [])

    if status != "VERIFIED_READY_FOR_PURGE":
        raise ArchiveVerificationError(
            f"Purge blocked: verification_status is '{status}' (must be 'VERIFIED_READY_FOR_PURGE')."
        )
    if not source_sha or not archive_sha or source_sha != archive_sha:
        raise ArchiveVerificationError(
            "Purge blocked: FAILED_DO_NOT_PURGE — source_sha256 does not match archive_sha256."
        )
    if expected_count <= 0 or len(records) != expected_count:
        raise ArchiveVerificationError(
            f"Purge blocked: manifest record count ({len(records)}) != policy_count ({expected_count})."
        )

    if archived_snapshot_rows is not None:
        recomputed_sha = compute_policies_sha256(archived_snapshot_rows)
        if recomputed_sha != source_sha or len(archived_snapshot_rows) != expected_count:
            raise ArchiveVerificationError(
                "Purge blocked: FAILED_DO_NOT_PURGE — recomputed archive checksum or row count mismatch."
            )

    return {
        "gate": "PASSED",
        "archive_batch_id": batch_manifest.get("archive_batch_id"),
        "policy_count": expected_count,
        "sha256": archive_sha,
    }


def is_still_purge_eligible(
    live_record: dict[str, Any],
    reference_date: dt.date,
    retention_days: int = 90,
) -> bool:
    """Re-verify live Dataverse record status and 90-day boundary right before DELETE."""
    status = live_record.get("demo_status")
    end_raw = live_record.get("demo_enddate")
    if status not in ARCHIVE_ELIGIBLE_STATUSES or not end_raw:
        return False
    end_date = dt.date.fromisoformat(str(end_raw)[:10])
    cutoff_date = reference_date - dt.timedelta(days=retention_days)
    return end_date < cutoff_date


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


def _http_json_request(
    method: str,
    url: str,
    token: str,
    max_retries: int = 5,
) -> tuple[int, dict[str, Any] | None]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "OData-MaxVersion": "4.0",
        "OData-Version": "4.0",
    }
    for attempt in range(1, max_retries + 1):
        req = urllib.request.Request(url=url, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read().decode("utf-8", errors="replace").strip()
                return resp.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return 404, None
            if exc.code in (429, 503, 504) and attempt < max_retries:
                retry_after = exc.headers.get("Retry-After")
                wait = float(retry_after) if retry_after and retry_after.isdigit() else min(30.0, 2.0**attempt)
                time.sleep(wait)
                continue
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Dataverse {method} failed ({exc.code}) for {url}: {body[:300]}") from exc
    raise RuntimeError(f"Exceeded max retries ({max_retries}) for {method} {url}")


def execute_purge_batch(
    batch_manifest: dict[str, Any],
    org_url: str,
    api_version: str = "v9.2",
    dry_run: bool = True,
    retention_days: int = 90,
    reference_date: dt.date | None = None,
    archived_snapshot_rows: list[dict[str, Any]] | None = None,
    fetch_live_fn: Callable[[str], dict[str, Any] | None] | None = None,
    delete_fn: Callable[[str], int] | None = None,
    throttle_ms: int = 50,
) -> dict[str, Any]:
    """Run the Two-Phase verified purge workflow (dry-run safe by default)."""
    verify_archive_gate(batch_manifest, archived_snapshot_rows=archived_snapshot_rows)

    ref_date = reference_date or dt.datetime.now(dt.timezone.utc).date()
    batch_id = str(batch_manifest["archive_batch_id"])
    records = batch_manifest["records"]

    if dry_run:
        return {
            "archive_batch_id": batch_id,
            "mode": "DRY_RUN",
            "candidate_count": len(records),
            "purged_count": 0,
            "skipped_reactivated_count": 0,
            "already_absent_count": 0,
            "failed_count": 0,
            "purged_policy_numbers": [],
            "completed_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

    if fetch_live_fn is None or delete_fn is None:
        if "<YOUR_ORG>" in org_url or not org_url.startswith("https://"):
            raise ValueError("Refusing to execute purge against placeholder or invalid Dataverse orgUrl.")
        token = acquire_dataverse_token(org_url)
        base_url = f"{org_url.rstrip('/')}/api/data/{api_version}"

        def _default_fetch(policy_id: str) -> dict[str, Any] | None:
            url = f"{base_url}/demo_policies({policy_id})?$select=demo_policyid,demo_policynumber,demo_status,demo_enddate"
            code, body = _http_json_request("GET", url, token)
            return body if code == 200 else None

        def _default_delete(policy_id: str) -> int:
            url = f"{base_url}/demo_policies({policy_id})"
            code, _ = _http_json_request("DELETE", url, token)
            return code

        fetch_live_fn = fetch_live_fn or _default_fetch
        delete_fn = delete_fn or _default_delete

    purged_policy_numbers: list[str] = []
    skipped_reactivated = 0
    already_absent = 0
    failed = 0

    for rec in records:
        pid = str(rec["demo_policyid"])
        pnum = str(rec["demo_policynumber"])
        try:
            live = fetch_live_fn(pid)
            if live is None:
                already_absent += 1
                purged_policy_numbers.append(pnum)
                continue
            if not is_still_purge_eligible(live, reference_date=ref_date, retention_days=retention_days):
                skipped_reactivated += 1
                continue
            status_code = delete_fn(pid)
            if status_code in (200, 204, 404):
                purged_policy_numbers.append(pnum)
            else:
                failed += 1
        except Exception:
            failed += 1
        if throttle_ms > 0:
            time.sleep(throttle_ms / 1000.0)

    return {
        "archive_batch_id": batch_id,
        "mode": "EXECUTED",
        "candidate_count": len(records),
        "purged_count": len(purged_policy_numbers),
        "skipped_reactivated_count": skipped_reactivated,
        "already_absent_count": already_absent,
        "failed_count": failed,
        "purged_policy_numbers": purged_policy_numbers,
        "completed_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Execute Two-Phase verified Dataverse purge (dry-run default).")
    parser.add_argument("--batch-manifest", type=Path, required=True, help="Path to verified purge manifest JSON.")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH, help="Path to local env-manifest.json.")
    parser.add_argument("--org-url", type=str, default=None, help="Override Dataverse org URL.")
    parser.add_argument("--retention-days", type=int, default=90, help="Retention cutoff in days (default: 90).")
    parser.add_argument("--receipt-out", type=Path, default=None, help="Optional path to write purge receipt JSON.")
    parser.add_argument("--throttle-ms", type=int, default=50, help="Delay between API calls in ms.")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Perform actual Dataverse DELETE operations (omit for safe default --dry-run).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    batch_manifest = json.loads(args.batch_manifest.read_text(encoding="utf-8"))

    org_url = args.org_url
    api_version = "v9.2"
    if org_url is None and args.manifest.exists():
        env_manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        org_url = env_manifest.get("dataverse", {}).get("orgUrl")
        api_version = env_manifest.get("dataverse", {}).get("apiVersion", "v9.2")
    if not org_url:
        org_url = "https://<YOUR_ORG>.crm.dynamics.com"

    receipt = execute_purge_batch(
        batch_manifest=batch_manifest,
        org_url=org_url,
        api_version=api_version,
        dry_run=not args.execute,
        retention_days=args.retention_days,
        throttle_ms=args.throttle_ms,
    )
    output_json = json.dumps(receipt, indent=2)
    if args.receipt_out:
        args.receipt_out.parent.mkdir(parents=True, exist_ok=True)
        args.receipt_out.write_text(output_json, encoding="utf-8")
    print(output_json)
    return 0 if receipt["failed_count"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""On-Demand Start/Stop Dynamics 365 (Dataverse) Delta Generator Job.

Continuously (or on a single `--once` burst) generates all 7 enterprise Dataverse delta
patterns using strictly isolated `POL-DELTA-*` / `EVT-POL-DELTA-*` synthetic records so
you can demonstrate ongoing population through Link to Microsoft Fabric -> OneLake
`silver_policies_5of5` / `gold_policies_unified` without ever touching baseline seeded
records or canaries (`POL-AUTO-DEMO01`, `POL-AUTO-EDGE89`, `POL-AUTO-EDGE91`):

  1. INSERT_NEW_POLICY_AND_EVENT     - New active parent policy + `Issued` child event.
  2. UPDATE_POLICY_NOTES_AND_PREMIUM - In-place endorsement (notes, premium, tier) + `Endorsement` event.
  3. INSERT_CHILD_EVENT_ONLY         - Appends `ClaimOpened`/`RenewalNotice` without editing parent.
  4. UPDATE_NULL_AND_EMPTY_STRING    - Toggles `demo_notes` between `""`, `None`, and text (Fast Fabric check).
  5. UPDATE_STATUS_EXPIRE_WITHIN_90D - Transitions to `Expired` inside 90d grace (30d ago; stays in DV).
  6. UPDATE_STATUS_EXPIRE_OVER_90D   - Transitions to `Expired`/`Cancelled` >90d ago (95d ago) + `Expired` event.
  7. DELETE_TRANSIENT_POLICY         - Hard-deletes a dedicated `POL-DELTA-DEL-*` policy created by this job
                                       to prove Fabric Link deletion vectors vs durable OneLake retention.

Safety Guardrails:
  - Dry-run by default (omit `--execute` to simulate without calling Dataverse).
  - Refuses placeholder `<YOUR_ORG>` URLs in execute mode.
  - Enforces strict `POL-DELTA-` / `EVT-POL-DELTA-` key prefix on every write and delete.
  - Acquires Entra access tokens via Azure CLI with automatic 40-minute refresh; never logs tokens.
  - Honors HTTP 429 / 503 / 504 `Retry-After` headers.
  - Graceful stop via `stop.signal` file, `SIGINT`, `SIGTERM`, or `--max-cycles`.
  - Pure Python standard library (zero external dependencies).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST_PATH = REPO_ROOT / "env-manifest.json"
DEFAULT_STATE_DIR = REPO_ROOT / "data" / "delta_job"

DELTA_POLICY_PREFIX = "POL-DELTA-"
DELTA_DELETE_PREFIX = "POL-DELTA-DEL-"
DELTA_EVENT_PREFIX = "EVT-POL-DELTA-"

DIVISIONS = ("AUTO", "FLEET", "WARRANTY", "SPECIALTY")
COVERAGE_TIERS = ("Basic", "Standard", "Comprehensive")

ALL_DELTA_TYPES = (
    "INSERT_NEW_POLICY_AND_EVENT",
    "UPDATE_POLICY_NOTES_AND_PREMIUM",
    "INSERT_CHILD_EVENT_ONLY",
    "UPDATE_NULL_AND_EMPTY_STRING",
    "UPDATE_STATUS_EXPIRE_WITHIN_90D",
    "UPDATE_STATUS_EXPIRE_OVER_90D",
    "DELETE_TRANSIENT_POLICY",
)


class TokenProvider:
    """Acquires and refreshes Entra tokens for Dataverse via Azure CLI without logging them."""

    def __init__(
        self,
        org_url: str,
        refresh_interval_seconds: int = 2400,
        tenant_id: str | None = None,
    ) -> None:
        self.org_url = org_url.rstrip("/")
        self.refresh_interval_seconds = refresh_interval_seconds
        self.tenant_id = tenant_id if (tenant_id and "<" not in tenant_id) else None
        self._token: str | None = None
        self._acquired_at: float = 0.0

    def get_token(self, force_refresh: bool = False) -> str:
        now = time.monotonic()
        if (
            not force_refresh
            and self._token is not None
            and (now - self._acquired_at) < self.refresh_interval_seconds
        ):
            return self._token

        az_bin = shutil.which("az") or shutil.which("az.cmd") or "az"
        cmd = [az_bin, "account", "get-access-token", "--resource", self.org_url]
        if self.tenant_id:
            cmd.extend(["--tenant", self.tenant_id])
        cmd.extend(["--query", "accessToken", "-o", "tsv"])
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0 or not result.stdout.strip():
            hint = self.tenant_id or "<ENTRA_TENANT_GUID>"
            raise RuntimeError(
                "Unable to acquire Dataverse access token via Azure CLI. "
                f"Sign in first with: az login --tenant {hint}"
            )
        self._token = result.stdout.strip()
        self._acquired_at = now
        return self._token


class DataverseDeltaClient:
    """Thin stdlib HTTP client for Dataverse alternate-key Upsert & Delete with 429 retry."""

    def __init__(
        self,
        org_url: str,
        api_version: str = "v9.2",
        token_provider: TokenProvider | None = None,
        tenant_id: str | None = None,
    ) -> None:
        if "<YOUR_ORG>" in org_url or not org_url.startswith("https://"):
            raise ValueError("Refusing to execute against placeholder or invalid Dataverse orgUrl.")
        self.org_url = org_url.rstrip("/")
        self.base_url = f"{self.org_url}/api/data/{api_version}"
        self.token_provider = token_provider or TokenProvider(self.org_url, tenant_id=tenant_id)

    def _request(self, method: str, url: str, payload: dict[str, Any] | None = None, max_retries: int = 5) -> int:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        for attempt in range(1, max_retries + 1):
            token = self.token_provider.get_token(force_refresh=(attempt > 1))
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "OData-MaxVersion": "4.0",
                "OData-Version": "4.0",
            }
            if data is not None:
                headers["Content-Type"] = "application/json; charset=utf-8"

            req = urllib.request.Request(url=url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    return int(resp.status)
            except urllib.error.HTTPError as exc:
                if method == "DELETE" and exc.code == 404:
                    return 404
                if exc.code == 401 and attempt < max_retries:
                    self.token_provider.get_token(force_refresh=True)
                    continue
                if exc.code in (429, 503, 504) and attempt < max_retries:
                    retry_after = exc.headers.get("Retry-After")
                    sleep_s = float(retry_after) if retry_after and retry_after.isdigit() else min(30.0, 2.0**attempt)
                    time.sleep(sleep_s)
                    continue
                body = exc.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"Dataverse {method} failed ({exc.code}) for {url}: {body[:300]}") from exc
        raise RuntimeError(f"Exceeded max retries ({max_retries}) for {method} {url}")

    def upsert_policy(self, policy_number: str, payload: dict[str, Any]) -> int:
        _assert_delta_policy_key(policy_number)
        key = urllib.parse.quote(policy_number, safe="")
        return self._request("PATCH", f"{self.base_url}/demo_policies(demo_policynumber='{key}')", payload)

    def upsert_event(self, event_code: str, payload: dict[str, Any]) -> int:
        _assert_delta_event_key(event_code)
        key = urllib.parse.quote(event_code, safe="")
        return self._request("PATCH", f"{self.base_url}/demo_policyevents(demo_eventcode='{key}')", payload)

    def delete_policy(self, policy_number: str) -> int:
        _assert_delta_policy_key(policy_number)
        key = urllib.parse.quote(policy_number, safe="")
        return self._request("DELETE", f"{self.base_url}/demo_policies(demo_policynumber='{key}')")

    def delete_event(self, event_code: str) -> int:
        _assert_delta_event_key(event_code)
        key = urllib.parse.quote(event_code, safe="")
        return self._request("DELETE", f"{self.base_url}/demo_policyevents(demo_eventcode='{key}')")


def _assert_delta_policy_key(policy_number: str) -> None:
    if not policy_number.startswith(DELTA_POLICY_PREFIX):
        raise ValueError(
            f"SAFETY ABORT: Delta generator may only touch keys starting with '{DELTA_POLICY_PREFIX}' (got '{policy_number}')."
        )


def _assert_delta_event_key(event_code: str) -> None:
    if not event_code.startswith(DELTA_EVENT_PREFIX):
        raise ValueError(
            f"SAFETY ABORT: Delta generator may only touch event keys starting with '{DELTA_EVENT_PREFIX}' (got '{event_code}')."
        )


def default_state() -> dict[str, Any]:
    return {
        "schemaVersion": "1.0.0",
        "next_seq": 1,
        "next_del_seq": 1,
        "cycle_count": 0,
        "started_utc": None,
        "last_cycle_utc": None,
        "mode": "DRY_RUN",
        "active_policies": {},
        "expired_within_90d": [],
        "expired_over_90d": [],
        "pending_delete_policy": None,
        "deleted_policies": [],
        "event_codes": [],
        "counts_by_delta_type": {dt_name: 0 for dt_name in ALL_DELTA_TYPES},
    }


def load_state(state_path: Path) -> dict[str, Any]:
    if not state_path.exists():
        return default_state()
    state = json.loads(state_path.read_text(encoding="utf-8"))
    counts = state.setdefault("counts_by_delta_type", {})
    for dt_name in ALL_DELTA_TYPES:
        counts.setdefault(dt_name, 0)
    return state


def save_state(state_path: Path, state: dict[str, Any]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(tmp_path, state_path)


def _append_event_log(log_path: Path, entries: list[dict[str, Any]]) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        for entry in entries:
            fh.write(json.dumps(entry) + "\n")


def _new_policy_payload(
    policy_number: str,
    division: str,
    seq: int,
    now_utc: dt.datetime,
    premium: float,
    tier: str,
    notes: str,
    status: str = "Active",
    effective_date: dt.date | None = None,
    end_date: dt.date | None = None,
) -> dict[str, Any]:
    today = now_utc.date()
    eff = effective_date or (today - dt.timedelta(days=15))
    end = end_date or (today + dt.timedelta(days=350))
    return {
        "demo_divisioncode": division,
        "demo_holdername": f"Delta Synthetic Holder {seq:05d}",
        "demo_assetref": f"DELTA-AST-{seq:05d}",
        "demo_status": status,
        "demo_effectivedate": eff.isoformat(),
        "demo_enddate": end.isoformat(),
        "demo_premiumamount": round(float(premium), 2),
        "demo_coveragetier": tier,
        "demo_archivestate": "Live",
        "demo_notes": notes,
    }


def _new_event_payload(policy_number: str, event_type: str, now_utc: dt.datetime, amount: float) -> dict[str, Any]:
    quoted_pol = urllib.parse.quote(policy_number, safe="")
    return {
        "demo_eventtype": event_type,
        "demo_eventdate": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "demo_eventamount": round(float(amount), 2),
        "demo_PolicyId@odata.bind": f"/demo_policies(demo_policynumber='{quoted_pol}')",
    }


def plan_delta_cycle(
    state: dict[str, Any],
    now_utc: dt.datetime,
    rng: random.Random,
    retention_days: int = 90,
    include_immediate_delete: bool = False,
) -> list[dict[str, Any]]:
    """Build a deterministic list of all 7 Dataverse delta operations for one cycle.

    Pure planning function (mutates `state` in memory; performs zero network I/O).
    Ensures the pool of active `POL-DELTA-*` policies stays healthy so every cycle can
    demonstrate INSERT, UPDATE, CHILD-EVENT, NULL/EMPTY toggle, <=90d expiry, >90d expiry,
    and hard DELETE simultaneously.
    """
    cycle = int(state["cycle_count"]) + 1
    state["cycle_count"] = cycle
    ts_str = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    today = now_utc.date()
    ops: list[dict[str, Any]] = []

    def _allocate_active_policy(reason_tag: str) -> tuple[str, dict[str, Any]]:
        seq = int(state["next_seq"])
        state["next_seq"] = seq + 1
        division = DIVISIONS[(seq - 1) % len(DIVISIONS)]
        pol_num = f"{DELTA_POLICY_PREFIX}{division}-{seq:05d}"
        premium = round(rng.uniform(450.0, 4800.0), 2)
        tier = rng.choice(COVERAGE_TIERS)
        meta = {
            "policy_number": pol_num,
            "division": division,
            "seq": seq,
            "premium": premium,
            "tier": tier,
            "event_seq": 1,
            "null_toggle": False,
        }
        state["active_policies"][pol_num] = meta
        ev_code = f"EVT-{pol_num}-01"
        state["event_codes"].append(ev_code)
        ops.append(
            {
                "cycle": cycle,
                "timestamp_utc": ts_str,
                "delta_type": "INSERT_NEW_POLICY_AND_EVENT",
                "action": "UPSERT_POLICY",
                "entity": "demo_policy",
                "key": pol_num,
                "payload": _new_policy_payload(
                    policy_number=pol_num,
                    division=division,
                    seq=seq,
                    now_utc=now_utc,
                    premium=premium,
                    tier=tier,
                    notes=f"Cycle {cycle} {reason_tag} inserted at {ts_str}",
                ),
                "summary": f"Insert new active policy ({division}, {tier}, ${premium:.2f})",
            }
        )
        ops.append(
            {
                "cycle": cycle,
                "timestamp_utc": ts_str,
                "delta_type": "INSERT_NEW_POLICY_AND_EVENT",
                "action": "UPSERT_EVENT",
                "entity": "demo_policyevent",
                "key": ev_code,
                "payload": _new_event_payload(pol_num, "Issued", now_utc, premium),
                "summary": f"Insert initial Issued child event for {pol_num}",
            }
        )
        return pol_num, meta

    # Keep at least 4 active delta policies so updates, child events, <=90d and >90d transitions always have targets
    while len(state["active_policies"]) < 3:
        _allocate_active_policy("bootstrap")

    # 1. INSERT_NEW_POLICY_AND_EVENT (always create at least 1 fresh policy + child event per cycle)
    _allocate_active_policy("new-business")

    active_keys = sorted(state["active_policies"].keys())

    # 2. UPDATE_POLICY_NOTES_AND_PREMIUM (endorsement + child Endorsement event)
    upd_key = active_keys[0]
    upd_meta = state["active_policies"][upd_key]
    new_premium = round(float(upd_meta["premium"]) + rng.uniform(25.0, 250.0), 2)
    next_tier = COVERAGE_TIERS[(COVERAGE_TIERS.index(upd_meta["tier"]) + 1) % len(COVERAGE_TIERS)]
    upd_meta["premium"] = new_premium
    upd_meta["tier"] = next_tier
    upd_meta["event_seq"] = int(upd_meta.get("event_seq", 1)) + 1
    upd_ev_code = f"EVT-{upd_key}-{upd_meta['event_seq']:02d}"
    state["event_codes"].append(upd_ev_code)
    ops.append(
        {
            "cycle": cycle,
            "timestamp_utc": ts_str,
            "delta_type": "UPDATE_POLICY_NOTES_AND_PREMIUM",
            "action": "UPSERT_POLICY",
            "entity": "demo_policy",
            "key": upd_key,
            "payload": {
                "demo_premiumamount": new_premium,
                "demo_coveragetier": next_tier,
                "demo_notes": f"Cycle {cycle} endorsement updated at {ts_str} (tier={next_tier})",
            },
            "summary": f"Update premium -> ${new_premium:.2f}, tier -> {next_tier} & notes",
        }
    )
    ops.append(
        {
            "cycle": cycle,
            "timestamp_utc": ts_str,
            "delta_type": "UPDATE_POLICY_NOTES_AND_PREMIUM",
            "action": "UPSERT_EVENT",
            "entity": "demo_policyevent",
            "key": upd_ev_code,
            "payload": _new_event_payload(upd_key, "Endorsement", now_utc, round(new_premium * 0.12, 2)),
            "summary": f"Append Endorsement child event {upd_ev_code}",
        }
    )

    # 3. INSERT_CHILD_EVENT_ONLY (touches demo_policyevent only; tests incremental child watermark)
    child_key = active_keys[1 % len(active_keys)]
    child_meta = state["active_policies"][child_key]
    child_meta["event_seq"] = int(child_meta.get("event_seq", 1)) + 1
    child_ev_code = f"EVT-{child_key}-{child_meta['event_seq']:02d}"
    child_ev_type = "ClaimOpened" if cycle % 2 == 1 else "RenewalNotice"
    child_ev_amt = round(float(child_meta["premium"]) * 0.25, 2) if child_ev_type == "ClaimOpened" else 0.0
    state["event_codes"].append(child_ev_code)
    ops.append(
        {
            "cycle": cycle,
            "timestamp_utc": ts_str,
            "delta_type": "INSERT_CHILD_EVENT_ONLY",
            "action": "UPSERT_EVENT",
            "entity": "demo_policyevent",
            "key": child_ev_code,
            "payload": _new_event_payload(child_key, child_ev_type, now_utc, child_ev_amt),
            "summary": f"Child-only {child_ev_type} event on {child_key} (parent untouched)",
        }
    )

    # 4. UPDATE_NULL_AND_EMPTY_STRING (tests Fast Fabric empty-string '' vs NULL normalization)
    null_key = active_keys[2 % len(active_keys)]
    null_meta = state["active_policies"][null_key]
    toggled_empty = not bool(null_meta.get("null_toggle", False))
    null_meta["null_toggle"] = toggled_empty
    notes_val: str | None = "" if toggled_empty else None
    ops.append(
        {
            "cycle": cycle,
            "timestamp_utc": ts_str,
            "delta_type": "UPDATE_NULL_AND_EMPTY_STRING",
            "action": "UPSERT_POLICY",
            "entity": "demo_policy",
            "key": null_key,
            "payload": {"demo_notes": notes_val},
            "summary": f"Set demo_notes to {'empty string' if notes_val == '' else 'NULL'} on {null_key}",
        }
    )

    # 5. UPDATE_STATUS_EXPIRE_WITHIN_90D (transitions to Expired inside 90d grace; stays protected)
    grace_key, _ = _allocate_active_policy("grace-target")
    grace_meta = state["active_policies"].pop(grace_key)
    grace_end = today - dt.timedelta(days=min(30, max(1, retention_days - 10)))
    state["expired_within_90d"].append(grace_key)
    ops.append(
        {
            "cycle": cycle,
            "timestamp_utc": ts_str,
            "delta_type": "UPDATE_STATUS_EXPIRE_WITHIN_90D",
            "action": "UPSERT_POLICY",
            "entity": "demo_policy",
            "key": grace_key,
            "payload": {
                "demo_status": "Expired",
                "demo_effectivedate": (grace_end - dt.timedelta(days=365)).isoformat(),
                "demo_enddate": grace_end.isoformat(),
                "demo_archivestate": "Live",
                "demo_notes": f"Cycle {cycle} expired within {retention_days}d grace ({grace_end.isoformat()})",
            },
            "summary": f"Expire {grace_key} inside {retention_days}d grace (end={grace_end.isoformat()})",
        }
    )

    # 6. UPDATE_STATUS_EXPIRE_OVER_90D (transitions to >90d archive candidate + Expired child event)
    over_key, _ = _allocate_active_policy("archive-candidate")
    over_meta = state["active_policies"].pop(over_key)
    over_end = today - dt.timedelta(days=retention_days + 5)
    over_status = "Expired" if cycle % 2 == 1 else "Cancelled"
    over_meta["event_seq"] = int(over_meta.get("event_seq", 1)) + 1
    over_ev_code = f"EVT-{over_key}-{over_meta['event_seq']:02d}"
    state["expired_over_90d"].append(over_key)
    state["event_codes"].append(over_ev_code)
    ops.append(
        {
            "cycle": cycle,
            "timestamp_utc": ts_str,
            "delta_type": "UPDATE_STATUS_EXPIRE_OVER_90D",
            "action": "UPSERT_POLICY",
            "entity": "demo_policy",
            "key": over_key,
            "payload": {
                "demo_status": over_status,
                "demo_effectivedate": (over_end - dt.timedelta(days=365)).isoformat(),
                "demo_enddate": over_end.isoformat(),
                "demo_archivestate": "EligibleForArchive",
                "demo_notes": f"Cycle {cycle} {over_status} >{retention_days}d ago ({over_end.isoformat()})",
            },
            "summary": f"{over_status} {over_key} past {retention_days}d cutoff (end={over_end.isoformat()})",
        }
    )
    ops.append(
        {
            "cycle": cycle,
            "timestamp_utc": ts_str,
            "delta_type": "UPDATE_STATUS_EXPIRE_OVER_90D",
            "action": "UPSERT_EVENT",
            "entity": "demo_policyevent",
            "key": over_ev_code,
            "payload": _new_event_payload(over_key, "Expired", now_utc, 0.0),
            "summary": f"Append Expired event {over_ev_code} for >{retention_days}d archive candidate",
        }
    )

    # 7. DELETE_TRANSIENT_POLICY (two-step across cycles so Fabric Link sees create -> delete,
    #    or create + delete in the same burst when --once is used)
    pending_del = state.get("pending_delete_policy")
    if pending_del:
        ops.append(
            {
                "cycle": cycle,
                "timestamp_utc": ts_str,
                "delta_type": "DELETE_TRANSIENT_POLICY",
                "action": "DELETE_POLICY",
                "entity": "demo_policy",
                "key": pending_del,
                "payload": None,
                "summary": f"Hard-delete transient policy {pending_del} (tests DV deletion vector vs OneLake retention)",
            }
        )
        state["deleted_policies"].append(pending_del)
        state["pending_delete_policy"] = None

    # Always stage the next transient policy to be deleted on the following cycle (or immediately if --once)
    del_seq = int(state["next_del_seq"])
    state["next_del_seq"] = del_seq + 1
    del_pol_num = f"{DELTA_DELETE_PREFIX}{del_seq:05d}"
    ops.append(
        {
            "cycle": cycle,
            "timestamp_utc": ts_str,
            "delta_type": "DELETE_TRANSIENT_POLICY",
            "action": "UPSERT_POLICY",
            "entity": "demo_policy",
            "key": del_pol_num,
            "payload": _new_policy_payload(
                policy_number=del_pol_num,
                division=DIVISIONS[(del_seq - 1) % len(DIVISIONS)],
                seq=90000 + del_seq,
                now_utc=now_utc,
                premium=500.00,
                tier="Basic",
                notes=f"Cycle {cycle} transient delete-demo policy staged at {ts_str}",
            ),
            "summary": f"Stage transient policy {del_pol_num} for hard-delete proof",
        }
    )
    if include_immediate_delete and not pending_del:
        ops.append(
            {
                "cycle": cycle,
                "timestamp_utc": ts_str,
                "delta_type": "DELETE_TRANSIENT_POLICY",
                "action": "DELETE_POLICY",
                "entity": "demo_policy",
                "key": del_pol_num,
                "payload": None,
                "summary": f"Immediately hard-delete transient policy {del_pol_num} (--once burst)",
            }
        )
        state["deleted_policies"].append(del_pol_num)
        state["pending_delete_policy"] = None
    else:
        state["pending_delete_policy"] = del_pol_num

    return ops


def execute_delta_ops(
    ops: list[dict[str, Any]],
    state: dict[str, Any],
    dry_run: bool = True,
    client: DataverseDeltaClient | None = None,
    throttle_ms: int = 50,
    executor_fn: Callable[[dict[str, Any]], int] | None = None,
) -> list[dict[str, Any]]:
    """Execute (or dry-run) planned delta operations with strict prefix guards."""
    results: list[dict[str, Any]] = []
    counted_types_this_cycle: set[str] = set()

    for op in ops:
        key = op["key"]
        if op["entity"] == "demo_policy":
            _assert_delta_policy_key(key)
        else:
            _assert_delta_event_key(key)

        if dry_run:
            status_code = 0
            exec_mode = "DRY_RUN"
        elif executor_fn is not None:
            status_code = int(executor_fn(op))
            exec_mode = "EXECUTED"
        else:
            if client is None:
                raise RuntimeError("DataverseDeltaClient is required when dry_run=False.")
            action = op["action"]
            if action == "UPSERT_POLICY":
                status_code = client.upsert_policy(key, op["payload"])
            elif action == "UPSERT_EVENT":
                status_code = client.upsert_event(key, op["payload"])
            elif action == "DELETE_POLICY":
                status_code = client.delete_policy(key)
            else:
                raise ValueError(f"Unsupported delta action: {action}")
            exec_mode = "EXECUTED"
            if throttle_ms > 0:
                time.sleep(throttle_ms / 1000.0)

        delta_type = op["delta_type"]
        if delta_type not in counted_types_this_cycle:
            state["counts_by_delta_type"][delta_type] = int(state["counts_by_delta_type"].get(delta_type, 0)) + 1
            counted_types_this_cycle.add(delta_type)

        results.append(
            {
                "timestamp_utc": op["timestamp_utc"],
                "cycle": op["cycle"],
                "mode": exec_mode,
                "delta_type": delta_type,
                "action": op["action"],
                "entity": op["entity"],
                "key": key,
                "http_status": status_code,
                "summary": op["summary"],
            }
        )

    state["last_cycle_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    state["mode"] = "DRY_RUN" if dry_run else "LIVE_EXECUTE"
    return results


def cleanup_delta_records(
    state: dict[str, Any],
    dry_run: bool = True,
    client: DataverseDeltaClient | None = None,
    delete_policy_fn: Callable[[str], int] | None = None,
    delete_event_fn: Callable[[str], int] | None = None,
) -> dict[str, Any]:
    """Delete all `POL-DELTA-*` policies and `EVT-POL-DELTA-*` events tracked in local state."""
    policy_keys = sorted(
        set(state.get("active_policies", {}).keys())
        | set(state.get("expired_within_90d", []))
        | set(state.get("expired_over_90d", []))
        | ({state["pending_delete_policy"]} if state.get("pending_delete_policy") else set())
    )
    event_keys = sorted(set(state.get("event_codes", [])))

    for pk in policy_keys:
        _assert_delta_policy_key(pk)
    for ek in event_keys:
        _assert_delta_event_key(ek)

    if dry_run:
        return {
            "mode": "DRY_RUN",
            "policies_planned_for_cleanup": len(policy_keys),
            "events_planned_for_cleanup": len(event_keys),
            "policies_deleted": 0,
            "events_deleted": 0,
        }

    del_ev = delete_event_fn or (client.delete_event if client else None)
    del_pol = delete_policy_fn or (client.delete_policy if client else None)
    if del_ev is None or del_pol is None:
        raise RuntimeError("DataverseDeltaClient is required for live cleanup.")

    ev_deleted = 0
    for ek in event_keys:
        code = del_ev(ek)
        if code in (200, 204, 404):
            ev_deleted += 1

    pol_deleted = 0
    for pk in policy_keys:
        code = del_pol(pk)
        if code in (200, 204, 404):
            pol_deleted += 1

    return {
        "mode": "EXECUTED",
        "policies_planned_for_cleanup": len(policy_keys),
        "events_planned_for_cleanup": len(event_keys),
        "policies_deleted": pol_deleted,
        "events_deleted": ev_deleted,
    }


def resolve_org_config(manifest_path: Path, org_url_override: str | None) -> tuple[str, str, int]:
    org_url = org_url_override
    api_version = "v9.2"
    retention_days = 90
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if org_url is None:
            org_url = manifest.get("dataverse", {}).get("orgUrl")
        api_version = manifest.get("dataverse", {}).get("apiVersion", "v9.2")
        retention_days = int(manifest.get("lifecycle", {}).get("retentionDays", 90))
    if not org_url:
        org_url = "https://<YOUR_ORG>.crm.dynamics.com"
    return org_url, api_version, retention_days


def resolve_tenant_id(manifest_path: Path) -> str | None:
    if not manifest_path.exists():
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    tid = manifest.get("tenantId")
    if isinstance(tid, str) and tid.strip() and "<" not in tid:
        return tid.strip()
    return None


def run_job_loop(
    state_dir: Path,
    org_url: str,
    api_version: str = "v9.2",
    retention_days: int = 90,
    interval_seconds: float = 60.0,
    throttle_ms: int = 50,
    dry_run: bool = True,
    once: bool = False,
    max_cycles: int | None = None,
    seed: int | None = None,
    executor_fn: Callable[[dict[str, Any]], int] | None = None,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Run the delta generator loop until stopped via `stop.signal`, SIGINT/SIGTERM, or cycle cap."""
    state_dir.mkdir(parents=True, exist_ok=True)
    state_path = state_dir / "delta_job_state.json"
    log_path = state_dir / "delta_events_log.jsonl"
    stop_signal_path = state_dir / "stop.signal"

    stop_requested = False

    def _handle_stop(_signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        stop_requested = True

    try:
        signal.signal(signal.SIGINT, _handle_stop)
        signal.signal(signal.SIGTERM, _handle_stop)
    except (ValueError, OSError):
        pass

    state = load_state(state_path)
    if not state.get("started_utc"):
        state["started_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    client = None if (dry_run or executor_fn is not None) else DataverseDeltaClient(org_url, api_version, tenant_id=tenant_id)
    rng = random.Random(seed)
    cycles_executed = 0
    total_ops_emitted = 0

    while not stop_requested:
        if stop_signal_path.exists():
            stop_requested = True
            break

        now_utc = dt.datetime.now(dt.timezone.utc)
        ops = plan_delta_cycle(
            state=state,
            now_utc=now_utc,
            rng=rng,
            retention_days=retention_days,
            include_immediate_delete=once,
        )
        results = execute_delta_ops(
            ops=ops,
            state=state,
            dry_run=dry_run,
            client=client,
            throttle_ms=throttle_ms,
            executor_fn=executor_fn,
        )
        _append_event_log(log_path, results)
        save_state(state_path, state)

        cycles_executed += 1
        total_ops_emitted += len(results)
        print(
            f"[{now_utc.strftime('%H:%M:%SZ')}] Cycle #{state['cycle_count']} "
            f"({state['mode']}): emitted {len(results)} delta ops "
            f"(active_pool={len(state['active_policies'])}, >90d_candidates={len(state['expired_over_90d'])}, "
            f"deleted={len(state['deleted_policies'])})",
            flush=True,
        )

        if once or (max_cycles is not None and cycles_executed >= max_cycles):
            break

        # Sleep in short slices so stop.signal is honored within 1 second
        deadline = time.monotonic() + max(0.1, float(interval_seconds))
        while time.monotonic() < deadline and not stop_requested:
            if stop_signal_path.exists():
                stop_requested = True
                break
            time.sleep(min(1.0, max(0.05, deadline - time.monotonic())))

    if stop_signal_path.exists():
        stop_signal_path.unlink(missing_ok=True)

    return {
        "mode": "DRY_RUN" if dry_run else "LIVE_EXECUTE",
        "cycles_executed": cycles_executed,
        "total_ops_emitted": total_ops_emitted,
        "state_path": str(state_path),
        "log_path": str(log_path),
        "counts_by_delta_type": state["counts_by_delta_type"],
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="On-demand D365 / Dataverse delta generator job.")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH, help="Local env-manifest.json path.")
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR, help="Local gitignored job state directory.")
    parser.add_argument("--org-url", type=str, default=None, help="Override Dataverse org URL.")
    parser.add_argument("--interval-seconds", type=float, default=60.0, help="Seconds between delta cycles (default 60).")
    parser.add_argument("--throttle-ms", type=int, default=50, help="Delay between Dataverse API calls in ms.")
    parser.add_argument("--max-cycles", type=int, default=None, help="Optional max cycle cap before stopping.")
    parser.add_argument("--seed", type=int, default=None, help="Optional RNG seed for reproducible bursts.")
    parser.add_argument("--once", action="store_true", help="Run one complete burst of all 7 delta types and exit.")
    parser.add_argument("--cleanup", action="store_true", help="Delete all POL-DELTA-* test records and reset state.")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Send live Web API calls to Dataverse (omit for safe DRY_RUN simulation).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    org_url, api_version, retention_days = resolve_org_config(args.manifest, args.org_url)
    tenant_id = resolve_tenant_id(args.manifest)
    dry_run = not args.execute

    if args.cleanup:
        state_path = args.state_dir / "delta_job_state.json"
        state = load_state(state_path)
        client = None if dry_run else DataverseDeltaClient(org_url, api_version, tenant_id=tenant_id)
        summary = cleanup_delta_records(state=state, dry_run=dry_run, client=client)
        if not dry_run:
            save_state(state_path, default_state())
        print(json.dumps(summary, indent=2))
        return 0

    summary = run_job_loop(
        state_dir=args.state_dir,
        org_url=org_url,
        api_version=api_version,
        retention_days=retention_days,
        interval_seconds=args.interval_seconds,
        throttle_ms=args.throttle_ms,
        dry_run=dry_run,
        once=args.once,
        max_cycles=args.max_cycles,
        seed=args.seed,
        tenant_id=tenant_id,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

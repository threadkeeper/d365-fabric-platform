#!/usr/bin/env python3
"""Deterministic 5/5 Synthetic Policy & Policy Event Generator.

Generates 100% synthetic data for the D365 + Fabric Link + OneLake demo:
- 4/5 (80%) Legacy Historical Policies (expired/cancelled > retention_days ago, 1-5 years back)
  staged for direct ingestion into OneLake (bronze_legacy_policies_4of5) without touching Dataverse.
- 1/5 (20%) Operational Policies staged for Dataverse:
    * 80% Active (end_date > reference_date), including canary POL-AUTO-DEMO01
    * 10% Expired within grace window (1..retention_days-1 days ago), including canary POL-AUTO-EDGE89
    * 10% Expired/Cancelled past cutoff (retention_days+1..180 days ago), including canary POL-AUTO-EDGE91

Pure Python standard library by default (writes JSON, JSONL, and CSV; writes Parquet
automatically as well if `pyarrow` is installed via the approved proxy).
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import random
import sys
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

DIVISIONS = ("AUTO", "FLEET", "WARRANTY", "SPECIALTY")
COVERAGE_TIERS = ("Basic", "Standard", "Comprehensive")
ARCHIVE_ELIGIBLE_STATUSES = frozenset({"Expired", "Cancelled"})
PROTECTED_STATUSES = frozenset({"Active", "PendingRenewal"})

CANARY_DEMO_SYNC = "POL-AUTO-DEMO01"
CANARY_EDGE_89 = "POL-AUTO-EDGE89"
CANARY_EDGE_91 = "POL-AUTO-EDGE91"

DETERMINISTIC_NAMESPACE = uuid.NAMESPACE_URL  # Standard RFC 4122 URL namespace


def deterministic_guid(key: str) -> str:
    """Return a deterministic RFC 4122 UUIDv5 string for a synthetic record key."""
    return str(uuid.uuid5(DETERMINISTIC_NAMESPACE, f"contoso-policy-platform:{key}"))


def is_eligible_for_90d_archive(
    status: str,
    end_date: dt.date | str | None,
    reference_date: dt.date,
    retention_days: int = 90,
) -> bool:
    """Evaluate the strict 90-day archive eligibility guard.

    Eligible ONLY IF:
      - status is in {'Expired', 'Cancelled'} (never Active or PendingRenewal)
      - end_date is not None
      - end_date < reference_date - timedelta(days=retention_days)
        (strictly greater than `retention_days` full days past end_date)
    """
    if status not in ARCHIVE_ELIGIBLE_STATUSES or end_date is None:
        return False
    parsed_end = dt.date.fromisoformat(end_date) if isinstance(end_date, str) else end_date
    cutoff_date = reference_date - dt.timedelta(days=retention_days)
    return parsed_end < cutoff_date


def compute_batch_sha256(policies: list[dict[str, Any]]) -> str:
    """Compute a deterministic SHA-256 checksum over canonical sorted policy tuples."""
    canonical_rows = sorted(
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
    for row in canonical_rows:
        hasher.update(("|".join(row) + "\n").encode("utf-8"))
    return hasher.hexdigest()


def _make_events_for_policy(
    policy: dict[str, Any],
    rng: random.Random,
    reference_date: dt.date,
) -> list[dict[str, Any]]:
    """Create 2 to 3 deterministic synthetic events linked to a parent policy."""
    policy_number = policy["demo_policynumber"]
    policy_id = policy["demo_policyid"]
    eff = dt.date.fromisoformat(policy["demo_effectivedate"])
    end = dt.date.fromisoformat(policy["demo_enddate"])
    premium = float(policy["demo_premiumamount"])

    events: list[dict[str, Any]] = [
        {
            "demo_policyeventid": deterministic_guid(f"EVT-{policy_number}-01"),
            "demo_eventcode": f"EVT-{policy_number}-01",
            "demo_policyid": policy_id,
            "demo_policynumber": policy_number,
            "demo_eventtype": "Issued",
            "demo_eventdate": f"{eff.isoformat()}T09:00:00Z",
            "demo_eventamount": round(premium, 2),
        }
    ]

    mid_offset = max(1, min(180, (end - eff).days // 2))
    mid_date = min(eff + dt.timedelta(days=mid_offset), reference_date)
    second_type = rng.choice(["Endorsement", "RenewalNotice", "ClaimOpened"])
    events.append(
        {
            "demo_policyeventid": deterministic_guid(f"EVT-{policy_number}-02"),
            "demo_eventcode": f"EVT-{policy_number}-02",
            "demo_policyid": policy_id,
            "demo_policynumber": policy_number,
            "demo_eventtype": second_type,
            "demo_eventdate": f"{mid_date.isoformat()}T14:30:00Z",
            "demo_eventamount": round(premium * rng.uniform(0.05, 0.35), 2),
        }
    )

    if policy["demo_status"] in ARCHIVE_ELIGIBLE_STATUSES:
        events.append(
            {
                "demo_policyeventid": deterministic_guid(f"EVT-{policy_number}-03"),
                "demo_eventcode": f"EVT-{policy_number}-03",
                "demo_policyid": policy_id,
                "demo_policynumber": policy_number,
                "demo_eventtype": "Expired",
                "demo_eventdate": f"{end.isoformat()}T23:59:00Z",
                "demo_eventamount": 0.00,
            }
        )

    return events


def _make_policy_record(
    policy_number: str,
    seq: int,
    division: str,
    status: str,
    effective_date: dt.date,
    end_date: dt.date,
    premium: float,
    coverage_tier: str,
    archive_state: str,
    notes: str,
    source_system: str,
    cohort: str,
    reference_date: dt.date,
) -> dict[str, Any]:
    modified_dt = dt.datetime.combine(
        min(end_date, reference_date),
        dt.time(12, 0, 0),
        tzinfo=dt.timezone.utc,
    )
    return {
        "demo_policyid": deterministic_guid(policy_number),
        "demo_policynumber": policy_number,
        "demo_divisioncode": division,
        "demo_holdername": f"Synthetic Holder {seq:06d}",
        "demo_assetref": f"ASSET-{seq:06d}",
        "demo_status": status,
        "demo_effectivedate": effective_date.isoformat(),
        "demo_enddate": end_date.isoformat(),
        "demo_premiumamount": round(premium, 2),
        "demo_coveragetier": coverage_tier,
        "demo_archivestate": archive_state,
        "demo_archivebatchid": None,
        "demo_notes": notes,
        "modifiedon": modified_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_system": source_system,
        "seed_cohort": cohort,
    }


def generate_dataset(
    total_policies: int = 5000,
    active_ratio: float = 0.20,
    retention_days: int = 90,
    seed: int = 42,
    reference_date: dt.date | None = None,
) -> dict[str, Any]:
    """Generate the complete deterministic 5/5 dataset split into 4/5 legacy and 1/5 operational."""
    if total_policies < 20:
        raise ValueError("total_policies must be at least 20 to accommodate all cohorts and canaries.")
    if not (0.05 <= active_ratio <= 0.95):
        raise ValueError("active_ratio must be between 0.05 and 0.95.")
    if retention_days < 2:
        raise ValueError("retention_days must be at least 2.")

    ref_date = reference_date or dt.datetime.now(dt.timezone.utc).date()
    rng = random.Random(seed)

    dv_count = max(10, int(round(total_policies * active_ratio)))
    legacy_count = total_policies - dv_count

    dv_grace_count = max(1, int(round(dv_count * 0.10)))
    dv_archive_ready_count = max(1, int(round(dv_count * 0.10)))
    dv_active_count = dv_count - dv_grace_count - dv_archive_ready_count
    if dv_active_count < 1:
        raise ValueError("Dataset size too small to allocate active, grace, and archive-ready slices.")

    dv_policies: list[dict[str, Any]] = []
    dv_events: list[dict[str, Any]] = []
    legacy_policies: list[dict[str, Any]] = []
    legacy_events: list[dict[str, Any]] = []

    seq = 1

    # 1. Operational Dataverse Active cohort (starts with Canary POL-AUTO-DEMO01)
    demo01 = _make_policy_record(
        policy_number=CANARY_DEMO_SYNC,
        seq=seq,
        division="AUTO",
        status="Active",
        effective_date=ref_date - dt.timedelta(days=120),
        end_date=ref_date + dt.timedelta(days=245),
        premium=1450.00,
        coverage_tier="Comprehensive",
        archive_state="Live",
        notes="Fabric Link baseline",
        source_system="Dataverse_Operational",
        cohort="DV_Active",
        reference_date=ref_date,
    )
    dv_policies.append(demo01)
    dv_events.extend(_make_events_for_policy(demo01, rng, ref_date))
    seq += 1

    for _ in range(dv_active_count - 1):
        div = DIVISIONS[(seq - 1) % len(DIVISIONS)]
        status = "PendingRenewal" if rng.random() < 0.12 else "Active"
        days_remaining = rng.randint(15, 365)
        end_d = ref_date + dt.timedelta(days=days_remaining)
        eff_d = end_d - dt.timedelta(days=365)
        pol = _make_policy_record(
            policy_number=f"POL-{div}-{seq:06d}",
            seq=seq,
            division=div,
            status=status,
            effective_date=eff_d,
            end_date=end_d,
            premium=rng.uniform(450.0, 4800.0),
            coverage_tier=rng.choice(COVERAGE_TIERS),
            archive_state="Live",
            notes="Active operational policy",
            source_system="Dataverse_Operational",
            cohort="DV_Active",
            reference_date=ref_date,
        )
        dv_policies.append(pol)
        dv_events.extend(_make_events_for_policy(pol, rng, ref_date))
        seq += 1

    # 2. Operational Dataverse Grace Window cohort (1..retention_days-1 days ago, starts with EDGE89)
    edge89_days = retention_days - 1
    edge89_end = ref_date - dt.timedelta(days=edge89_days)
    edge89 = _make_policy_record(
        policy_number=CANARY_EDGE_89,
        seq=seq,
        division="AUTO",
        status="Expired",
        effective_date=edge89_end - dt.timedelta(days=365),
        end_date=edge89_end,
        premium=1120.50,
        coverage_tier="Standard",
        archive_state="Live",
        notes=f"Boundary canary: ended {edge89_days} days ago (must stay in Dataverse)",
        source_system="Dataverse_Operational",
        cohort="DV_Grace_Within_90d",
        reference_date=ref_date,
    )
    dv_policies.append(edge89)
    dv_events.extend(_make_events_for_policy(edge89, rng, ref_date))
    seq += 1

    for _ in range(dv_grace_count - 1):
        div = DIVISIONS[(seq - 1) % len(DIVISIONS)]
        days_ago = rng.randint(1, retention_days - 1)
        end_d = ref_date - dt.timedelta(days=days_ago)
        eff_d = end_d - dt.timedelta(days=365)
        pol = _make_policy_record(
            policy_number=f"POL-{div}-{seq:06d}",
            seq=seq,
            division=div,
            status=rng.choice(["Expired", "Cancelled"]),
            effective_date=eff_d,
            end_date=end_d,
            premium=rng.uniform(400.0, 3900.0),
            coverage_tier=rng.choice(COVERAGE_TIERS),
            archive_state="Live",
            notes="Recently ended within 90-day operational grace window",
            source_system="Dataverse_Operational",
            cohort="DV_Grace_Within_90d",
            reference_date=ref_date,
        )
        dv_policies.append(pol)
        dv_events.extend(_make_events_for_policy(pol, rng, ref_date))
        seq += 1

    # 3. Operational Dataverse Archive-Ready cohort (retention_days+1..180 days ago, starts with EDGE91)
    edge91_days = retention_days + 1
    edge91_end = ref_date - dt.timedelta(days=edge91_days)
    edge91 = _make_policy_record(
        policy_number=CANARY_EDGE_91,
        seq=seq,
        division="AUTO",
        status="Expired",
        effective_date=edge91_end - dt.timedelta(days=365),
        end_date=edge91_end,
        premium=1295.75,
        coverage_tier="Comprehensive",
        archive_state="EligibleForArchive",
        notes=f"Boundary canary: ended {edge91_days} days ago (eligible for archive and purge)",
        source_system="Dataverse_Operational",
        cohort="DV_Eligible_Over_90d",
        reference_date=ref_date,
    )
    dv_policies.append(edge91)
    dv_events.extend(_make_events_for_policy(edge91, rng, ref_date))
    seq += 1

    for _ in range(dv_archive_ready_count - 1):
        div = DIVISIONS[(seq - 1) % len(DIVISIONS)]
        days_ago = rng.randint(retention_days + 1, retention_days + 90)
        end_d = ref_date - dt.timedelta(days=days_ago)
        eff_d = end_d - dt.timedelta(days=365)
        pol = _make_policy_record(
            policy_number=f"POL-{div}-{seq:06d}",
            seq=seq,
            division=div,
            status=rng.choice(["Expired", "Cancelled"]),
            effective_date=eff_d,
            end_date=end_d,
            premium=rng.uniform(400.0, 4200.0),
            coverage_tier=rng.choice(COVERAGE_TIERS),
            archive_state="EligibleForArchive",
            notes="Seeded past 90-day cutoff for live archive and purge demonstration",
            source_system="Dataverse_Operational",
            cohort="DV_Eligible_Over_90d",
            reference_date=ref_date,
        )
        dv_policies.append(pol)
        dv_events.extend(_make_events_for_policy(pol, rng, ref_date))
        seq += 1

    # 4. Legacy 4/5 Historical Cohort (direct to OneLake Bronze, 181..1825 days ago)
    for _ in range(legacy_count):
        div = DIVISIONS[(seq - 1) % len(DIVISIONS)]
        days_ago = rng.randint(retention_days + 91, 1825)
        end_d = ref_date - dt.timedelta(days=days_ago)
        eff_d = end_d - dt.timedelta(days=365)
        pol = _make_policy_record(
            policy_number=f"POL-{div}-{seq:06d}",
            seq=seq,
            division=div,
            status=rng.choice(["Expired", "Cancelled"]),
            effective_date=eff_d,
            end_date=end_d,
            premium=rng.uniform(350.0, 4500.0),
            coverage_tier=rng.choice(COVERAGE_TIERS),
            archive_state="VerifiedInOneLake",
            notes="Pre-migrated 4/5 historical policy in OneLake",
            source_system="LegacyCRM_Archive",
            cohort="OneLake_Legacy_4of5",
            reference_date=ref_date,
        )
        legacy_policies.append(pol)
        legacy_events.extend(_make_events_for_policy(pol, rng, ref_date))
        seq += 1

    all_policies = dv_policies + legacy_policies
    manifest = {
        "generatorVersion": "1.0.0",
        "seed": seed,
        "referenceDate": ref_date.isoformat(),
        "retentionDays": retention_days,
        "activeRatio": active_ratio,
        "counts": {
            "totalPolicies": len(all_policies),
            "dataverseOperationalPolicies": len(dv_policies),
            "legacyOneLakePolicies": len(legacy_policies),
            "dataverseEvents": len(dv_events),
            "legacyOneLakeEvents": len(legacy_events),
            "byCohort": dict(Counter(p["seed_cohort"] for p in all_policies)),
            "byDivision": dict(Counter(p["demo_divisioncode"] for p in all_policies)),
            "byStatus": dict(Counter(p["demo_status"] for p in all_policies)),
        },
        "canaries": {
            "liveSyncCanary": CANARY_DEMO_SYNC,
            "graceBoundaryCanary": CANARY_EDGE_89,
            "archiveBoundaryCanary": CANARY_EDGE_91,
        },
        "checksums": {
            "dataverseOperationalSha256": compute_batch_sha256(dv_policies),
            "legacyOneLakeSha256": compute_batch_sha256(legacy_policies),
            "allFiveOfFiveSha256": compute_batch_sha256(all_policies),
        },
    }

    return {
        "dataverse_policies": dv_policies,
        "dataverse_events": dv_events,
        "legacy_policies": legacy_policies,
        "legacy_events": legacy_events,
        "manifest": manifest,
    }


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    fieldnames = list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _try_write_parquet(path: Path, rows: list[dict[str, Any]]) -> bool:
    try:
        import pyarrow as pa  # type: ignore[import-not-found]
        import pyarrow.parquet as pq  # type: ignore[import-not-found]
    except ImportError:
        return False
    table = pa.Table.from_pylist(rows)
    pq.write_table(table, path)
    return True


def write_dataset(dataset: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    """Persist generated synthetic datasets to output_dir (gitignored by default)."""
    output_dir.mkdir(parents=True, exist_ok=True)

    dv_pol_path = output_dir / "dataverse_active_1of5_policies.json"
    dv_evt_path = output_dir / "dataverse_active_1of5_events.json"
    leg_pol_jsonl = output_dir / "legacy_history_4of5_policies.jsonl"
    leg_evt_jsonl = output_dir / "legacy_history_4of5_events.jsonl"
    leg_pol_csv = output_dir / "legacy_history_4of5_policies.csv"
    leg_evt_csv = output_dir / "legacy_history_4of5_events.csv"
    manifest_path = output_dir / "generation_manifest.json"

    dv_pol_path.write_text(json.dumps(dataset["dataverse_policies"], indent=2), encoding="utf-8")
    dv_evt_path.write_text(json.dumps(dataset["dataverse_events"], indent=2), encoding="utf-8")
    _write_jsonl(leg_pol_jsonl, dataset["legacy_policies"])
    _write_jsonl(leg_evt_jsonl, dataset["legacy_events"])
    _write_csv(leg_pol_csv, dataset["legacy_policies"])
    _write_csv(leg_evt_csv, dataset["legacy_events"])

    parquet_written = _try_write_parquet(
        output_dir / "legacy_history_4of5_policies.parquet",
        dataset["legacy_policies"],
    ) and _try_write_parquet(
        output_dir / "legacy_history_4of5_events.parquet",
        dataset["legacy_events"],
    )

    manifest = dict(dataset["manifest"])
    manifest["parquetExported"] = parquet_written
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate deterministic 5/5 synthetic policy dataset.")
    parser.add_argument("--total-policies", type=int, default=5000, help="Total 5/5 policy count (default: 5000).")
    parser.add_argument("--active-ratio", type=float, default=0.20, help="Operational 1/5 share (default: 0.20).")
    parser.add_argument("--retention-days", type=int, default=90, help="90-day archive cutoff (default: 90).")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed (default: 42).")
    parser.add_argument(
        "--reference-date",
        type=str,
        default=None,
        help="ISO reference date YYYY-MM-DD (default: UTC today).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/generated"),
        help="Output folder (default: ./data/generated, gitignored).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    ref_date = dt.date.fromisoformat(args.reference_date) if args.reference_date else None
    dataset = generate_dataset(
        total_policies=args.total_policies,
        active_ratio=args.active_ratio,
        retention_days=args.retention_days,
        seed=args.seed,
        reference_date=ref_date,
    )
    manifest = write_dataset(dataset, args.output_dir)
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

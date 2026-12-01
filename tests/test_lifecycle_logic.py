"""Offline unit & lifecycle safety tests for the D365 + Fabric Link + OneLake Policy Platform.

Runs completely offline with Python standard library (`python -m unittest` or `pytest`),
requiring zero cloud credentials or external package downloads.
"""

from __future__ import annotations

import copy
import datetime as dt
import importlib.util
import json
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_module(name: str, relative_path: str):
    path = REPO_ROOT / relative_path
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load module {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


gen_mod = _load_module("generate_policies", "src/data-generator/generate_policies.py")
delta_mod = _load_module("delta_generator_job", "src/data-generator/delta_generator_job.py")
purge_mod = _load_module("execute_verified_purge", "src/dataverse/purge/execute_verified_purge.py")
tco_mod = _load_module("generic_tco_model", "src/tco-calculator/generic_tco_model.py")
udf_mod = _load_module("dataverse_on_demand_upsert", "src/udf/dataverse_on_demand_upsert.py")


class TestDeterministicGenerator(unittest.TestCase):
    def test_deterministic_5of5_split_and_canaries(self) -> None:
        ref_date = dt.date(2026, 11, 26)
        run_a = gen_mod.generate_dataset(total_policies=5000, active_ratio=0.20, retention_days=90, seed=42, reference_date=ref_date)
        run_b = gen_mod.generate_dataset(total_policies=5000, active_ratio=0.20, retention_days=90, seed=42, reference_date=ref_date)

        # Byte-identical deterministic outputs across runs
        self.assertEqual(run_a["manifest"]["checksums"], run_b["manifest"]["checksums"])
        self.assertEqual(len(run_a["dataverse_policies"]), 1000)
        self.assertEqual(len(run_a["legacy_policies"]), 4000)
        self.assertEqual(run_a["manifest"]["counts"]["totalPolicies"], 5000)

        # Zero overlap between 1/5 Dataverse and 4/5 OneLake legacy policy numbers
        dv_keys = {p["demo_policynumber"] for p in run_a["dataverse_policies"]}
        legacy_keys = {p["demo_policynumber"] for p in run_a["legacy_policies"]}
        self.assertEqual(len(dv_keys), 1000)
        self.assertEqual(len(legacy_keys), 4000)
        self.assertTrue(dv_keys.isdisjoint(legacy_keys))

        # All 3 boundary/sync canaries exist with exact expected properties
        by_key = {p["demo_policynumber"]: p for p in run_a["dataverse_policies"]}
        self.assertIn(gen_mod.CANARY_DEMO_SYNC, by_key)
        self.assertIn(gen_mod.CANARY_EDGE_89, by_key)
        self.assertIn(gen_mod.CANARY_EDGE_91, by_key)

        self.assertEqual(by_key[gen_mod.CANARY_DEMO_SYNC]["demo_status"], "Active")
        self.assertEqual(by_key[gen_mod.CANARY_DEMO_SYNC]["demo_notes"], "Fabric Link baseline")
        self.assertEqual(by_key[gen_mod.CANARY_EDGE_89]["demo_enddate"], (ref_date - dt.timedelta(days=89)).isoformat())
        self.assertEqual(by_key[gen_mod.CANARY_EDGE_91]["demo_enddate"], (ref_date - dt.timedelta(days=91)).isoformat())


class TestNinetyDayBoundaryLogic(unittest.TestCase):
    def test_exact_boundary_rules(self) -> None:
        ref_date = dt.date(2026, 11, 26)

        # Active & PendingRenewal are NEVER eligible regardless of age
        self.assertFalse(gen_mod.is_eligible_for_90d_archive("Active", ref_date - dt.timedelta(days=365), ref_date, 90))
        self.assertFalse(gen_mod.is_eligible_for_90d_archive("PendingRenewal", ref_date - dt.timedelta(days=120), ref_date, 90))
        self.assertFalse(gen_mod.is_eligible_for_90d_archive("Expired", None, ref_date, 90))

        # 89 days ago and exactly 90 days ago remain protected in Dataverse
        self.assertFalse(gen_mod.is_eligible_for_90d_archive("Expired", ref_date - dt.timedelta(days=89), ref_date, 90))
        self.assertFalse(gen_mod.is_eligible_for_90d_archive("Expired", ref_date - dt.timedelta(days=90), ref_date, 90))
        self.assertFalse(gen_mod.is_eligible_for_90d_archive("Cancelled", ref_date - dt.timedelta(days=90), ref_date, 90))

        # Strictly > 90 days (91+ days) is eligible
        self.assertTrue(gen_mod.is_eligible_for_90d_archive("Expired", ref_date - dt.timedelta(days=91), ref_date, 90))
        self.assertTrue(gen_mod.is_eligible_for_90d_archive("Cancelled", ref_date - dt.timedelta(days=91), ref_date, 90))

    def test_cohort_selection_on_generated_1of5_slice(self) -> None:
        ref_date = dt.date(2026, 11, 26)
        ds = gen_mod.generate_dataset(total_policies=5000, active_ratio=0.20, retention_days=90, seed=42, reference_date=ref_date)
        eligible = [
            p for p in ds["dataverse_policies"]
            if gen_mod.is_eligible_for_90d_archive(p["demo_status"], p["demo_enddate"], ref_date, 90)
        ]
        eligible_keys = {p["demo_policynumber"] for p in eligible}

        self.assertEqual(len(eligible), 100)
        self.assertIn(gen_mod.CANARY_EDGE_91, eligible_keys)
        self.assertNotIn(gen_mod.CANARY_EDGE_89, eligible_keys)
        self.assertNotIn(gen_mod.CANARY_DEMO_SYNC, eligible_keys)


class TestChecksumGateAndPurgeSafety(unittest.TestCase):
    def _build_valid_batch(self):
        ref_date = dt.date(2026, 11, 26)
        ds = gen_mod.generate_dataset(total_policies=100, active_ratio=0.20, retention_days=90, seed=42, reference_date=ref_date)
        candidates = [
            p for p in ds["dataverse_policies"]
            if gen_mod.is_eligible_for_90d_archive(p["demo_status"], p["demo_enddate"], ref_date, 90)
        ]
        sha = purge_mod.compute_policies_sha256(candidates)
        manifest = {
            "archive_batch_id": "BATCH-TEST-001",
            "policy_count": len(candidates),
            "source_sha256": sha,
            "archive_sha256": sha,
            "verification_status": "VERIFIED_READY_FOR_PURGE",
            "records": [
                {
                    "demo_policyid": p["demo_policyid"],
                    "demo_policynumber": p["demo_policynumber"],
                    "demo_enddate": p["demo_enddate"],
                    "archive_batch_id": "BATCH-TEST-001",
                }
                for p in candidates
            ],
        }
        return ref_date, candidates, manifest

    def test_checksum_mismatch_blocks_purge(self) -> None:
        ref_date, candidates, manifest = self._build_valid_batch()
        tampered = copy.deepcopy(candidates)
        tampered[0]["demo_notes"] = "TAMPERED_NOTE"

        delete_calls: list[str] = []
        with self.assertRaises(purge_mod.ArchiveVerificationError):
            purge_mod.execute_purge_batch(
                batch_manifest=manifest,
                org_url="https://example-sandbox.crm.dynamics.com",
                dry_run=False,
                reference_date=ref_date,
                archived_snapshot_rows=tampered,
                fetch_live_fn=lambda pid: candidates[0],
                delete_fn=lambda pid: (delete_calls.append(pid) or 204),
                throttle_ms=0,
            )
        self.assertEqual(delete_calls, [])

    def test_failed_status_blocks_purge(self) -> None:
        ref_date, _, manifest = self._build_valid_batch()
        manifest["verification_status"] = "FAILED_DO_NOT_PURGE"
        with self.assertRaises(purge_mod.ArchiveVerificationError):
            purge_mod.verify_archive_gate(manifest)

    def test_dry_run_never_deletes(self) -> None:
        ref_date, candidates, manifest = self._build_valid_batch()
        delete_calls: list[str] = []
        fetch_calls: list[str] = []

        receipt = purge_mod.execute_purge_batch(
            batch_manifest=manifest,
            org_url="https://<YOUR_ORG>.crm.dynamics.com",
            dry_run=True,
            reference_date=ref_date,
            archived_snapshot_rows=candidates,
            fetch_live_fn=lambda pid: (fetch_calls.append(pid) or None),
            delete_fn=lambda pid: (delete_calls.append(pid) or 204),
            throttle_ms=0,
        )
        self.assertEqual(receipt["mode"], "DRY_RUN")
        self.assertEqual(receipt["purged_count"], 0)
        self.assertEqual(fetch_calls, [])
        self.assertEqual(delete_calls, [])

    def test_execute_respects_live_reactivation_guard(self) -> None:
        ref_date, candidates, manifest = self._build_valid_batch()
        self.assertGreaterEqual(len(candidates), 2)

        # Simulate first policy being reactivated right before purge
        live_map = {p["demo_policyid"]: dict(p) for p in candidates}
        reactivated_id = candidates[0]["demo_policyid"]
        live_map[reactivated_id]["demo_status"] = "Active"

        deleted_ids: list[str] = []
        receipt = purge_mod.execute_purge_batch(
            batch_manifest=manifest,
            org_url="https://example-sandbox.crm.dynamics.com",
            dry_run=False,
            reference_date=ref_date,
            archived_snapshot_rows=candidates,
            fetch_live_fn=lambda pid: live_map.get(pid),
            delete_fn=lambda pid: (deleted_ids.append(pid) or 204),
            throttle_ms=0,
        )
        self.assertEqual(receipt["mode"], "EXECUTED")
        self.assertEqual(receipt["skipped_reactivated_count"], 1)
        self.assertEqual(receipt["purged_count"], len(candidates) - 1)
        self.assertNotIn(reactivated_id, deleted_ids)
        self.assertEqual(receipt["failed_count"], 0)


class TestGenericTcoCalculator(unittest.TestCase):
    def test_monotonic_positive_savings_and_reservation_discount(self) -> None:
        cfg = json.loads((REPO_ROOT / "config/tco-assumptions.example.json").read_text(encoding="utf-8"))
        payg = tco_mod.calculate_tco(cfg, use_reservation=False)
        ri = tco_mod.calculate_tco(cfg, use_reservation=True)

        h1, h3, h5 = payg["horizonTotals"][1], payg["horizonTotals"][3], payg["horizonTotals"][5]
        for opt in ("option1_all_5of5_dataverse", "option2_legacy_adls_synapse", "option3_recommended_1of5_onelake"):
            self.assertGreater(h1[opt], 0)
            self.assertLess(h1[opt], h3[opt])
            self.assertLess(h3[opt], h5[opt])

        # Recommended 1/5 + OneLake saves significantly over All 5/5 in Dataverse
        self.assertGreater(h5["savings_vs_option1"], 0)
        self.assertGreater(h5["savings_vs_option1_pct"], 50.0)

        # 1-Year Reservation reduces Fabric compute cost vs PAYG
        self.assertLess(
            ri["horizonTotals"][5]["option3_recommended_1of5_onelake"],
            payg["horizonTotals"][5]["option3_recommended_1of5_onelake"],
        )

        # Markdown report renders cleanly with disclaimer
        md = tco_mod.render_markdown_report(payg)
        self.assertIn("Disclaimer", md)
        self.assertIn("5-Year", md)

    def test_invalid_inputs_rejected(self) -> None:
        cfg = json.loads((REPO_ROOT / "config/tco-assumptions.example.json").read_text(encoding="utf-8"))
        bad_cfg = copy.deepcopy(cfg)
        bad_cfg["unitRatesIllustrative"]["dataverseDbPerGbMonth"] = -10.0
        with self.assertRaises(ValueError):
            tco_mod.calculate_tco(bad_cfg)

        bad_ratio = copy.deepcopy(cfg)
        bad_ratio["workload"]["activeDataverseRatio"] = 1.5
        with self.assertRaises(ValueError):
            tco_mod.calculate_tco(bad_ratio)

        bad_pool = copy.deepcopy(cfg)
        bad_pool["workload"]["includedDataverseDbPoolGb"] = -50.0
        with self.assertRaises(ValueError):
            tco_mod.calculate_tco(bad_pool)

    def test_included_dataverse_db_pool_reduces_net_overage(self) -> None:
        cfg = json.loads((REPO_ROOT / "config/tco-assumptions.example.json").read_text(encoding="utf-8"))
        no_pool = tco_mod.calculate_tco(cfg)

        with_pool_cfg = copy.deepcopy(cfg)
        with_pool_cfg["workload"]["includedDataverseDbPoolGb"] = 1000.0
        with_pool = tco_mod.calculate_tco(with_pool_cfg)

        self.assertEqual(with_pool["assumptions"]["includedDataverseDbPoolGb"], 1000.0)
        self.assertLess(
            with_pool["horizonTotals"][1]["option3_recommended_1of5_onelake"],
            no_pool["horizonTotals"][1]["option3_recommended_1of5_onelake"],
        )

        # Very large pool clamps billable Dataverse DB storage cleanly at zero (never negative)
        huge_pool_cfg = copy.deepcopy(cfg)
        huge_pool_cfg["workload"]["includedDataverseDbPoolGb"] = 1_000_000.0
        huge_pool = tco_mod.calculate_tco(huge_pool_cfg)
        self.assertGreater(huge_pool["horizonTotals"][1]["option3_recommended_1of5_onelake"], 0)
        md = tco_mod.render_markdown_report(with_pool)
        self.assertIn("1,000 GB", md)


class TestUdfAndArtifactIntegrity(unittest.TestCase):
    def test_udf_dry_run_and_validation(self) -> None:
        res = udf_mod.upsert_policy_note(
            policy_number="POL-AUTO-DEMO01",
            notes="Verified translytical note",
            status="Active",
            dry_run=True,
        )
        self.assertEqual(res["mode"], "DRY_RUN")
        self.assertEqual(res["policy_number"], "POL-AUTO-DEMO01")
        self.assertIsNone(res["http_status"])

        with self.assertRaises(ValueError):
            udf_mod.upsert_policy_note(policy_number="INVALID", notes="Bad key", dry_run=True)

        with self.assertRaises(ValueError):
            udf_mod.upsert_policy_note(
                policy_number="POL-AUTO-DEMO01",
                notes="Placeholder org must fail in execute mode",
                dry_run=False,
                org_url="https://<YOUR_ORG>.crm.dynamics.com",
            )

    def test_all_notebooks_and_json_artifacts_parse_cleanly(self) -> None:
        json_files = [
            "config/env-manifest.example.json",
            "config/tco-assumptions.example.json",
            "src/dataverse/schema/demo_policy_schema.json",
            "src/fabric/pipelines/pl_seamless_sync.json",
            "src/fabric/pipelines/pl_90d_archive_and_purge.json",
            "src/fabric/notebooks/nb_load_legacy_4of5.ipynb",
            "src/fabric/notebooks/nb_sync_dataverse_to_onelake.ipynb",
            "src/fabric/notebooks/nb_archive_90d_and_verify.ipynb",
            "src/fabric/notebooks/nb_reconcile_1of5_5of5.ipynb",
        ]
        for rel in json_files:
            data = json.loads((REPO_ROOT / rel).read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict, f"{rel} must parse to a JSON object")
            if rel.endswith(".ipynb"):
                self.assertEqual(data.get("nbformat"), 4)
                self.assertGreaterEqual(len(data.get("cells", [])), 3)

        # Verify sync notebook implements CDF guard + child-event watermarking + Fast Fabric normalization
        sync_src = "\n".join(
            "".join(cell.get("source", []))
            for cell in json.loads(
                (REPO_ROOT / "src/fabric/notebooks/nb_sync_dataverse_to_onelake.ipynb").read_text(encoding="utf-8")
            )["cells"]
        )
        self.assertIn("CDF_MAX_LOOKBACK_HOURS", sync_src)
        self.assertIn("readChangeFeed", sync_src)
        self.assertIn("demo_policyevent", sync_src)
        self.assertIn("normalize_nullable_str", sync_src)

        # Verify archive notebook uses distributed Spark SHA-256 + Silver durability pre-check
        archive_src = "\n".join(
            "".join(cell.get("source", []))
            for cell in json.loads(
                (REPO_ROOT / "src/fabric/notebooks/nb_archive_90d_and_verify.ipynb").read_text(encoding="utf-8")
            )["cells"]
        )
        self.assertIn("compute_distributed_sha256", archive_src)
        self.assertIn("missing_in_silver_cnt", archive_src)

        # Verify Draw.io & SVG architecture diagrams parse as strict valid XML
        for xml_rel in (
            "docs/diagram-01-data-takeon.drawio",
            "docs/diagram-01-data-takeon.svg",
            "docs/diagram-02-ongoing-deltas-and-archive.drawio",
            "docs/diagram-02-ongoing-deltas-and-archive.svg",
        ):
            ET.parse(REPO_ROOT / xml_rel)


class TestOnDemandDeltaGeneratorJob(unittest.TestCase):
    def test_single_burst_emits_all_7_delta_types_with_strict_prefix_isolation(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            state_dir = Path(td)
            executed_ops: list[dict] = []

            def fake_exec(op: dict) -> int:
                executed_ops.append(op)
                return 204

            summary = delta_mod.run_job_loop(
                state_dir=state_dir,
                org_url="https://example-sandbox.crm.dynamics.com",
                dry_run=False,
                once=True,
                seed=7,
                executor_fn=fake_exec,
            )
            self.assertEqual(summary["cycles_executed"], 1)
            self.assertEqual(set(summary["counts_by_delta_type"].keys()), set(delta_mod.ALL_DELTA_TYPES))
            for dt_name in delta_mod.ALL_DELTA_TYPES:
                self.assertEqual(summary["counts_by_delta_type"][dt_name], 1, f"Missing delta type {dt_name}")

            # Every single key must be strictly isolated under POL-DELTA- / EVT-POL-DELTA-
            actions_seen = {op["action"] for op in executed_ops}
            self.assertEqual(actions_seen, {"UPSERT_POLICY", "UPSERT_EVENT", "DELETE_POLICY"})
            for op in executed_ops:
                if op["entity"] == "demo_policy":
                    self.assertTrue(op["key"].startswith(delta_mod.DELTA_POLICY_PREFIX))
                else:
                    self.assertTrue(op["key"].startswith(delta_mod.DELTA_EVENT_PREFIX))

    def test_refuses_non_delta_keys_and_honors_dry_run_and_cleanup(self) -> None:
        state = delta_mod.default_state()
        bad_op = {
            "cycle": 1,
            "timestamp_utc": "2026-11-30T11:00:00Z",
            "delta_type": "DELETE_TRANSIENT_POLICY",
            "action": "DELETE_POLICY",
            "entity": "demo_policy",
            "key": "POL-AUTO-DEMO01",
            "payload": None,
            "summary": "Should be blocked",
        }
        with self.assertRaises(ValueError):
            delta_mod.execute_delta_ops([bad_op], state, dry_run=True)

        # Dry-run never invokes live executor; cleanup deletes all tracked delta records
        import random

        now_utc = dt.datetime(2026, 11, 30, 11, 0, 0, tzinfo=dt.timezone.utc)
        ops = delta_mod.plan_delta_cycle(state, now_utc, random.Random(1), include_immediate_delete=False)
        dry_res = delta_mod.execute_delta_ops(ops, state, dry_run=True)
        self.assertTrue(all(r["mode"] == "DRY_RUN" and r["http_status"] == 0 for r in dry_res))

        del_pols: list[str] = []
        del_evs: list[str] = []
        clean_res = delta_mod.cleanup_delta_records(
            state=state,
            dry_run=False,
            delete_policy_fn=lambda k: (del_pols.append(k) or 204),
            delete_event_fn=lambda k: (del_evs.append(k) or 204),
        )
        self.assertEqual(clean_res["mode"], "EXECUTED")
        self.assertGreater(clean_res["policies_deleted"], 0)
        self.assertGreater(clean_res["events_deleted"], 0)
        self.assertTrue(all(k.startswith(delta_mod.DELTA_POLICY_PREFIX) for k in del_pols))
        self.assertTrue(all(k.startswith(delta_mod.DELTA_EVENT_PREFIX) for k in del_evs))


if __name__ == "__main__":
    unittest.main()

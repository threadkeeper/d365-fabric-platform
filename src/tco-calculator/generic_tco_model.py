#!/usr/bin/env python3
"""Generic, Editable-Rate TCO & Architecture Sizing Calculator.

Compares three Dynamics 365 + Analytics storage/compute architectures over 1, 3, and 5 years
using 100% user-supplied / illustrative public retail rate placeholders:
  - Option 1 (Baseline): All 5/5 (100%) data kept inside Dataverse DB capacity.
  - Option 2 (Legacy Split): 1/5 Dataverse + duplicate ADLS Gen2 + Synapse Spark + separate Fabric.
  - Option 3 (Recommended): 1/5 Dataverse + Fabric Link + Single-Copy OneLake (PAYG & 1-Yr RI).

DISCLAIMER: All default numbers in config/tco-assumptions.example.json are illustrative
public placeholders — never customer quotes, negotiated discounts, or binding pricing.
Pure Python standard library (zero external dependencies).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

DEFAULT_ASSUMPTIONS_PATH = Path(__file__).resolve().parents[2] / "config" / "tco-assumptions.example.json"
GB_PER_TB = 1024.0


def validate_assumptions(cfg: dict[str, Any]) -> None:
    """Ensure all input parameters are finite, non-negative, and within sane bounds."""
    w = cfg["workload"]
    r = cfg["unitRatesIllustrative"]
    s = cfg["sizing"]

    if float(w["initialTotalDataTb"]) <= 0:
        raise ValueError("initialTotalDataTb must be > 0.")
    if not (0.05 <= float(w["activeDataverseRatio"]) <= 1.0):
        raise ValueError("activeDataverseRatio must be between 0.05 and 1.0.")
    if not (0.0 <= float(w["annualDataGrowthRate"]) <= 2.0):
        raise ValueError("annualDataGrowthRate must be between 0.0 and 2.0.")
    if not (0.0 <= float(w.get("dataverseFabricLinkAnalyticsOverheadRatio", 0.25)) <= 1.0):
        raise ValueError("dataverseFabricLinkAnalyticsOverheadRatio must be between 0.0 and 1.0.")
    if float(w.get("includedDataverseDbPoolGb", 0.0)) < 0:
        raise ValueError("includedDataverseDbPoolGb must be >= 0.")

    for key in (
        "dataverseDbPerGbMonth",
        "onelakeStoragePerGbMonth",
        "adlsGen2StoragePerGbMonth",
        "fabricCuHourlyPayg",
        "synapseSparkMonthlyBaseline",
    ):
        if float(r[key]) < 0:
            raise ValueError(f"Rate '{key}' must be >= 0.")

    if not (0.0 <= float(r["fabricReservationDiscountPct"]) < 1.0):
        raise ValueError("fabricReservationDiscountPct must be in [0.0, 1.0).")
    if float(s["legacySeparateFabricCu"]) <= 0 or float(s["recommendedConsolidatedFabricCu"]) <= 0:
        raise ValueError("Fabric CU sizing must be > 0.")
    if float(s["hoursPerMonth"]) <= 0:
        raise ValueError("hoursPerMonth must be > 0.")
    if not (0.0 <= float(s["contingencyPct"]) <= 1.0):
        raise ValueError("contingencyPct must be in [0.0, 1.0].")

    horizons = w.get("horizonYears", [1, 3, 5])
    if not horizons or any(int(y) <= 0 for y in horizons):
        raise ValueError("horizonYears must contain positive integers.")


def calculate_tco(cfg: dict[str, Any], use_reservation: bool = False) -> dict[str, Any]:
    """Compute cumulative 1/3/5-year TCO across all three architectural options."""
    validate_assumptions(cfg)

    w = cfg["workload"]
    r = cfg["unitRatesIllustrative"]
    s = cfg["sizing"]

    base_tb = float(w["initialTotalDataTb"])
    active_ratio = float(w["activeDataverseRatio"])
    growth = float(w["annualDataGrowthRate"])
    link_overhead = float(w.get("dataverseFabricLinkAnalyticsOverheadRatio", 0.25))
    included_dv_pool_gb = float(w.get("includedDataverseDbPoolGb", 0.0))
    horizons = sorted({int(y) for y in w.get("horizonYears", [1, 3, 5])})
    max_year = max(horizons)

    dv_rate = float(r["dataverseDbPerGbMonth"])
    ol_rate = float(r["onelakeStoragePerGbMonth"])
    adls_rate = float(r["adlsGen2StoragePerGbMonth"])
    cu_hourly = float(r["fabricCuHourlyPayg"])
    ri_discount = float(r["fabricReservationDiscountPct"]) if use_reservation else 0.0
    effective_cu_hourly = cu_hourly * (1.0 - ri_discount)
    synapse_mo = float(r["synapseSparkMonthlyBaseline"])

    legacy_cu = float(s["legacySeparateFabricCu"])
    rec_cu = float(s["recommendedConsolidatedFabricCu"])
    hours_mo = float(s["hoursPerMonth"])
    contingency = 1.0 + float(s["contingencyPct"])

    cumulative = {
        "option1_all_5of5_dataverse": 0.0,
        "option2_legacy_adls_synapse": 0.0,
        "option3_recommended_1of5_onelake": 0.0,
    }
    yearly_breakdown: list[dict[str, Any]] = []
    horizon_totals: dict[int, dict[str, float]] = {}

    for year in range(1, max_year + 1):
        # Mid-year average volume reflects continuous growth across the 12 months
        avg_total_tb = base_tb * ((1.0 + growth) ** (year - 0.5))
        avg_total_gb = avg_total_tb * GB_PER_TB
        active_1of5_gb = avg_total_gb * active_ratio

        # Option 1: 100% (5/5) stored in Dataverse DB (net of included license pool) + basic BI Fabric capacity
        opt1_billable_dv_gb = max(0.0, avg_total_gb - included_dv_pool_gb)
        opt1_dv_storage = opt1_billable_dv_gb * dv_rate * 12.0
        opt1_bi_compute = legacy_cu * effective_cu_hourly * hours_mo * 12.0
        opt1_year = (opt1_dv_storage + opt1_bi_compute) * contingency

        # Option 2: 1/5 Dataverse (net of included pool) + duplicate ADLS Gen2 (5/5) + OneLake (5/5) + Synapse Spark + separate Fabric
        opt2_billable_dv_gb = max(0.0, active_1of5_gb - included_dv_pool_gb)
        opt2_dv_storage = opt2_billable_dv_gb * dv_rate * 12.0
        opt2_adls_storage = avg_total_gb * adls_rate * 12.0
        opt2_onelake_storage = avg_total_gb * ol_rate * 12.0
        opt2_synapse_compute = synapse_mo * 12.0
        opt2_fabric_compute = legacy_cu * effective_cu_hourly * hours_mo * 12.0
        opt2_year = (
            opt2_dv_storage
            + opt2_adls_storage
            + opt2_onelake_storage
            + opt2_synapse_compute
            + opt2_fabric_compute
        ) * contingency

        # Option 3: 1/5 Dataverse (incl. Fabric Link <Table>-Analytics DB overhead on active 1/5, net of included pool)
        #           + single-copy 5/5 OneLake + consolidated Fabric capacity (no ADLS, no Synapse)
        opt3_billable_dv_gb = max(0.0, active_1of5_gb * (1.0 + link_overhead) - included_dv_pool_gb)
        opt3_dv_storage = opt3_billable_dv_gb * dv_rate * 12.0
        opt3_onelake_storage = avg_total_gb * ol_rate * 12.0
        opt3_fabric_compute = rec_cu * effective_cu_hourly * hours_mo * 12.0
        opt3_year = (opt3_dv_storage + opt3_onelake_storage + opt3_fabric_compute) * contingency

        cumulative["option1_all_5of5_dataverse"] += opt1_year
        cumulative["option2_legacy_adls_synapse"] += opt2_year
        cumulative["option3_recommended_1of5_onelake"] += opt3_year

        yearly_breakdown.append(
            {
                "year": year,
                "avg_total_tb": round(avg_total_tb, 2),
                "active_1of5_tb": round(avg_total_tb * active_ratio, 2),
                "option1_annual": round(opt1_year, 2),
                "option2_annual": round(opt2_year, 2),
                "option3_annual": round(opt3_year, 2),
            }
        )

        if year in horizons:
            o1 = round(cumulative["option1_all_5of5_dataverse"], 2)
            o2 = round(cumulative["option2_legacy_adls_synapse"], 2)
            o3 = round(cumulative["option3_recommended_1of5_onelake"], 2)
            savings_vs_opt1 = round(o1 - o3, 2)
            savings_vs_opt1_pct = round((savings_vs_opt1 / o1) * 100.0, 1) if o1 > 0 else 0.0
            savings_vs_opt2 = round(o2 - o3, 2)
            horizon_totals[year] = {
                "option1_all_5of5_dataverse": o1,
                "option2_legacy_adls_synapse": o2,
                "option3_recommended_1of5_onelake": o3,
                "savings_vs_option1": savings_vs_opt1,
                "savings_vs_option1_pct": savings_vs_opt1_pct,
                "savings_vs_option2": savings_vs_opt2,
            }

    return {
        "currency": cfg.get("currency", "USD"),
        "pricingMode": "1-Year Reservation (Fabric)" if use_reservation else "Pay-As-You-Go (Fabric)",
        "disclaimer": cfg.get("disclaimer", "Illustrative public list-price placeholders only."),
        "assumptions": {
            "initialTotalDataTb": base_tb,
            "activeDataverseRatio": active_ratio,
            "annualDataGrowthRate": growth,
            "dataverseFabricLinkAnalyticsOverheadRatio": link_overhead,
            "includedDataverseDbPoolGb": included_dv_pool_gb,
            "contingencyPct": float(s["contingencyPct"]),
        },
        "horizonTotals": horizon_totals,
        "yearlyBreakdown": yearly_breakdown,
    }


def render_markdown_report(result: dict[str, Any]) -> str:
    """Format the TCO calculation as a clean Markdown comparison report."""
    ccy = result["currency"]
    lines = [
        f"# Generic Architecture TCO Comparison ({result['pricingMode']})",
        "",
        f"> **Disclaimer**: {result['disclaimer']}",
        "",
        "## Workload Inputs",
        f"- Initial Total History (5/5): **{result['assumptions']['initialTotalDataTb']:.1f} TB**",
        f"- Active Dataverse Footprint Ratio (1/5): **{result['assumptions']['activeDataverseRatio'] * 100:.0f}%**",
        f"- Annual Data Growth Rate: **{result['assumptions']['annualDataGrowthRate'] * 100:.0f}%**",
        f"- Fabric Link `<Table>-Analytics` DB Overhead on Active 1/5: **{result['assumptions']['dataverseFabricLinkAnalyticsOverheadRatio'] * 100:.0f}%**",
        f"- Included Dataverse DB License Pool Headroom: **{result['assumptions']['includedDataverseDbPoolGb']:,.0f} GB** (add-on billed on overage only)",
        f"- Contingency Buffer: **{result['assumptions']['contingencyPct'] * 100:.0f}%**",
        "",
        f"## Cumulative TCO Summary ({ccy})",
        "",
        "| Horizon | Option 1: All 5/5 Dataverse | Option 2: Legacy ADLS + Synapse + Fabric | Option 3: Recommended 1/5 DV + OneLake | Savings vs Option 1 |",
        "|---|---:|---:|---:|---:|",
    ]
    for year, totals in sorted(result["horizonTotals"].items()):
        lines.append(
            f"| {year}-Year | {ccy} {totals['option1_all_5of5_dataverse']:,.0f} "
            f"| {ccy} {totals['option2_legacy_adls_synapse']:,.0f} "
            f"| {ccy} {totals['option3_recommended_1of5_onelake']:,.0f} "
            f"| {ccy} {totals['savings_vs_option1']:,.0f} ({totals['savings_vs_option1_pct']:.1f}%) |"
        )
    lines.extend(
        [
            "",
            "## Key Architectural Drivers",
            "1. **Dataverse DB Capacity Avoidance (~80% reduction)**: Keeping 4/5 historical policies in OneLake avoids storing cold records at transactional CRM database rates.",
            "2. **Elimination of Duplicate Storage & Compute**: Replacing deprecated Synapse Link Delta + ADLS Gen2 + Synapse Spark with native Fabric Link + single-copy OneLake shortcuts removes double storage and separate Spark clusters.",
            "3. **Honest Capacity Modeling**: Option 3 explicitly accounts for Dataverse `<Table>-Analytics` database overhead on the 1/5 linked tables and models OneLake storage + consolidated Fabric CUs.",
        ]
    )
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generic public-rate TCO comparison calculator.")
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_ASSUMPTIONS_PATH,
        help="Path to editable TCO assumptions JSON.",
    )
    parser.add_argument("--total-tb", type=float, default=None, help="Override initialTotalDataTb.")
    parser.add_argument("--active-ratio", type=float, default=None, help="Override activeDataverseRatio (default 0.20).")
    parser.add_argument("--growth-rate", type=float, default=None, help="Override annualDataGrowthRate.")
    parser.add_argument(
        "--included-dv-pool-gb",
        type=float,
        default=None,
        help="Override includedDataverseDbPoolGb (included license DB capacity before add-on overage applies).",
    )
    parser.add_argument(
        "--reservation",
        action="store_true",
        help="Apply the configured Fabric 1-Year Reservation discount percentage.",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of Markdown.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    if args.total_tb is not None:
        cfg["workload"]["initialTotalDataTb"] = args.total_tb
    if args.active_ratio is not None:
        cfg["workload"]["activeDataverseRatio"] = args.active_ratio
    if args.growth_rate is not None:
        cfg["workload"]["annualDataGrowthRate"] = args.growth_rate
    if args.included_dv_pool_gb is not None:
        cfg["workload"]["includedDataverseDbPoolGb"] = args.included_dv_pool_gb

    result = calculate_tco(cfg, use_reservation=args.reservation)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(render_markdown_report(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())

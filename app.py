# =============================================================================
# TGF PROCUREMENT OVERSIGHT AGENT — PROTOTYPE
# =============================================================================
# Single-file Flask app: synthetic data generation → agent pipeline → dashboard
# All data generated in memory at startup. No database or external APIs.
# =============================================================================

import os
import uuid
import math
import random
from datetime import datetime, timedelta

import pandas as pd
from rapidfuzz import process as rf_process, fuzz
import plotly.graph_objects as go
import plotly.io as pio
from flask import Flask, render_template_string, abort

# =============================================================================
# SECTION 1 — CONSTANTS
# =============================================================================

COUNTRIES = [
    "Nigeria", "Kenya", "Uganda", "Tanzania",
    "Zambia", "Mozambique", "Ethiopia", "Ghana",
]

COMMODITIES = [
    {"id": "arv",          "canonical_name": "Tenofovir/Lamivudine/Dolutegravir 30-tab strip", "who_code": "J05AR10",     "uom": "tablet",  "base_price": 0.10},
    {"id": "antimalarial", "canonical_name": "Artemether/Lumefantrine 24-tab blister",          "who_code": "P01BF01",     "uom": "tablet",  "base_price": 0.50},
    {"id": "bednet",       "canonical_name": "LLIN (Long-lasting insecticidal net)",            "who_code": "LLIN-001",    "uom": "net",     "base_price": 3.00},
    {"id": "rdt",          "canonical_name": "Malaria Rapid Diagnostic Test",                   "who_code": "RDT-MAL-001", "uom": "test",    "base_price": 0.55},
    {"id": "tb",           "canonical_name": "Rifampicin/Isoniazid 60-tab strip",              "who_code": "J04AM05",     "uom": "tablet",  "base_price": 0.20},
    {"id": "vitamins",     "canonical_name": "Vitamin A 200,000 IU capsule",                   "who_code": "VIT-A-200K",  "uom": "capsule", "base_price": 0.03},
]

COMMODITY_BY_ID = {c["id"]: c for c in COMMODITIES}
CANONICAL_NAMES = [c["canonical_name"] for c in COMMODITIES]
CANONICAL_TO_ID = {c["canonical_name"]: c["id"] for c in COMMODITIES}

BENCHMARK_DB = {
    "arv":          {"median": 0.10,  "p25": 0.085, "p75": 0.115},
    "antimalarial": {"median": 0.50,  "p25": 0.43,  "p75": 0.57},
    "bednet":       {"median": 3.00,  "p25": 2.60,  "p75": 3.40},
    "rdt":          {"median": 0.55,  "p25": 0.48,  "p75": 0.62},
    "tb":           {"median": 0.20,  "p25": 0.17,  "p75": 0.23},
    "vitamins":     {"median": 0.03,  "p25": 0.026, "p75": 0.034},
}

SUPPLIERS = [
    {"name": "MedSource International", "registered": True,  "who_prequalified": True,  "previously_flagged": False},
    {"name": "AfriHealth Supplies",     "registered": True,  "who_prequalified": True,  "previously_flagged": False},
    {"name": "GlobalPharma Ltd",        "registered": True,  "who_prequalified": False, "previously_flagged": False},
    {"name": "United Med Distributors", "registered": False, "who_prequalified": False, "previously_flagged": False},
    {"name": "Apex Pharma Solutions",   "registered": True,  "who_prequalified": False, "previously_flagged": True},
]
SUPPLIER_REGISTRY = {s["name"]: s for s in SUPPLIERS if s["registered"]}

# Spelling variants for fuzzy matching — minor typos and spacing only (no ingredient reordering)
# Slashes prevent token splitting, so reordered drug combos score too low with token_sort_ratio
DESCRIPTION_VARIANTS = {
    "arv": [
        "Tenofovir/Lamivudine/Dolutegravir 30-tab strip",
        "Tenofovr/Lamivudne/Dolutegravir 30-tab strip",
        "Tenofovir/Lamivudine/Dolutegravir 30tab strip",
        "Tenofovir/Lamivudine/Dolutegravir 30 tab strip",
        "Tenofovir/Lamivudine/Dolutegravir strip 30-tab",
    ],
    "antimalarial": [
        "Artemether/Lumefantrine 24-tab blister",
        "Artemeher/Lumefantrin 24-tab blister",
        "Artemether/Lumefantrine 24tab blister",
        "Artemether/Lumefantrine 24-tab blister pack",
        "Artemether/Lumefantrine blister pack 24-tab",
    ],
    "bednet": [
        "LLIN (Long-lasting insecticidal net)",
        "LLIN Long-lasting insecticidal net",
        "Long-lasting insecticidal net LLIN",
        "LLIN long-lasting insecticidal bednet",
        "Long lasting insecticidal net LLIN",
    ],
    "rdt": [
        "Malaria Rapid Diagnostic Test",
        "Malaria Rapid Diagnoistic Test",
        "Malaria Rapid Diagnostic Test kit",
        "Malaria Rapid Diagnositc Test",
        "Malaria Rapid Diagnostic Tests",
    ],
    "tb": [
        "Rifampicin/Isoniazid 60-tab strip",
        "Rifampicn/Isoniazd 60-tab strip",
        "Rifampicin/Isoniazid 60tab strip",
        "Rifampicin/Isoniazid strip 60-tab",
        "Rifampicin/Isoniazid 60-tab strips",
    ],
    "vitamins": [
        "Vitamin A 200,000 IU capsule",
        "Vitamin A 200000 IU capsule",
        "Vitamin A 200,000IU capsule",
        "Vitamine A 200,000 IU capsule",
        "Vitamin A 200,000 IU capsules",
    ],
}

# =============================================================================
# SECTION 2 — SYNTHETIC DATA GENERATOR
# =============================================================================

def generate_transactions() -> pd.DataFrame:
    random.seed(42)
    rows = []
    year = 2024

    REGISTERED_SUPPLIERS = ["MedSource International", "AfriHealth Supplies", "GlobalPharma Ltd"]
    DEFAULT_WEIGHTS = [60, 25, 15]
    NIGERIA_WEIGHTS = [80, 12, 8]  # Biased to organically produce MedSource concentration

    seq_counters = {c: 1 for c in COUNTRIES}

    def make_row(country, comm_id, supplier_name, quantity, unit_price, month, seq, day=None):
        comm = COMMODITY_BY_ID[comm_id]
        d = day if day else random.randint(1, 28)
        date = datetime(year, month, d)
        total_value = round(unit_price * quantity, 2)
        pr_name = f"PR-{country[:3].upper()}-{year}-{seq:03d}"
        raw_desc = random.choice(DESCRIPTION_VARIANTS[comm_id])
        tx_id = str(uuid.uuid4())[:8].upper()
        return {
            "tx_id": tx_id,
            "country": country,
            "commodity_raw": raw_desc,
            "commodity_id": comm_id,
            "supplier_name": supplier_name,
            "quantity": quantity,
            "unit_price": round(unit_price, 5),
            "total_value": total_value,
            "date": date,
            "pr_name": pr_name,
        }

    # --- Base pool: 37 clean-ish transactions across months 1–11 ---
    comm_ids = [c["id"] for c in COMMODITIES]
    for i in range(37):
        country = random.choice(COUNTRIES)
        comm_id = random.choice(comm_ids)
        base_price = COMMODITY_BY_ID[comm_id]["base_price"]
        unit_price = base_price * random.uniform(0.90, 1.10)
        quantity = random.randint(200, 2000)
        month = random.randint(1, 11)
        weights = NIGERIA_WEIGHTS if country == "Nigeria" else DEFAULT_WEIGHTS
        supplier_name = random.choices(REGISTERED_SUPPLIERS, weights=weights)[0]
        seq = seq_counters[country]
        seq_counters[country] += 1
        rows.append(make_row(country, comm_id, supplier_name, quantity, unit_price, month, seq))

    # --- Volume anomaly seed: 3 small Ghana antimalarial purchases in months 1–5 ---
    # These establish the rolling average so A6 can be detected as anomalous
    for seed_month in (1, 3, 5):
        seq = seq_counters["Ghana"]
        seq_counters["Ghana"] += 1
        rows.append(make_row("Ghana", "antimalarial", "AfriHealth Supplies",
                             quantity=500, unit_price=0.50 * random.uniform(0.92, 1.05),
                             month=seed_month, seq=seq))

    # ======================================================================
    # INJECTED ANOMALIES (10 rows)
    # ======================================================================

    # A1: ARV price spike — Nigeria, price 85% above benchmark (deviation → +6)
    #     + Nigeria supplier concentration flag (+1) → risk 7 → Request Clarification
    rows.append(make_row("Nigeria", "arv", "MedSource International",
                         quantity=5000, unit_price=0.10 * 1.85, month=6,
                         seq=seq_counters["Nigeria"]))
    seq_counters["Nigeria"] += 1

    # A2: Bed net price spike — Kenya, price 40% above benchmark → risk 2 → Monitor
    rows.append(make_row("Kenya", "bednet", "AfriHealth Supplies",
                         quantity=2000, unit_price=3.00 * 1.40, month=7,
                         seq=seq_counters["Kenya"]))
    seq_counters["Kenya"] += 1

    # A3: Unregistered supplier + price 60% above benchmark
    #     Uganda, RDT → unregistered (+2) + deviation 60% (+4) = 6 → Request Clarification
    rows.append(make_row("Uganda", "rdt", "United Med Distributors",
                         quantity=3000, unit_price=0.55 * 1.60, month=4,
                         seq=seq_counters["Uganda"]))
    seq_counters["Uganda"] += 1

    # A4: Unregistered supplier — Tanzania, vitamins, fair price → risk 2 → Monitor
    rows.append(make_row("Tanzania", "vitamins", "United Med Distributors",
                         quantity=10000, unit_price=0.03 * 1.05, month=5,
                         seq=seq_counters["Tanzania"]))
    seq_counters["Tanzania"] += 1

    # A5: Flagged supplier + price 90% above + high value — Ethiopia, RDT
    #     flagged (+3) + deviation 90% (+6) + value >$50k (+1) = 10 → Escalate to OIG
    rows.append(make_row("Ethiopia", "rdt", "Apex Pharma Solutions",
                         quantity=100000, unit_price=0.55 * 1.90, month=8,
                         seq=seq_counters["Ethiopia"]))
    seq_counters["Ethiopia"] += 1

    # A6: Volume anomaly — Ghana, antimalarial, qty 6× rolling avg (~500)
    #     volume (+1) + price 35% above (+2) = 3 → Monitor
    rows.append(make_row("Ghana", "antimalarial", "MedSource International",
                         quantity=3000, unit_price=0.50 * 1.35, month=9,
                         seq=seq_counters["Ghana"]))
    seq_counters["Ghana"] += 1

    # A7/A8/A9: Timing cluster — Zambia, December (day 5, 12, 20)
    #           Three large transactions in last 30 days → flag_timing on all three
    rows.append(make_row("Zambia", "arv", "GlobalPharma Ltd",
                         quantity=8000, unit_price=0.10 * 1.05, month=12, day=5,
                         seq=seq_counters["Zambia"]))
    seq_counters["Zambia"] += 1
    rows.append(make_row("Zambia", "bednet", "MedSource International",
                         quantity=5000, unit_price=3.00 * 1.02, month=12, day=12,
                         seq=seq_counters["Zambia"]))
    seq_counters["Zambia"] += 1
    rows.append(make_row("Zambia", "tb", "AfriHealth Supplies",
                         quantity=20000, unit_price=0.20 * 1.04, month=12, day=20,
                         seq=seq_counters["Zambia"]))
    seq_counters["Zambia"] += 1

    # A10: Flagged supplier + price 95% above + high value — Mozambique, antimalarial
    #      flagged (+3) + deviation 95% (+6) + value >$50k (+1) = 10 → Escalate to OIG
    rows.append(make_row("Mozambique", "antimalarial", "Apex Pharma Solutions",
                         quantity=120000, unit_price=0.50 * 1.95, month=10,
                         seq=seq_counters["Mozambique"]))
    seq_counters["Mozambique"] += 1

    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    return df


# =============================================================================
# SECTION 3 — AGENT LOGIC
# =============================================================================

def normalise_commodities(df: pd.DataFrame) -> pd.DataFrame:
    canonical_names = [c["canonical_name"] for c in COMMODITIES]
    matched_canonical = []
    matched_id = []
    matched_score = []

    for raw in df["commodity_raw"]:
        result = rf_process.extractOne(raw, canonical_names, scorer=fuzz.token_sort_ratio)
        if result and result[1] >= 80:
            name = result[0]
            matched_canonical.append(name)
            matched_id.append(CANONICAL_TO_ID[name])
            matched_score.append(result[1])
        else:
            matched_canonical.append("UNKNOWN")
            matched_id.append(None)
            matched_score.append(result[1] if result else 0)

    df = df.copy()
    df["commodity_canonical"] = matched_canonical
    # Overwrite commodity_id with the fuzzy-matched one (in case raw was inconsistent)
    df["commodity_id"] = matched_id
    df["fuzzy_score"] = matched_score
    return df


def check_benchmark_prices(df: pd.DataFrame) -> pd.DataFrame:
    benchmark_medians = []
    deviation_pcts = []
    price_flags = []

    for _, row in df.iterrows():
        if pd.isna(row["commodity_id"]):
            benchmark_medians.append(None)
            deviation_pcts.append(float("nan"))
            price_flags.append(False)
            continue
        bench = BENCHMARK_DB[row["commodity_id"]]
        median = bench["median"]
        dev = (row["unit_price"] - median) / median * 100
        benchmark_medians.append(median)
        deviation_pcts.append(round(dev, 2))
        price_flags.append(dev > 25.0)

    df = df.copy()
    df["benchmark_median"] = benchmark_medians
    df["deviation_pct"] = deviation_pcts
    df["price_flag"] = price_flags
    return df


def verify_suppliers(df: pd.DataFrame) -> pd.DataFrame:
    statuses = []
    flags = []
    registereds = []
    prequalifieds = []

    registry_names = list(SUPPLIER_REGISTRY.keys())

    for supplier_name in df["supplier_name"]:
        # Exact match first
        if supplier_name in SUPPLIER_REGISTRY:
            entry = SUPPLIER_REGISTRY[supplier_name]
        else:
            # Fuzzy match
            result = rf_process.extractOne(
                supplier_name, registry_names,
                scorer=fuzz.token_sort_ratio,
                score_cutoff=85,
            )
            entry = SUPPLIER_REGISTRY[result[0]] if result else None

        if entry is None:
            statuses.append("unregistered")
            flags.append(True)
            registereds.append(False)
            prequalifieds.append(False)
        elif entry["previously_flagged"]:
            statuses.append("flagged")
            flags.append(True)
            registereds.append(True)
            prequalifieds.append(entry["who_prequalified"])
        elif not entry["who_prequalified"]:
            statuses.append("not_prequalified")
            flags.append(False)
            registereds.append(True)
            prequalifieds.append(False)
        else:
            statuses.append("ok")
            flags.append(False)
            registereds.append(True)
            prequalifieds.append(True)

    df = df.copy()
    df["supplier_status"] = statuses
    df["supplier_flag"] = flags
    df["supplier_registered"] = registereds
    df["supplier_prequalified"] = prequalifieds
    return df


def detect_patterns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    # --- Concentration: one supplier >70% of transactions in a country ---
    country_totals = df.groupby("country")["tx_id"].count()
    supplier_counts = df.groupby(["country", "supplier_name"])["tx_id"].count()
    dominant_pairs = set()
    for (country, supplier), count in supplier_counts.items():
        if count / country_totals[country] > 0.70:
            dominant_pairs.add((country, supplier))
    df["flag_concentration"] = df.apply(
        lambda r: (r["country"], r["supplier_name"]) in dominant_pairs, axis=1
    )

    # --- Volume anomaly: quantity >150% of 6-month rolling avg ---
    df_sorted = df.sort_values("date").reset_index(drop=True)
    volume_flags = [False] * len(df_sorted)
    for i, row in df_sorted.iterrows():
        if row["commodity_id"] is None:
            continue
        window_start = row["date"] - timedelta(days=180)
        prior = df_sorted[
            (df_sorted.index < i) &
            (df_sorted["commodity_id"] == row["commodity_id"]) &
            (df_sorted["country"] == row["country"]) &
            (df_sorted["date"] >= window_start)
        ]
        if len(prior) < 2:
            continue
        avg_qty = prior["quantity"].mean()
        if row["quantity"] > avg_qty * 1.50:
            volume_flags[i] = True
    df_sorted["flag_volume"] = volume_flags
    # Merge back by tx_id
    volume_map = df_sorted.set_index("tx_id")["flag_volume"].to_dict()
    df["flag_volume"] = df["tx_id"].map(volume_map)

    # --- Timing anomaly: >30% of country annual spend in last 30 days ---
    max_date = df["date"].max()
    window_start = max_date - timedelta(days=30)
    country_annual = df.groupby("country")["total_value"].sum()
    country_last30 = df[df["date"] >= window_start].groupby("country")["total_value"].sum()
    timing_flagged_countries = set()
    for country in COUNTRIES:
        annual = country_annual.get(country, 0)
        last30 = country_last30.get(country, 0)
        if annual > 0 and last30 / annual > 0.30:
            timing_flagged_countries.add(country)
    df["flag_timing"] = (
        df["country"].isin(timing_flagged_countries) & (df["date"] >= window_start)
    )

    return df


def compute_risk_scores(df: pd.DataFrame) -> pd.DataFrame:
    def _score_row(row) -> int:
        score = 0
        dev = row["deviation_pct"]
        if not (isinstance(dev, float) and math.isnan(dev)):
            if dev > 75:
                score += 6
            elif dev > 50:
                score += 4
            elif dev > 25:
                score += 2
        if row["supplier_status"] == "unregistered":
            score += 2
        if row["supplier_status"] == "flagged":
            score += 3
        for col in ("flag_concentration", "flag_volume", "flag_timing"):
            if row[col]:
                score += 1
        if row["total_value"] > 50_000:
            score += 1
        return max(1, min(10, score))

    df = df.copy()
    df["risk_score"] = df.apply(_score_row, axis=1)
    df["action"] = df["risk_score"].apply(
        lambda s: "Escalate to OIG" if s >= 8 else "Request Clarification" if s >= 5 else "Monitor"
    )
    return df


def generate_exception_report(df: pd.DataFrame) -> pd.DataFrame:
    def _build_reasoning(row) -> str:
        parts = []
        if row["price_flag"]:
            parts.append(
                f"Unit price ${row['unit_price']:.4f} is {row['deviation_pct']:.1f}% above the "
                f"benchmark median of ${row['benchmark_median']:.4f} for {row['commodity_canonical']}."
            )
        if row["supplier_status"] == "unregistered":
            parts.append(
                f"Supplier '{row['supplier_name']}' was not found in the approved supplier registry."
            )
        elif row["supplier_status"] == "flagged":
            parts.append(
                f"Supplier '{row['supplier_name']}' is registered but carries a prior flag "
                f"for price manipulation (2024)."
            )
        if row["flag_concentration"]:
            parts.append(
                f"Supplier concentration alert: '{row['supplier_name']}' accounts for over 70% "
                f"of transactions in {row['country']}."
            )
        if row["flag_volume"]:
            parts.append(
                f"Volume anomaly: order quantity of {row['quantity']:,} units exceeds 150% of the "
                f"6-month rolling average for {row['commodity_canonical']} in {row['country']}."
            )
        if row["flag_timing"]:
            parts.append(
                f"End-of-period alert: this transaction falls within the final 30-day window, "
                f"which accounts for over 30% of {row['country']}'s annual procurement spend."
            )
        parts.append(
            f"Risk score: {row['risk_score']}/10. Recommended action: {row['action']}."
        )
        return " ".join(parts)

    flagged = df[
        df["price_flag"] | df["supplier_flag"] |
        df["flag_concentration"] | df["flag_volume"] | df["flag_timing"]
    ].copy()
    flagged["reasoning"] = flagged.apply(_build_reasoning, axis=1)
    return flagged.reset_index(drop=True)


def run_agent_pipeline():
    df = generate_transactions()
    df = normalise_commodities(df)
    df = check_benchmark_prices(df)
    df = verify_suppliers(df)
    df = detect_patterns(df)
    df = compute_risk_scores(df)
    exceptions_df = generate_exception_report(df)
    print(f"[TGF Agent] Pipeline complete. {len(df)} transactions processed, "
          f"{len(exceptions_df)} exceptions flagged.")
    return df, exceptions_df


# Run pipeline at startup
TRANSACTIONS_DF, EXCEPTIONS_DF = run_agent_pipeline()


# =============================================================================
# SECTION 4 — FLASK APP & ROUTES
# =============================================================================

app = Flask(__name__)


def _layout(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{title} — TGF Oversight</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ background: #1A2744; color: #fff; font-family: 'Segoe UI', Arial, sans-serif; min-height: 100vh; }}
    header {{ background: #0F1A36; padding: 18px 32px; border-bottom: 3px solid #E67E22; }}
    header h1 {{ font-size: 1.35rem; font-weight: 700; color: #fff; letter-spacing: 0.3px; }}
    header p.subtitle {{ font-size: 0.78rem; color: #8899BB; margin-top: 3px; letter-spacing: 0.5px; }}
    nav {{ margin-top: 14px; display: flex; gap: 6px; flex-wrap: wrap; }}
    nav a {{
      color: #fff; text-decoration: none; font-size: 0.82rem; padding: 6px 14px;
      border-radius: 4px; background: #1A2744; border: 1px solid #2D3F6B;
      transition: background 0.15s;
    }}
    nav a:hover, nav a.active {{ background: #E67E22; border-color: #E67E22; }}
    .page {{ padding: 28px 32px; }}
    .page-title {{ font-size: 1.1rem; font-weight: 600; color: #E67E22; margin-bottom: 18px; }}
    .card {{
      background: #fff; color: #1A2744; border-radius: 8px;
      padding: 0; overflow: hidden; box-shadow: 0 2px 12px rgba(0,0,0,0.3);
    }}
    .card-header {{
      background: #1A2744; color: #fff; padding: 14px 20px;
      font-size: 0.9rem; font-weight: 600; border-bottom: 2px solid #E67E22;
      display: flex; justify-content: space-between; align-items: center;
    }}
    .card-header .badge {{
      background: #E67E22; color: #fff; font-size: 0.75rem;
      padding: 2px 10px; border-radius: 10px;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.84rem; }}
    thead th {{
      background: #F7F8FA; color: #1A2744; padding: 11px 14px;
      text-align: left; font-weight: 600; border-bottom: 2px solid #E0E4EE;
      white-space: nowrap;
    }}
    tbody tr {{ border-bottom: 1px solid #E8EBF2; }}
    tbody tr:last-child {{ border-bottom: none; }}
    tbody td {{ padding: 10px 14px; color: #1A2744; vertical-align: middle; }}
    .row-escalate td {{ background: #C0392B !important; color: #fff !important; }}
    .row-escalate td a {{ color: #fff !important; }}
    .row-clarify td {{ background: #E67E22 !important; color: #fff !important; }}
    .row-clarify td a {{ color: #fff !important; }}
    .row-monitor td {{ background: #FFF3CD !important; color: #1A2744 !important; }}
    .row-monitor td a {{ color: #1A2744 !important; }}
    a.detail-link {{
      text-decoration: none; font-weight: 600;
      padding: 3px 10px; border-radius: 3px;
      border: 1px solid currentColor; font-size: 0.78rem;
    }}
    .rag-green {{ color: #27AE60; font-weight: 700; }}
    .rag-amber {{ color: #E67E22; font-weight: 700; }}
    .rag-red   {{ color: #C0392B; font-weight: 700; }}
    .stat-strip {{
      display: flex; gap: 16px; margin-bottom: 24px; flex-wrap: wrap;
    }}
    .stat-box {{
      background: #0F1A36; border: 1px solid #2D3F6B; border-radius: 8px;
      padding: 16px 24px; min-width: 150px;
    }}
    .stat-box .label {{ font-size: 0.72rem; color: #8899BB; text-transform: uppercase; letter-spacing: 0.8px; }}
    .stat-box .value {{ font-size: 1.6rem; font-weight: 700; color: #E67E22; margin-top: 4px; }}
    .detail-card {{
      background: #fff; color: #1A2744; border-radius: 8px;
      padding: 28px; box-shadow: 0 2px 12px rgba(0,0,0,0.3);
    }}
    .detail-card h2 {{ font-size: 1rem; font-weight: 700; margin-bottom: 18px; border-bottom: 2px solid #E67E22; padding-bottom: 8px; }}
    .detail-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 14px; margin-bottom: 22px; }}
    .detail-field .field-label {{ font-size: 0.72rem; text-transform: uppercase; color: #888; letter-spacing: 0.6px; }}
    .detail-field .field-value {{ font-size: 0.95rem; font-weight: 600; margin-top: 2px; }}
    .reasoning-box {{
      background: #F0F4FF; border-left: 4px solid #E67E22;
      border-radius: 0 6px 6px 0; padding: 16px 20px;
      font-size: 0.88rem; line-height: 1.65; color: #1A2744;
    }}
    .reasoning-box h3 {{ font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.6px; color: #E67E22; margin-bottom: 8px; }}
    .back-link {{ display: inline-block; margin-bottom: 20px; color: #E67E22; text-decoration: none; font-size: 0.85rem; }}
    .back-link:hover {{ text-decoration: underline; }}
    .chip {{
      display: inline-block; padding: 2px 8px; border-radius: 10px;
      font-size: 0.74rem; font-weight: 600;
    }}
    .chip-ok        {{ background: #D5F5E3; color: #1E8449; }}
    .chip-flagged   {{ background: #FADBD8; color: #C0392B; }}
    .chip-unreg     {{ background: #FDEBD0; color: #A04000; }}
    .chip-notpreq   {{ background: #EAF2FF; color: #1A5276; }}
    /* Action panel */
    .action-panel {{
      margin-top: 20px; border-radius: 8px; overflow: hidden;
      box-shadow: 0 2px 12px rgba(0,0,0,0.15);
    }}
    .action-header {{
      padding: 14px 20px; font-weight: 600; font-size: 0.88rem;
      display: flex; align-items: center; gap: 10px;
    }}
    .action-header-oig  {{ background: #C0392B; color: #fff; }}
    .action-header-clr  {{ background: #E67E22; color: #fff; }}
    .action-header-mon  {{ background: #2D3F6B; color: #fff; }}
    .action-body {{ background: #fff; color: #1A2744; padding: 20px 24px; }}
    .action-body label {{
      display: block; font-size: 0.72rem; text-transform: uppercase;
      letter-spacing: 0.6px; color: #888; margin-bottom: 4px; margin-top: 14px;
    }}
    .action-body label:first-child {{ margin-top: 0; }}
    .action-body .field-val {{
      font-size: 0.88rem; color: #1A2744; font-weight: 500;
    }}
    .action-body textarea {{
      width: 100%; border: 1px solid #D0D5E0; border-radius: 5px;
      padding: 10px 12px; font-size: 0.83rem; line-height: 1.55;
      color: #1A2744; font-family: 'Segoe UI', Arial, sans-serif;
      resize: vertical; min-height: 110px; margin-top: 6px;
    }}
    .action-body textarea:focus {{ outline: 2px solid #E67E22; border-color: transparent; }}
    .notify-list {{ margin: 6px 0 0; padding: 0; list-style: none; }}
    .notify-list li {{ font-size: 0.83rem; color: #444; padding: 3px 0; }}
    .notify-list li::before {{ content: "✓ "; color: #27AE60; font-weight: 700; }}
    .btn-action-oig {{
      margin-top: 18px; background: #C0392B; color: #fff; border: none;
      padding: 10px 24px; border-radius: 5px; font-size: 0.88rem; font-weight: 600;
      cursor: pointer; transition: background 0.15s;
    }}
    .btn-action-oig:hover {{ background: #A93226; }}
    .btn-action-clr {{
      margin-top: 18px; background: #E67E22; color: #fff; border: none;
      padding: 10px 24px; border-radius: 5px; font-size: 0.88rem; font-weight: 600;
      cursor: pointer; transition: background 0.15s;
    }}
    .btn-action-clr:hover {{ background: #CA6F1E; }}
    .action-success {{
      display: none; margin-top: 16px; background: #D5F5E3; border-left: 4px solid #27AE60;
      border-radius: 0 5px 5px 0; padding: 14px 18px; font-size: 0.88rem; color: #1A2744;
    }}
    .action-success strong {{ color: #1E8449; }}
    /* Loading overlay */
    #loading-overlay {{
      position: fixed; inset: 0; background: #0F1A36;
      z-index: 999; display: flex; flex-direction: column;
      align-items: center; justify-content: center;
      transition: opacity 0.6s ease;
    }}
    #loading-overlay h2 {{
      font-size: 1rem; color: #8899BB; letter-spacing: 1px;
      text-transform: uppercase; margin-bottom: 28px;
    }}
    #agent-terminal {{
      background: #000d1a; border: 1px solid #2D3F6B; border-radius: 8px;
      padding: 24px 32px; width: 560px; max-width: 90vw;
      font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 0.82rem;
      min-height: 220px;
    }}
    .log-line {{
      color: #7FB3D3; margin-bottom: 7px; opacity: 0;
      animation: fadein 0.3s forwards;
    }}
    .log-line.log-done {{ color: #2ECC71; font-weight: 600; }}
    .log-line.log-error {{ color: #E67E22; }}
    @keyframes fadein {{ to {{ opacity: 1; }} }}
    .progress-bar-wrap {{
      width: 560px; max-width: 90vw; height: 4px;
      background: #1A2744; border-radius: 2px; margin-top: 18px; overflow: hidden;
    }}
    .progress-bar-fill {{
      height: 100%; background: #E67E22; border-radius: 2px;
      width: 0%; transition: width 0.5s ease;
    }}
    /* Score bar for normalisation view */
    .score-bar-wrap {{ display: flex; align-items: center; gap: 8px; }}
    .score-bar {{
      height: 8px; border-radius: 4px; background: #E0E4EE; width: 80px; overflow: hidden;
    }}
    .score-bar-fill {{ height: 100%; border-radius: 4px; }}
    .raw-desc {{ font-style: italic; color: #555; font-size: 0.8rem; }}
    .arrow-cell {{ color: #E67E22; font-size: 1rem; text-align: center; }}
    .match-exact {{ color: #1E8449; font-size: 0.74rem; font-weight: 600; }}
    .match-fuzzy {{ color: #1A5276; font-size: 0.74rem; font-weight: 600; }}
    .match-unknown {{ color: #C0392B; font-size: 0.74rem; font-weight: 600; }}
    .highlight-row td {{ background: #FFFBF0 !important; }}
  </style>
</head>
<body>
<header>
  <h1>TGF Procurement Oversight Agent &mdash; Prototype</h1>
  <p class="subtitle">Powered by Agentic AI &nbsp;|&nbsp; For demonstration purposes only.</p>
  <nav>
    <a href="/ingest" class="{{"active" if title == "Load Transactions" else ""}}">1. Input Data</a>
    <a href="/normalisation" class="{{"active" if title == "Normalisation" else ""}}">2. Normalisation</a>
    <a href="/" class="{{"active" if title == "Exception Queue" else ""}}">3. Exception Queue</a>
    <a href="/countries" class="{{"active" if title == "Country Summary" else ""}}">4. Country Summary</a>
    <a href="/commodities" class="{{"active" if title == "Commodity Trends" else ""}}">5. Commodity Trends</a>
  </nav>
</header>
<div class="page">
{body}
</div>
</body>
</html>"""


# --- Template bodies (plain strings — Jinja2 {{ }} preserved) ---

EXCEPTION_QUEUE_BODY = """
{% set escalate = rows | selectattr('action', 'equalto', 'Escalate to OIG') | list %}
{% set clarify  = rows | selectattr('action', 'equalto', 'Request Clarification') | list %}
{% set monitor  = rows | selectattr('action', 'equalto', 'Monitor') | list %}
<div class="stat-strip">
  <div class="stat-box"><div class="label">Total Exceptions</div><div class="value">{{ rows | length }}</div></div>
  <div class="stat-box"><div class="label">Escalate to OIG</div><div class="value" style="color:#C0392B">{{ escalate | length }}</div></div>
  <div class="stat-box"><div class="label">Request Clarification</div><div class="value" style="color:#E67E22">{{ clarify | length }}</div></div>
  <div class="stat-box"><div class="label">Monitor</div><div class="value" style="color:#F1C40F">{{ monitor | length }}</div></div>
</div>
<div class="card">
  <div class="card-header">
    Exception Queue <span style="font-size:0.78rem;color:#8899BB">Sorted by risk score, highest first</span>
    <span class="badge">{{ rows | length }} flagged</span>
  </div>
  <table>
    <thead>
      <tr>
        <th>Country</th><th>Commodity</th><th>PR Name</th>
        <th>Tx Value</th><th>Dev %</th><th>Supplier Status</th>
        <th>Risk Score</th><th>Action</th>
      </tr>
    </thead>
    <tbody>
      {% for row in rows %}
      {% if row.action == 'Escalate to OIG' %}
      <tr class="row-escalate">
      {% elif row.action == 'Request Clarification' %}
      <tr class="row-clarify">
      {% else %}
      <tr class="row-monitor">
      {% endif %}
        <td>{{ row.country }}</td>
        <td>{{ row.commodity_canonical }}</td>
        <td style="font-size:0.78rem">{{ row.pr_name }}</td>
        <td>${{ "{:,.0f}".format(row.total_value) }}</td>
        <td>
          {% if row.price_flag %}
            +{{ "%.1f"|format(row.deviation_pct) }}%
          {% else %}
            &mdash;
          {% endif %}
        </td>
        <td>{{ row.supplier_status }}</td>
        <td style="font-weight:700">{{ row.risk_score }}/10</td>
        <td><a href="/transaction/{{ row.tx_id }}" class="detail-link">{{ row.action }}</a></td>
      </tr>
      {% endfor %}
    </tbody>
  </table>
</div>
"""

COUNTRY_SUMMARY_BODY = """
<div class="card">
  <div class="card-header">Country Health Summary</div>
  <table>
    <thead>
      <tr>
        <th>Country</th><th>Total Transactions</th><th>Total Value ($)</th>
        <th>Exception Count</th><th>Exception Rate</th><th>RAG Status</th>
      </tr>
    </thead>
    <tbody>
      {% for row in rows %}
      <tr>
        <td style="font-weight:600">{{ row.country }}</td>
        <td>{{ row.total_transactions }}</td>
        <td>${{ "{:,.0f}".format(row.total_value) }}</td>
        <td>{{ row.exception_count | int }}</td>
        <td>{{ "%.1f"|format(row.exception_rate) }}%</td>
        <td>
          {% if row.rag == 'Red' %}
            <span class="rag-red">&#9632; Red</span>
          {% elif row.rag == 'Amber' %}
            <span class="rag-amber">&#9632; Amber</span>
          {% else %}
            <span class="rag-green">&#9632; Green</span>
          {% endif %}
        </td>
      </tr>
      {% endfor %}
    </tbody>
  </table>
</div>
"""

COMMODITY_TRENDS_BODY = """
<div class="card">
  <div class="card-header">Commodity Price Trends — Average Paid vs Benchmark Median</div>
  <div style="padding:20px">
    {{ chart_html | safe }}
  </div>
</div>
"""

TRANSACTION_DETAIL_BODY = """
<a href="/" class="back-link">&larr; Back to Exception Queue</a>
<div class="detail-card">
  <h2>Transaction Detail — {{ tx.tx_id }}</h2>
  <div class="detail-grid">
    <div class="detail-field"><div class="field-label">PR Name</div><div class="field-value">{{ tx.pr_name }}</div></div>
    <div class="detail-field"><div class="field-label">Country</div><div class="field-value">{{ tx.country }}</div></div>
    <div class="detail-field"><div class="field-label">Commodity (Raw)</div><div class="field-value" style="font-size:0.82rem">{{ tx.commodity_raw }}</div></div>
    <div class="detail-field"><div class="field-label">Commodity (Canonical)</div><div class="field-value">{{ tx.commodity_canonical }}</div></div>
    <div class="detail-field"><div class="field-label">WHO Code</div><div class="field-value">{{ who_code }}</div></div>
    <div class="detail-field"><div class="field-label">Supplier</div><div class="field-value">{{ tx.supplier_name }}</div></div>
    <div class="detail-field">
      <div class="field-label">Supplier Status</div>
      <div class="field-value">
        {% if tx.supplier_status == 'ok' %}
          <span class="chip chip-ok">Approved</span>
        {% elif tx.supplier_status == 'flagged' %}
          <span class="chip chip-flagged">Previously Flagged</span>
        {% elif tx.supplier_status == 'unregistered' %}
          <span class="chip chip-unreg">Unregistered</span>
        {% else %}
          <span class="chip chip-notpreq">Not Prequalified</span>
        {% endif %}
      </div>
    </div>
    <div class="detail-field"><div class="field-label">Quantity</div><div class="field-value">{{ "{:,}".format(tx.quantity | int) }} {{ uom }}</div></div>
    <div class="detail-field"><div class="field-label">Unit Price</div><div class="field-value">${{ "%.5f"|format(tx.unit_price) }}</div></div>
    <div class="detail-field"><div class="field-label">Benchmark Median</div><div class="field-value">
      {% if tx.benchmark_median %}${{ "%.5f"|format(tx.benchmark_median) }}{% else %}&mdash;{% endif %}
    </div></div>
    <div class="detail-field"><div class="field-label">Benchmark Source</div><div class="field-value" style="font-size:0.82rem;color:#555">
      {% if tx.benchmark_median %}
        Global Pooled Procurement Median &middot; WHO-GPRM &middot; All regions
        <span style="display:block;font-size:0.72rem;color:#999;margin-top:2px">
          Production: segment by procurement channel &amp; region
        </span>
      {% else %}&mdash;{% endif %}
    </div></div>
    <div class="detail-field"><div class="field-label">Price Deviation</div><div class="field-value">
      {% if tx.price_flag %}<span style="color:#C0392B;font-weight:700">+{{ "%.1f"|format(tx.deviation_pct) }}%</span>
      {% elif tx.deviation_pct is not none %}{{ "%.1f"|format(tx.deviation_pct) }}%
      {% else %}&mdash;{% endif %}
    </div></div>
    <div class="detail-field"><div class="field-label">Total Value</div><div class="field-value" style="color:#C0392B">${{ "{:,.2f}".format(tx.total_value) }}</div></div>
    <div class="detail-field"><div class="field-label">Date</div><div class="field-value">{{ tx.date }}</div></div>
    <div class="detail-field"><div class="field-label">Risk Score</div><div class="field-value" style="font-size:1.2rem">
      {% if tx.risk_score >= 8 %}<span style="color:#C0392B">{{ tx.risk_score }}/10</span>
      {% elif tx.risk_score >= 5 %}<span style="color:#E67E22">{{ tx.risk_score }}/10</span>
      {% else %}<span style="color:#888">{{ tx.risk_score }}/10</span>{% endif %}
    </div></div>
  </div>

  <div class="reasoning-box">
    <h3>Agent Reasoning</h3>
    {{ reasoning }}
  </div>

  {# ---- ACTION PANEL ---- #}
  {% if tx.action == 'Escalate to OIG' %}
  <div class="action-panel" style="margin-top:24px">
    <div class="action-header action-header-oig">
      &#9888;&nbsp; Recommended Action: Escalate to Office of Inspector General
    </div>
    <div class="action-body">
      <label>Case Reference</label>
      <div class="field-val" style="font-family:monospace">OIG-2024-{{ tx.tx_id }}</div>

      <label>Notifying</label>
      <ul class="notify-list">
        <li>Office of Inspector General — oig@tgf-oversight.int</li>
        <li>Country Programme Manager — {{ tx.country }}</li>
        <li>Procurement Oversight Unit — procurement@tgf-oversight.int</li>
      </ul>

      <label>Case Summary (editable)</label>
      <textarea id="oig-summary">OIG ESCALATION — Ref: OIG-2024-{{ tx.tx_id }}

Transaction: {{ tx.pr_name }} | {{ tx.country }} | {{ tx.date }}
Commodity: {{ tx.commodity_canonical }}
Supplier: {{ tx.supplier_name }} (Status: {{ tx.supplier_status }})
Transaction Value: ${{ "{:,.2f}".format(tx.total_value) }}
Risk Score: {{ tx.risk_score }}/10

Agent Finding:
{{ reasoning }}

This case has been automatically escalated by the TGF Procurement Oversight Agent based on a composite risk score of {{ tx.risk_score }}/10. Immediate review and supplier audit is recommended.</textarea>

      <button class="btn-action-oig" onclick="confirmOIG()">Confirm Escalation to OIG</button>

      <div class="action-success" id="oig-success">
        <strong>&#10003; Case OIG-2024-{{ tx.tx_id }} has been raised.</strong><br>
        The Office of Inspector General, Country Programme Manager ({{ tx.country }}), and Procurement Oversight Unit
        have been notified. Expected review window: 5 working days. Transaction has been flagged as
        <em>Pending OIG Review</em> in the system.
      </div>
    </div>
  </div>
  <script>
  function confirmOIG() {
    document.querySelector('.btn-action-oig').disabled = true;
    document.querySelector('.btn-action-oig').textContent = 'Escalation Confirmed';
    document.querySelector('.btn-action-oig').style.background = '#888';
    document.getElementById('oig-success').style.display = 'block';
  }
  </script>

  {% elif tx.action == 'Request Clarification' %}
  <div class="action-panel" style="margin-top:24px">
    <div class="action-header action-header-clr">
      &#9993;&nbsp; Recommended Action: Request Clarification
    </div>
    <div class="action-body">
      <label>Clarification Reference</label>
      <div class="field-val" style="font-family:monospace">CLR-2024-{{ tx.tx_id }}</div>

      <label>To</label>
      <div class="field-val">{{ tx.country }} Procurement Focal Point &nbsp;&bull;&nbsp; {{ tx.supplier_name }}</div>

      <label>Clarification Request (editable)</label>
      <textarea id="clr-body">Dear {{ tx.country }} Procurement Team and {{ tx.supplier_name }},

Re: Clarification Request — {{ tx.pr_name }} (Ref: CLR-2024-{{ tx.tx_id }})

The TGF Procurement Oversight Unit has flagged the above transaction for clarification.

{{ reasoning }}

To resolve this query, please provide the following within 10 working days:
  1. Justification for the unit price submitted relative to prevailing market rates
  2. Evidence of competitive tendering or sole-source justification
  3. Copies of the signed purchase order and delivery confirmation

Failure to respond within the stated timeframe may result in escalation.

TGF Procurement Oversight Unit
procurement@tgf-oversight.int</textarea>

      <button class="btn-action-clr" onclick="sendClarification()">Send Clarification Request</button>

      <div class="action-success" id="clr-success">
        <strong>&#10003; Clarification request CLR-2024-{{ tx.tx_id }} sent.</strong><br>
        {{ tx.country }} Procurement Focal Point and {{ tx.supplier_name }} have been notified.
        Response due within 10 working days. If no response is received, this case will automatically
        escalate to OIG review.
      </div>
    </div>
  </div>
  <script>
  function sendClarification() {
    document.querySelector('.btn-action-clr').disabled = true;
    document.querySelector('.btn-action-clr').textContent = 'Request Sent';
    document.querySelector('.btn-action-clr').style.background = '#888';
    document.getElementById('clr-success').style.display = 'block';
  }
  </script>

  {% else %}
  <div class="action-panel" style="margin-top:24px">
    <div class="action-header action-header-mon">
      &#128065;&nbsp; Recommended Action: Monitor
    </div>
    <div class="action-body" style="display:flex;gap:12px;flex-wrap:wrap">
      <button onclick="markWatched(this)"
        style="background:#2D3F6B;color:#fff;border:none;padding:9px 20px;
               border-radius:5px;font-size:0.85rem;cursor:pointer">
        Add to Watch List
      </button>
      <button onclick="markReviewed(this)"
        style="background:#27AE60;color:#fff;border:none;padding:9px 20px;
               border-radius:5px;font-size:0.85rem;cursor:pointer">
        Mark as Reviewed — No Action
      </button>
      <div class="action-success" id="mon-success" style="width:100%"></div>
    </div>
  </div>
  <script>
  function markWatched(btn) {
    btn.disabled = true; btn.style.background = '#888';
    var s = document.getElementById('mon-success');
    s.style.display = 'block';
    s.innerHTML = '<strong>&#10003; Added to Watch List.</strong> This transaction will be reviewed at the next monthly oversight cycle.';
  }
  function markReviewed(btn) {
    btn.disabled = true; btn.style.background = '#888';
    var s = document.getElementById('mon-success');
    s.style.display = 'block';
    s.innerHTML = '<strong>&#10003; Marked as Reviewed.</strong> No further action required at this time. Record retained for audit trail.';
  }
  </script>
  {% endif %}

</div>
"""


@app.route("/")
def exception_queue():
    rows = EXCEPTIONS_DF.sort_values("risk_score", ascending=False).to_dict("records")
    body = render_template_string(EXCEPTION_QUEUE_BODY, rows=rows)
    return render_template_string(_layout("Exception Queue", body))


@app.route("/countries")
def country_summary():
    summary = TRANSACTIONS_DF.groupby("country").agg(
        total_transactions=("tx_id", "count"),
        total_value=("total_value", "sum"),
    ).reset_index()

    exc_counts = (
        EXCEPTIONS_DF.groupby("country").size()
        .reset_index(name="exception_count")
    )
    summary = summary.merge(exc_counts, on="country", how="left").fillna({"exception_count": 0})
    summary["exception_rate"] = summary["exception_count"] / summary["total_transactions"] * 100
    summary["rag"] = summary["exception_rate"].map(
        lambda r: "Red" if r > 30 else "Amber" if r >= 10 else "Green"
    )
    summary = summary.sort_values("exception_rate", ascending=False)
    rows = summary.to_dict("records")
    body = render_template_string(COUNTRY_SUMMARY_BODY, rows=rows)
    return render_template_string(_layout("Country Summary", body))


@app.route("/commodities")
def commodity_trends():
    avg_by_comm = TRANSACTIONS_DF.groupby("commodity_canonical")["unit_price"].mean()

    comm_labels = []
    avg_paid = []
    bench_medians = []

    for c in COMMODITIES:
        label = c["canonical_name"]
        comm_labels.append(label)
        avg_paid.append(round(avg_by_comm.get(label, c["base_price"]), 5))
        bench_medians.append(BENCHMARK_DB[c["id"]]["median"])

    # Shorten labels for display
    short_labels = ["ARVs\n(TLD)", "Antimalarials\n(AL)", "Bed Nets\n(LLIN)", "RDTs", "TB Meds\n(RIF/INH)", "Vitamin A"]

    fig = go.Figure(data=[
        go.Bar(
            name="Avg Price Paid",
            x=short_labels,
            y=avg_paid,
            marker_color="#E67E22",
            text=[f"${v:.4f}" for v in avg_paid],
            textposition="outside",
        ),
        go.Bar(
            name="Benchmark Median",
            x=short_labels,
            y=bench_medians,
            marker_color="#2ECC71",
            text=[f"${v:.4f}" for v in bench_medians],
            textposition="outside",
        ),
    ])
    fig.update_layout(
        barmode="group",
        template="plotly_dark",
        paper_bgcolor="#fff",
        plot_bgcolor="#F7F8FA",
        font=dict(color="#1A2744", family="Segoe UI, Arial"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(t=40, b=40, l=20, r=20),
        height=420,
        yaxis=dict(title="Unit Price (USD)", gridcolor="#E0E4EE", color="#1A2744"),
        xaxis=dict(color="#1A2744"),
        title=dict(
            text="Average Price Paid vs Benchmark Median by Commodity",
            font=dict(size=13, color="#1A2744"),
        ),
    )
    chart_html = pio.to_html(fig, full_html=False, include_plotlyjs="cdn")
    body = render_template_string(COMMODITY_TRENDS_BODY, chart_html=chart_html)
    return render_template_string(_layout("Commodity Trends", body))


@app.route("/transaction/<tx_id>")
def transaction_detail(tx_id):
    row_df = TRANSACTIONS_DF[TRANSACTIONS_DF["tx_id"] == tx_id]
    if row_df.empty:
        abort(404)
    tx = row_df.iloc[0].to_dict()
    # Format date nicely
    tx["date"] = tx["date"].strftime("%d %b %Y") if hasattr(tx["date"], "strftime") else str(tx["date"])

    exc_row = EXCEPTIONS_DF[EXCEPTIONS_DF["tx_id"] == tx_id]
    if not exc_row.empty:
        reasoning = exc_row.iloc[0]["reasoning"]
    else:
        reasoning = "No anomalies detected for this transaction. All checks passed."

    comm = COMMODITY_BY_ID.get(tx.get("commodity_id")) or {}
    who_code = comm.get("who_code", "—")
    uom = comm.get("uom", "units")

    body = render_template_string(
        TRANSACTION_DETAIL_BODY,
        tx=tx,
        reasoning=reasoning,
        who_code=who_code,
        uom=uom,
    )
    return render_template_string(_layout("Transaction Detail", body))


INGEST_BODY = """
<div style="margin-bottom:18px;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px">
  <div>
    <p style="color:#8899BB;font-size:0.85rem;line-height:1.6;max-width:680px">
      This is the <strong style="color:#fff">raw transaction feed</strong> as received from country procurement
      systems — unvalidated, heterogeneous descriptions, mixed formatting. The agent ingests this data
      and runs a five-step oversight pipeline before any human reviews a single row.
    </p>
  </div>
  <div style="display:flex;gap:10px;align-items:center">
    <button id="btn-replay" onclick="startStream()"
      style="background:#2D3F6B;color:#fff;border:1px solid #4A5F8A;padding:7px 16px;
             border-radius:4px;cursor:pointer;font-size:0.82rem">
      &#8635; Replay
    </button>
    <a id="btn-analyse" href="/"
      style="display:none;background:#E67E22;color:#fff;border:none;padding:8px 20px;
             border-radius:4px;font-size:0.85rem;font-weight:600;text-decoration:none">
      Run Oversight Analysis &#8594;
    </a>
  </div>
</div>

<!-- Status bar -->
<div style="display:flex;align-items:center;gap:16px;margin-bottom:14px">
  <div id="status-text" style="font-size:0.82rem;color:#E67E22;font-family:monospace;min-width:240px">
    Ready. Press Replay or wait...
  </div>
  <div style="flex:1;height:4px;background:#0F1A36;border-radius:2px;overflow:hidden">
    <div id="ingest-prog" style="height:100%;background:#E67E22;width:0%;transition:width 0.15s ease;border-radius:2px"></div>
  </div>
  <div id="count-badge" style="font-size:0.78rem;color:#8899BB;white-space:nowrap">0 / {{ total }} loaded</div>
</div>

<div class="card">
  <div class="card-header">
    Raw Transaction Feed
    <span class="badge" id="feed-badge">0 rows</span>
  </div>
  <div style="max-height:520px;overflow-y:auto" id="table-wrap">
    <table>
      <thead>
        <tr>
          <th>Date</th><th>Country</th><th>PR Name</th>
          <th>Commodity Description <span style="color:#8899BB;font-weight:400;font-size:0.75rem">(as submitted)</span></th>
          <th>Supplier</th><th>Qty</th><th>Unit Price</th><th>Total Value</th>
        </tr>
      </thead>
      <tbody id="feed-body"></tbody>
    </table>
  </div>
</div>

<script>
var TX_DATA = {{ tx_json | safe }};
var timer = null;

function formatMoney(v) {
  return '$' + v.toLocaleString('en-US', {minimumFractionDigits:2, maximumFractionDigits:2});
}
function formatDate(s) {
  var d = new Date(s);
  return d.toLocaleDateString('en-GB', {day:'2-digit', month:'short', year:'numeric'});
}

function startStream() {
  clearTimeout(timer);
  document.getElementById('feed-body').innerHTML = '';
  document.getElementById('ingest-prog').style.width = '0%';
  document.getElementById('count-badge').textContent = '0 / ' + TX_DATA.length + ' loaded';
  document.getElementById('feed-badge').textContent = '0 rows';
  document.getElementById('btn-analyse').style.display = 'none';
  document.getElementById('status-text').textContent = 'Receiving transaction stream...';
  var wrap = document.getElementById('table-wrap');
  var i = 0;
  var total = TX_DATA.length;

  function addRow() {
    if (i >= total) {
      document.getElementById('status-text').textContent =
        '✓ ' + total + ' transactions received. Pipeline ready.';
      document.getElementById('btn-analyse').style.display = 'inline-block';
      return;
    }
    var r = TX_DATA[i];
    var tr = document.createElement('tr');
    tr.style.opacity = '0';
    tr.style.transition = 'opacity 0.25s';

    var supStyle = r.supplier_flag
      ? 'color:#C0392B;font-weight:600'
      : (r.supplier_status === 'not_prequalified' ? 'color:#E67E22' : '');

    tr.innerHTML =
      '<td style="font-size:0.78rem;white-space:nowrap">' + formatDate(r.date) + '</td>' +
      '<td>' + r.country + '</td>' +
      '<td style="font-size:0.78rem;font-family:monospace">' + r.pr_name + '</td>' +
      '<td style="font-style:italic;color:#555;font-size:0.8rem">' + r.commodity_raw + '</td>' +
      '<td style="' + supStyle + ';font-size:0.82rem">' + r.supplier_name + '</td>' +
      '<td style="text-align:right">' + r.quantity.toLocaleString() + '</td>' +
      '<td style="text-align:right;font-family:monospace">' + formatMoney(r.unit_price) + '</td>' +
      '<td style="text-align:right;font-family:monospace">' + formatMoney(r.total_value) + '</td>';

    document.getElementById('feed-body').appendChild(tr);
    requestAnimationFrame(function() { tr.style.opacity = '1'; });
    wrap.scrollTop = wrap.scrollHeight;

    i++;
    var pct = Math.round(i / total * 100);
    document.getElementById('ingest-prog').style.width = pct + '%';
    document.getElementById('count-badge').textContent = i + ' / ' + total + ' loaded';
    document.getElementById('feed-badge').textContent = i + ' rows';
    document.getElementById('status-text').textContent =
      'Receiving transaction stream... (' + i + '/' + total + ')';

    timer = setTimeout(addRow, 90);
  }
  timer = setTimeout(addRow, 200);
}

window.addEventListener('load', function() { setTimeout(startStream, 400); });
</script>
"""


@app.route("/ingest")
def ingest():
    tx_records = (
        TRANSACTIONS_DF[["tx_id", "date", "country", "pr_name", "commodity_raw",
                          "supplier_name", "supplier_flag", "supplier_status",
                          "quantity", "unit_price", "total_value"]]
        .sort_values("date")
        .copy()
    )
    tx_records["date"] = tx_records["date"].dt.strftime("%Y-%m-%d")
    import json
    tx_json = json.dumps(tx_records.to_dict("records"))
    body = render_template_string(INGEST_BODY, total=len(tx_records), tx_json=tx_json)
    return render_template_string(_layout("Load Transactions", body))


NORMALISATION_BODY = """
<div style="margin-bottom:20px">
  <p style="color:#8899BB;font-size:0.85rem;line-height:1.6">
    The agent uses <strong style="color:#E67E22">fuzzy string matching</strong> (rapidfuzz token_sort_ratio)
    to map heterogeneous raw transaction descriptions to canonical WHO commodity names.
    This handles abbreviations, misspellings, and word-order differences across country reporting systems.
    Rows with a raw description that differs from the canonical name are highlighted.
  </p>
</div>
<div class="card">
  <div class="card-header">
    Commodity Normalisation — Raw Input vs Canonical Catalogue
    <span class="badge">{{ rows | length }} transactions</span>
  </div>
  <table>
    <thead>
      <tr>
        <th>TX ID</th>
        <th>Country</th>
        <th>Raw Description (as submitted)</th>
        <th style="text-align:center">→</th>
        <th>Canonical Name</th>
        <th>WHO Code</th>
        <th>Fuzzy Score</th>
        <th>Match Type</th>
      </tr>
    </thead>
    <tbody>
      {% for row in rows %}
      <tr class="{{ 'highlight-row' if row.is_fuzzy else '' }}">
        <td style="font-family:monospace;font-size:0.78rem">{{ row.tx_id }}</td>
        <td>{{ row.country }}</td>
        <td class="raw-desc">{{ row.commodity_raw }}</td>
        <td class="arrow-cell">→</td>
        <td style="font-weight:{% if row.is_fuzzy %}600{% else %}400{% endif %}">
          {{ row.commodity_canonical }}
        </td>
        <td style="font-family:monospace;font-size:0.78rem;color:#888">{{ row.who_code }}</td>
        <td>
          <div class="score-bar-wrap">
            <div class="score-bar">
              <div class="score-bar-fill" style="width:{{ row.fuzzy_score }}%;background:{{ row.score_colour }}"></div>
            </div>
            <span style="font-size:0.78rem;color:#444">{{ row.fuzzy_score }}</span>
          </div>
        </td>
        <td>
          {% if row.commodity_canonical == 'UNKNOWN' %}
            <span class="match-unknown">No match</span>
          {% elif row.is_fuzzy %}
            <span class="match-fuzzy">Fuzzy</span>
          {% else %}
            <span class="match-exact">Exact</span>
          {% endif %}
        </td>
      </tr>
      {% endfor %}
    </tbody>
  </table>
</div>
"""


@app.route("/normalisation")
def normalisation():
    canonical_map = {c["canonical_name"]: c for c in COMMODITIES}
    rows = []
    for _, r in TRANSACTIONS_DF.iterrows():
        comm = COMMODITY_BY_ID.get(r["commodity_id"]) or {}
        who_code = comm.get("who_code", "—")
        score = int(r["fuzzy_score"]) if not pd.isna(r["fuzzy_score"]) else 0
        # Score colour: green ≥90, amber 80–89, red <80
        if score >= 90:
            colour = "#27AE60"
        elif score >= 80:
            colour = "#E67E22"
        else:
            colour = "#C0392B"
        is_fuzzy = (
            r["commodity_canonical"] != "UNKNOWN" and
            r["commodity_raw"].strip() != r["commodity_canonical"].strip()
        )
        rows.append({
            "tx_id": r["tx_id"],
            "country": r["country"],
            "commodity_raw": r["commodity_raw"],
            "commodity_canonical": r["commodity_canonical"],
            "who_code": who_code,
            "fuzzy_score": score,
            "score_colour": colour,
            "is_fuzzy": is_fuzzy,
        })
    # Sort: fuzzy matches first (most interesting), then exact, then unknowns
    rows.sort(key=lambda x: (0 if x["commodity_canonical"] == "UNKNOWN" else 1 if x["is_fuzzy"] else 2, -x["fuzzy_score"]))
    body = render_template_string(NORMALISATION_BODY, rows=rows)
    return render_template_string(_layout("Normalisation", body))


# =============================================================================
# SECTION 6 — ENTRYPOINT
# =============================================================================

if __name__ == "__main__":
    print("\nTGF Procurement Oversight Agent — Prototype")
    print("=" * 50)
    print(f"  Transactions: {len(TRANSACTIONS_DF)}")
    print(f"  Exceptions:   {len(EXCEPTIONS_DF)}")
    print(f"  Countries:    {len(COUNTRIES)}")
    print(f"  Commodities:  {len(COMMODITIES)}")
    print("=" * 50)
    print("  Open: http://localhost:5000")
    print()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)

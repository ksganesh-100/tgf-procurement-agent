# TGF Procurement Oversight Agent — Prototype

> **For demonstration purposes only.** All data is entirely synthetic. No real supplier, transaction, or pricing data is used.

A command-line + web dashboard prototype that demonstrates end-to-end procurement oversight for a global health grant-making organisation, powered by an agentic AI pipeline.

---

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run the app
python app.py

# 3. Open your browser
# http://localhost:5000
```

Python 3.11+ required.

---

## What It Does

The agent ingests a synthetic feed of 50 procurement transactions across 8 Sub-Saharan Africa countries and 6 health commodity types, then runs a five-step oversight pipeline:

| Step | Component | What it does |
|------|-----------|--------------|
| 1 | **Commodity Normalisation** | Fuzzy-matches raw transaction descriptions to a canonical commodity catalogue (handles abbreviations and misspellings) |
| 2 | **Benchmark Comparison** | Compares each unit price against WHO-aligned benchmark medians; flags if >25% above median |
| 3 | **Supplier Verification** | Cross-checks each supplier against a registry; flags unregistered or previously-flagged suppliers |
| 4 | **Pattern Detection** | Identifies three structural risk patterns: supplier concentration, volume anomalies, end-of-period spend spikes |
| 5 | **Risk Scoring** | Produces a composite 1–10 risk score and recommends Monitor / Request Clarification / Escalate to OIG |

---

## Dashboard Views

| URL | View | Description |
|-----|------|-------------|
| `/` | **Exception Queue** | All flagged transactions sorted by risk score. Colour-coded: red = Escalate, amber = Request Clarification, yellow = Monitor. |
| `/countries` | **Country Summary** | Per-country totals, exception counts, exception rate %, and RAG status indicator. |
| `/commodities` | **Commodity Trends** | Plotly bar chart comparing average price paid vs benchmark median for each commodity type. |
| `/transaction/<id>` | **Transaction Detail** | Full transaction record plus the agent's plain-English reasoning (why it was flagged, risk score, recommended action). |

---

## Synthetic Data Design

### Countries (8)
Nigeria, Kenya, Uganda, Tanzania, Zambia, Mozambique, Ethiopia, Ghana

### Commodities (6)

| Commodity | WHO Code | Unit | Benchmark Median |
|-----------|----------|------|-----------------|
| Tenofovir/Lamivudine/Dolutegravir 30-tab strip | J05AR10 | tablet | $0.10 |
| Artemether/Lumefantrine 24-tab blister | P01BF01 | tablet | $0.50 |
| LLIN (Long-lasting insecticidal net) | LLIN-001 | net | $3.00 |
| Malaria Rapid Diagnostic Test | RDT-MAL-001 | test | $0.55 |
| Rifampicin/Isoniazid 60-tab strip | J04AM05 | tablet | $0.20 |
| Vitamin A 200,000 IU capsule | VIT-A-200K | capsule | $0.03 |

### Suppliers (5)

| Supplier | Registered | WHO Prequalified | Flag History |
|----------|------------|-----------------|--------------|
| MedSource International | Yes | Yes | None |
| AfriHealth Supplies | Yes | Yes | None |
| GlobalPharma Ltd | Yes | No | None |
| United Med Distributors | **No** | No | — |
| Apex Pharma Solutions | Yes | No | **Price manipulation (2024)** |

### Injected Anomalies (10)

| # | Type | Description |
|---|------|-------------|
| A1 | Price spike | ARV unit price 45% above benchmark — Nigeria |
| A2 | Price spike | Bed net unit price 35% above benchmark — Kenya |
| A3 | Unregistered supplier | United Med Distributors — Uganda, RDTs |
| A4 | Unregistered supplier | United Med Distributors — Tanzania, vitamins |
| A5 | Flagged supplier, high value | Apex Pharma Solutions — Ethiopia, 50,000 RDTs |
| A6 | Volume anomaly | Ghana antimalarial order 3× rolling average |
| A7–A9 | Timing cluster | Three large Zambia transactions in December (final 30 days) |
| A10 | Compound: flagged supplier + price spike | Apex Pharma Solutions, antimalarials 30% above benchmark — Mozambique |

---

## Agent Scoring Logic

```
Risk Score (1–10):
  +2 / +4 / +6   price deviation > 25% / 50% / 75%
  +2              unregistered supplier
  +3              previously flagged supplier
  +1              supplier concentration flag
  +1              volume anomaly flag
  +1              timing anomaly flag
  +1              transaction value > $50,000
  clamp to [1, 10]

Recommended Action:
  score ≥ 8  →  Escalate to OIG
  score 5–7  →  Request Clarification
  score < 5  →  Monitor
```

---

## File Structure

```
tgf proc/
├── app.py           # Everything: data generation, agent pipeline, Flask app, HTML templates
├── requirements.txt # Python dependencies
└── README.md        # This file
```

---

## Dependencies

| Package | Purpose |
|---------|---------|
| `flask` | Web framework serving the four dashboard views |
| `pandas` | DataFrame operations for transaction processing and aggregation |
| `rapidfuzz` | Fuzzy string matching for commodity normalisation and supplier verification |
| `plotly` | Interactive bar chart for the Commodity Trends view |

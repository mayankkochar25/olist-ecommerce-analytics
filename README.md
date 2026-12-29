# Olist Brazilian E-Commerce Analytics

**Live Interactive Report:** [https://mayankkochar25.github.io/olist-ecommerce-analytics/](https://mayankkochar25.github.io/olist-ecommerce-analytics/)

## Executive Summary & The Core Marketplace Problem

Between September 2016 and October 2018, Olist generated **R\$ 15.84M in gross GMV** (`R$ 13.59M` product revenue + `R$ 2.25M` freight) across **99,441 orders** and **96,096 unique buyers**. Yet the marketplace faces two structural constraints:

1. **A chronic retention ceiling:** Only **3.12% of buyers (2,997)** placed a second order (`customer_unique_id` grain). Almost all revenue is driven by one-time acquisition rather than repeat purchasing.
2. **Delivery-delay satisfaction cliffs:** While **92.08%** of delivered orders arrived on or before the estimated SLA, the late **7.92%** trigger a severe drop in customer review scores and concentrate disproportionately in the North and Northeast regions.

---

## Dataset Overview, License & Join Hygiene

- **Source:** Kaggle [`olistbr/brazilian-ecommerce`](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) (`CC BY-NC-SA 4.0`)
- **Coverage:** Sept 2016 – Oct 2018 (`2016-09`, `2016-10`, `2016-12`, `2018-09`, and `2018-10` are partial edge months and are explicitly flagged in charts and excluded from YoY comparisons).
- **Schema & Grain Reconciliation:**
  - **Buyer identity:** Uses `customer_unique_id` (96,096) rather than `customer_id` (99,441, which regenerates per order).
  - **Orphaned orders:** `order_items` omits **775 orders** (`603` unavailable, `164` canceled, `5` created, `2` invoiced, `1` shipped). `orders` is kept as the denominator for fulfillment KPIs.
  - **Payments & reviews:** **2,961 orders** have multiple payment rows and **551 extra review rows** exist; both tables are aggregated to the `order_id` grain before joining to avoid double-counting revenue.
  - **Total checkout payments:** `R$ 16,008,872.12` (slightly above itemized GMV due to rounding, vouchers, and canceled/invoiced orders with payment records).

See [`data/data_dictionary.md`](data/data_dictionary.md) for the complete schema table.

---

## Analytical Stack

- **Python (`analysis.py`):** Pandas 3.0-safe cleaning, Portuguese-to-English category mapping, Brazilian macro-region mapping (27 states → 5 regions), cohort/RFM/Pareto computation, JSON `allow_nan=False` export, and local SQLite loading.
- **SQL (`analysis.sql`):** Production-style CTEs, window functions (`ROW_NUMBER`, `NTILE`, `SUM() OVER()`), safe `NULLIF` division, verified against local SQLite (`data/raw/olist.db`, gitignored).
- **Frontend (`index.html`, `style.css`, `app.js`):** Zero-build editorial showcase matching *Our World in Data* / *Financial Times* typography and color discipline, powered by Chart.js and vanilla JS.

---

## Key Findings

- **Like-for-like Growth (Jan–Aug 2018 vs. Jan–Aug 2017):** Gross GMV grew **+139.4%** and total orders grew **+135.1%**.
- **Fulfillment Breakdown:** **96,478** delivered (`97.0%`), **1,729** in-progress (`1.7%`), and **1,234** canceled/unavailable (`1.2%`).
- **Freight Burden:** Freight represents **14.21%** of gross GMV (`R$ 2.25M` of `R$ 15.84M`), with Average Order Value (gross) of **R\$ 160.58**.
- **Delivery Speed:** Average delivery takes **12.6 days**; **92.08%** arrive on time or early.
- **Seller Concentration (Pareto):** Out of **3,095** sellers, the **top 10%** generate **67.56%** of product revenue and the **top 20%** generate **82.69%**.

---

## 3 Concrete Business Recommendations

1. **Recalibrate SLA buffers by macro-region and state:** Replace flat national delivery-window promises with state-specific carrier buffers for high-delay Northeast/North lanes, targeting a 30% reduction in `4+ days late` surprises that drive 1–2 star reviews.
2. **Deploy post-purchase win-back for At-Risk High-Value buyers:** Trigger a targeted 30-day second-order credit and category recommendation flow for single-order buyers in the top spend quartile (`monetary >= p75`) to lift repeat buyer rate from **3.12%** toward **5.5–6.5%**.
3. **Institute seller-tier SLA incentives and penalties:** Because the top 20% of sellers drive **82.69%** of revenue, enforce quarterly dispatch-SLA scorecards on active sellers (`>= 30` orders)—pairing fee rebates for `< 5%` late rates with temporary search demotion for persistent outliers.

---

## Reproducing Locally

Place the Kaggle CSVs inside `data/raw/` (gitignored), then run:

```bash
python analysis.py
```

This regenerates all compact CSV/JSON aggregates in `data/` (`< 100 KB` total) and rebuilds `data/raw/olist.db` for verifying `analysis.sql`.

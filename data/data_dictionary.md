# Data Dictionary & Schema Hygiene

Source: [Olist Brazilian E-Commerce Public Dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) (`CC BY-NC-SA 4.0`), covering orders placed between **September 2016 and October 2018**.

## Raw Table Row Counts (Gitignored in `data/raw/`)

| Table | Rows | Primary / Composite Key | Notes |
| --- | ---: | --- | --- |
| `olist_orders_dataset.csv` | 99,441 | `order_id` | Denominator for all fulfillment and status KPIs. |
| `olist_order_items_dataset.csv` | 112,650 | `(order_id, order_item_id)` | Excludes 775 orphaned orders (`603` unavailable, `164` canceled, `5` created, `2` invoiced, `1` shipped). |
| `olist_order_payments_dataset.csv` | 103,886 | `(order_id, payment_sequential)` | 2,961 orders have >1 payment row; aggregated to `order_id` grain before joining. |
| `olist_order_reviews_dataset.csv` | 99,224 | `(review_id, order_id)` | 551 extra review rows collapsed to `order_id` grain (latest review kept for delay scoring). |
| `olist_customers_dataset.csv` | 99,441 | `customer_id` | **`customer_unique_id` (96,096 unique)** is used for buyer identity, repeat rate, cohorts, and RFM. |
| `olist_products_dataset.csv` | 32,951 | `product_id` | Missing category names mapped explicitly to `uncategorized`. |
| `olist_sellers_dataset.csv` | 3,095 | `seller_id` | Mapped to 5 Brazilian macro-regions. |
| `product_category_name_translation.csv` | 71 | `product_category_name` | Translates Portuguese categories to English. |

*(Note: `olist_geolocation_dataset.csv` is excluded from the pipeline as state/macro-region aggregation covers regional logistics cleanly without inflating compute.)*

## Exported Compact Aggregates (`data/`)

| File | Description |
| --- | --- |
| `summary_metrics.json` | Single JSON payload consumed by the GitHub Pages interactive showcase (verified `allow_nan=False`). |
| `monthly_metrics.csv` | Monthly orders, completed orders, unique buyers, product revenue, freight, GMV, and partial-month flag. |
| `delivery_delay_buckets.csv` | 6 delivery-delay buckets (`Early`, `On Time`, `1–3 Days Late`, `4–7 Days Late`, `8–14 Days Late`, `15+ Days Late`) with avg review score and % 1–2 star reviews. |
| `regional_delivery_performance.csv` | Late-delivery %, avg delivery days, freight-to-price %, and avg review score by 5 Brazilian macro-regions. |
| `state_delivery_performance.csv` | Same metrics across all 27 Brazilian states (`UF`). |
| `cohort_retention.csv` | Monthly first-purchase cohort (`YYYY-MM`) vs. `M+0` to `M+11` active buyers and retention %. |
| `rfm_segments.csv` | 5 business segments (`Champions`, `Loyal / Repeat`, `Recent First-Time`, `At-Risk High-Value`, `Hibernating / Lost`). |
| `category_economics.csv` | Top 15 English product categories by gross GMV, AOV, freight-to-price ratio, and avg review score. |
| `payment_economics.csv` | Payment method mix (credit card, boleto, voucher, debit card) with share % and avg transaction value. |
| `seller_sla_summary.csv` | Top 200 active sellers (`>= 30` orders) with order count, revenue, late-delivery %, and avg review score. |

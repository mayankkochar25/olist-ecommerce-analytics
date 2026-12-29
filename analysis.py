"""
Olist Brazilian E-Commerce Analytics Pipeline
Loads raw CSVs from data/raw/, enforces relational grain hygiene (Pandas 3.0 safe),
computes 6 business analytics modules, exports compact JSON/CSV aggregates to data/,
and populates a local SQLite database (data/raw/olist.db) for SQL verification.
"""

from __future__ import annotations

import json
import math
import sqlite3
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
RAW_DIR = BASE_DIR / "data" / "raw"
OUT_DIR = BASE_DIR / "data"
DB_PATH = RAW_DIR / "olist.db"

STATE_TO_REGION: dict[str, str] = {
    # North (7)
    "AC": "North", "AM": "North", "AP": "North", "PA": "North",
    "RO": "North", "RR": "North", "TO": "North",
    # Northeast (9)
    "AL": "Northeast", "BA": "Northeast", "CE": "Northeast", "MA": "Northeast",
    "PB": "Northeast", "PE": "Northeast", "PI": "Northeast", "RN": "Northeast",
    "SE": "Northeast",
    # Central-West (4)
    "DF": "Central-West", "GO": "Central-West", "MS": "Central-West", "MT": "Central-West",
    # Southeast (4)
    "ES": "Southeast", "MG": "Southeast", "RJ": "Southeast", "SP": "Southeast",
    # South (3)
    "PR": "South", "RS": "South", "SC": "South",
}


def normalize_city(series: pd.Series) -> pd.Series:
    """Strip diacritics and title-case city names safely."""
    def _clean(val: Any) -> str:
        if pd.isna(val):
            return "Unknown"
        s = str(val).strip()
        s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
        return " ".join(s.split()).title()
    return series.map(_clean)


def sanitize_for_json(obj: Any) -> Any:
    """Recursively convert NaN/Infinity/numpy scalars to JSON-safe Python values."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return {str(k): sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize_for_json(v) for v in obj]
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, 4)
    return obj


def safe_div(num: float, den: float, scale: float = 1.0) -> float | None:
    if den is None or den == 0 or pd.isna(den) or pd.isna(num):
        return None
    return float(num) / float(den) * scale


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print("Loading raw Olist CSVs from:", RAW_DIR)

    orders = pd.read_csv(RAW_DIR / "olist_orders_dataset.csv")
    items = pd.read_csv(RAW_DIR / "olist_order_items_dataset.csv")
    payments = pd.read_csv(RAW_DIR / "olist_order_payments_dataset.csv")
    reviews = pd.read_csv(RAW_DIR / "olist_order_reviews_dataset.csv")
    customers = pd.read_csv(RAW_DIR / "olist_customers_dataset.csv")
    products = pd.read_csv(RAW_DIR / "olist_products_dataset.csv")
    sellers = pd.read_csv(RAW_DIR / "olist_sellers_dataset.csv")
    translations = pd.read_csv(RAW_DIR / "product_category_name_translation.csv")

    raw_counts = {
        "orders": int(len(orders)),
        "order_items": int(len(items)),
        "order_payments": int(len(payments)),
        "order_reviews": int(len(reviews)),
        "customers": int(len(customers)),
        "products": int(len(products)),
        "sellers": int(len(sellers)),
        "category_translations": int(len(translations)),
    }
    print("Raw row counts:", raw_counts)

    # ── Cleaning & Relational Hygiene (Pandas 3.0 safe) ───────────────────────
    date_cols = [
        "order_purchase_timestamp",
        "order_approved_at",
        "order_delivered_carrier_date",
        "order_delivered_customer_date",
        "order_estimated_delivery_date",
    ]
    for col in date_cols:
        orders[col] = pd.to_datetime(orders[col], errors="coerce")

    customers.loc[:, "customer_city_clean"] = normalize_city(customers["customer_city"])
    customers.loc[:, "macro_region"] = customers["customer_state"].map(STATE_TO_REGION).fillna("Unknown")

    sellers.loc[:, "seller_city_clean"] = normalize_city(sellers["seller_city"])
    sellers.loc[:, "macro_region"] = sellers["seller_state"].map(STATE_TO_REGION).fillna("Unknown")

    # Product category translation (missing -> uncategorized)
    products = products.merge(translations, on="product_category_name", how="left")
    products.loc[:, "category_en"] = (
        products["product_category_name_english"]
        .fillna(products["product_category_name"])
        .fillna("uncategorized")
        .astype(str)
        .str.strip()
        .replace("", "uncategorized")
    )

    # Payments grain: aggregate to order_id before joining
    pay_orders_multi = int((payments.groupby("order_id").size() > 1).sum())
    payments_agg = (
        payments.groupby("order_id", as_index=False)
        .agg(
            payment_value_total=("payment_value", "sum"),
            payment_rows=("payment_sequential", "count"),
            max_installments=("payment_installments", "max"),
            primary_payment_type=("payment_type", "first"),
        )
    )

    # Reviews grain: deduplicate / aggregate to order_id before joining
    review_dupes_dropped = int(len(reviews) - reviews["order_id"].nunique())
    reviews["review_creation_date"] = pd.to_datetime(reviews["review_creation_date"], errors="coerce")
    reviews_sorted = reviews.sort_values("review_creation_date", ascending=True)
    reviews_agg = (
        reviews_sorted.groupby("order_id", as_index=False)
        .agg(
            review_score=("review_score", "mean"),
            review_score_latest=("review_score", "last"),
            review_count=("review_id", "count"),
        )
    )

    # Order items grain: aggregate to order_id for order-level reconciliation
    items_agg = (
        items.groupby("order_id", as_index=False)
        .agg(
            item_count=("order_item_id", "count"),
            product_revenue=("price", "sum"),
            freight_value=("freight_value", "sum"),
            total_item_value=("price", "sum"),
        )
    )
    items_agg.loc[:, "gross_order_value"] = items_agg["product_revenue"] + items_agg["freight_value"]

    # Join order-level master table (orders as denominator!)
    order_master = (
        orders
        .merge(
            customers[["customer_id", "customer_unique_id", "customer_city_clean", "customer_state", "macro_region"]],
            on="customer_id",
            how="left",
        )
        .merge(items_agg, on="order_id", how="left")
        .merge(payments_agg, on="order_id", how="left")
        .merge(reviews_agg, on="order_id", how="left")
    )

    orphaned_orders = int(order_master["item_count"].isna().sum())
    orphaned_by_status = (
        order_master.loc[order_master["item_count"].isna(), "order_status"]
        .value_counts()
        .to_dict()
    )
    orphaned_by_status = {str(k): int(v) for k, v in orphaned_by_status.items()}
    print(f"Orphaned orders (no order_items): {orphaned_orders} -> {orphaned_by_status}")
    print(f"Orders with >1 payment row: {pay_orders_multi}")
    print(f"Extra review rows collapsed to order_id: {review_dupes_dropped}")

    # ── 1. Executive KPIs & Revenue Reconciliation ────────────────────────────
    total_orders = int(len(order_master))
    unique_customer_ids = int(customers["customer_id"].nunique())
    unique_buyers = int(customers["customer_unique_id"].nunique())

    status_counts = order_master["order_status"].value_counts().to_dict()
    status_counts = {str(k): int(v) for k, v in status_counts.items()}

    completed_orders = int(status_counts.get("delivered", 0))
    canceled_unavailable = int(status_counts.get("canceled", 0) + status_counts.get("unavailable", 0))
    in_progress_orders = int(total_orders - completed_orders - canceled_unavailable)

    product_revenue_total = float(items["price"].sum())
    freight_value_total = float(items["freight_value"].sum())
    gross_gmv_total = product_revenue_total + freight_value_total
    checkout_payment_total = float(payments["payment_value"].sum())
    orders_with_items = int(order_master["item_count"].notna().sum())

    aov_gross = safe_div(gross_gmv_total, orders_with_items)
    aov_product = safe_div(product_revenue_total, orders_with_items)
    freight_share_pct = safe_div(freight_value_total, gross_gmv_total, 100.0)

    # Buyer repeat rate (using customer_unique_id across all valid/non-canceled orders or all orders)
    buyer_order_counts = order_master.groupby("customer_unique_id")["order_id"].nunique()
    repeat_buyers = int((buyer_order_counts >= 2).sum())
    repeat_buyer_rate_pct = safe_div(repeat_buyers, unique_buyers, 100.0)

    # Monthly trajectory
    order_master.loc[:, "purchase_month"] = order_master["order_purchase_timestamp"].dt.to_period("M").astype(str)
    monthly = (
        order_master.groupby("purchase_month", as_index=False)
        .agg(
            orders=("order_id", "count"),
            completed_orders=("order_status", lambda s: int((s == "delivered").sum())),
            unique_buyers=("customer_unique_id", "nunique"),
            product_revenue=("product_revenue", "sum"),
            freight_value=("freight_value", "sum"),
            gmv=("gross_order_value", "sum"),
            payment_value=("payment_value_total", "sum"),
            avg_review_score=("review_score", "mean"),
        )
        .sort_values("purchase_month")
    )
    monthly.loc[:, "product_revenue"] = monthly["product_revenue"].fillna(0.0).round(2)
    monthly.loc[:, "freight_value"] = monthly["freight_value"].fillna(0.0).round(2)
    monthly.loc[:, "gmv"] = monthly["gmv"].fillna(0.0).round(2)
    monthly.loc[:, "payment_value"] = monthly["payment_value"].fillna(0.0).round(2)
    monthly.loc[:, "avg_review_score"] = monthly["avg_review_score"].round(3)
    # Mark partial/edge months
    partial_months = {"2016-09", "2016-10", "2016-12", "2018-09", "2018-10"}
    monthly.loc[:, "is_partial"] = monthly["purchase_month"].isin(partial_months)

    # Like-for-like YoY: Jan-Aug 2018 vs Jan-Aug 2017
    m17 = monthly.loc[monthly["purchase_month"].between("2017-01", "2017-08")]
    m18 = monthly.loc[monthly["purchase_month"].between("2018-01", "2018-08")]
    gmv_2017_jan_aug = float(m17["gmv"].sum())
    gmv_2018_jan_aug = float(m18["gmv"].sum())
    orders_2017_jan_aug = int(m17["orders"].sum())
    orders_2018_jan_aug = int(m18["orders"].sum())
    yoy_gmv_growth_pct = safe_div(gmv_2018_jan_aug - gmv_2017_jan_aug, gmv_2017_jan_aug, 100.0)
    yoy_orders_growth_pct = safe_div(orders_2018_jan_aug - orders_2017_jan_aug, orders_2017_jan_aug, 100.0)

    # ── 2. Delivery-Delay vs. Customer Satisfaction ───────────────────────────
    delivered = order_master.loc[
        (order_master["order_status"] == "delivered")
        & order_master["order_delivered_customer_date"].notna()
        & order_master["order_estimated_delivery_date"].notna()
        & order_master["order_purchase_timestamp"].notna()
    ].copy()

    delivered.loc[:, "delivery_days"] = (
        delivered["order_delivered_customer_date"] - delivered["order_purchase_timestamp"]
    ).dt.total_seconds() / 86400.0
    delivered.loc[:, "diff_days"] = (
        delivered["order_delivered_customer_date"] - delivered["order_estimated_delivery_date"]
    ).dt.total_seconds() / 86400.0

    # Bucket definitions
    def _delay_bucket(d: float) -> str:
        if d < -0.5:
            return "Early"
        if d <= 0.5:
            return "On Time"
        if d <= 3.0:
            return "1–3 Days Late"
        if d <= 7.0:
            return "4–7 Days Late"
        if d <= 14.0:
            return "8–14 Days Late"
        return "15+ Days Late"

    bucket_order = [
        "Early",
        "On Time",
        "1–3 Days Late",
        "4–7 Days Late",
        "8–14 Days Late",
        "15+ Days Late",
    ]
    delivered.loc[:, "delay_bucket"] = delivered["diff_days"].map(_delay_bucket)
    delivered.loc[:, "is_late"] = delivered["diff_days"] > 0.5
    delivered.loc[:, "is_low_review"] = delivered["review_score_latest"].isin([1, 2])
    delivered.loc[:, "has_review"] = delivered["review_score_latest"].notna()

    on_time_rate_pct = safe_div(int((~delivered["is_late"]).sum()), len(delivered), 100.0)
    avg_delivery_days = float(delivered["delivery_days"].mean())
    median_delivery_days = float(delivered["delivery_days"].median())

    delay_rows = []
    for b in bucket_order:
        sub = delivered.loc[delivered["delay_bucket"] == b]
        rev_sub = sub.loc[sub["has_review"]]
        delay_rows.append({
            "delay_bucket": b,
            "orders": int(len(sub)),
            "share_pct": round(safe_div(len(sub), len(delivered), 100.0) or 0.0, 2),
            "avg_review_score": round(float(rev_sub["review_score_latest"].mean()), 2) if len(rev_sub) else None,
            "pct_1_2_star": round(safe_div(int(rev_sub["is_low_review"].sum()), len(rev_sub), 100.0) or 0.0, 2) if len(rev_sub) else None,
            "avg_delivery_days": round(float(sub["delivery_days"].mean()), 1) if len(sub) else None,
        })
    delay_df = pd.DataFrame(delay_rows)

    # Regional delivery performance
    reg_df = (
        delivered.groupby("macro_region", as_index=False)
        .agg(
            orders=("order_id", "count"),
            late_orders=("is_late", "sum"),
            avg_delivery_days=("delivery_days", "mean"),
            avg_review_score=("review_score_latest", "mean"),
            product_revenue=("product_revenue", "sum"),
            freight_value=("freight_value", "sum"),
        )
    )
    reg_df.loc[:, "late_rate_pct"] = (reg_df["late_orders"] / reg_df["orders"] * 100.0).round(2)
    reg_df.loc[:, "freight_to_price_pct"] = (reg_df["freight_value"] / reg_df["product_revenue"].replace(0, np.nan) * 100.0).round(2)
    reg_df.loc[:, "avg_delivery_days"] = reg_df["avg_delivery_days"].round(1)
    reg_df.loc[:, "avg_review_score"] = reg_df["avg_review_score"].round(2)
    reg_df = reg_df.sort_values("late_rate_pct", ascending=False)

    # State delivery performance
    state_df = (
        delivered.groupby(["customer_state", "macro_region"], as_index=False)
        .agg(
            orders=("order_id", "count"),
            late_orders=("is_late", "sum"),
            avg_delivery_days=("delivery_days", "mean"),
            avg_review_score=("review_score_latest", "mean"),
            product_revenue=("product_revenue", "sum"),
            freight_value=("freight_value", "sum"),
        )
    )
    state_df.loc[:, "late_rate_pct"] = (state_df["late_orders"] / state_df["orders"] * 100.0).round(2)
    state_df.loc[:, "freight_to_price_pct"] = (state_df["freight_value"] / state_df["product_revenue"].replace(0, np.nan) * 100.0).round(2)
    state_df.loc[:, "avg_delivery_days"] = state_df["avg_delivery_days"].round(1)
    state_df.loc[:, "avg_review_score"] = state_df["avg_review_score"].round(2)
    state_df = state_df.sort_values("late_rate_pct", ascending=False)

    # ── 3. Monthly Cohort Retention (M+0 to M+11) ─────────────────────────────
    valid_orders = order_master.loc[
        ~order_master["order_status"].isin(["canceled", "unavailable"])
    ].copy()
    valid_orders.loc[:, "order_period"] = valid_orders["order_purchase_timestamp"].dt.to_period("M")
    first_purchase = (
        valid_orders.groupby("customer_unique_id")["order_period"]
        .min()
        .rename("cohort_period")
    )
    valid_orders = valid_orders.merge(first_purchase, on="customer_unique_id", how="left")
    valid_orders.loc[:, "cohort_index"] = (
        (valid_orders["order_period"].dt.year - valid_orders["cohort_period"].dt.year) * 12
        + (valid_orders["order_period"].dt.month - valid_orders["cohort_period"].dt.month)
    )
    valid_orders.loc[:, "cohort_month"] = valid_orders["cohort_period"].astype(str)

    cohort_counts = (
        valid_orders.loc[valid_orders["cohort_index"].between(0, 11)]
        .groupby(["cohort_month", "cohort_index"])["customer_unique_id"]
        .nunique()
        .reset_index(name="active_buyers")
    )
    cohort_sizes = (
        cohort_counts.loc[cohort_counts["cohort_index"] == 0, ["cohort_month", "active_buyers"]]
        .rename(columns={"active_buyers": "cohort_size"})
    )
    cohort_counts = cohort_counts.merge(cohort_sizes, on="cohort_month", how="left")
    cohort_counts.loc[:, "retention_pct"] = (
        cohort_counts["active_buyers"] / cohort_counts["cohort_size"] * 100.0
    ).round(2)

    # Build clean matrix for the main active cohorts (2017-01 to 2018-08)
    display_cohorts = sorted([
        c for c in cohort_sizes["cohort_month"].unique()
        if "2017-01" <= c <= "2018-08"
    ])
    cohort_matrix = []
    for cm in display_cohorts:
        c_size = int(cohort_sizes.loc[cohort_sizes["cohort_month"] == cm, "cohort_size"].iloc[0])
        sub = cohort_counts.loc[cohort_counts["cohort_month"] == cm]
        rates: list[float | None] = []
        counts: list[int | None] = []
        for idx in range(12):
            row = sub.loc[sub["cohort_index"] == idx]
            if len(row):
                rates.append(float(row["retention_pct"].iloc[0]))
                counts.append(int(row["active_buyers"].iloc[0]))
            else:
                rates.append(None)
                counts.append(None)
        cohort_matrix.append({
            "cohort_month": cm,
            "cohort_size": c_size,
            "retention_pct": rates,
            "active_buyers": counts,
        })

    # ── 4. RFM Customer Segmentation ──────────────────────────────────────────
    snapshot_date = order_master["order_purchase_timestamp"].max()
    rfm = (
        valid_orders.groupby("customer_unique_id", as_index=False)
        .agg(
            last_purchase=("order_purchase_timestamp", "max"),
            frequency=("order_id", "nunique"),
            monetary=("gross_order_value", "sum"),
        )
    )
    rfm.loc[:, "monetary"] = rfm["monetary"].fillna(0.0)
    rfm.loc[:, "recency_days"] = (snapshot_date - rfm["last_purchase"]).dt.days
    monetary_p75 = float(rfm["monetary"].quantile(0.75))

    def _segment(row: pd.Series) -> str:
        rec = row["recency_days"]
        freq = row["frequency"]
        mon = row["monetary"]
        if freq >= 2 and rec <= 180 and mon >= monetary_p75:
            return "Champions"
        if freq >= 2:
            return "Loyal / Repeat"
        if rec <= 90:
            return "Recent First-Time"
        if rec > 180 and mon >= monetary_p75:
            return "At-Risk High-Value"
        return "Hibernating / Lost"

    rfm.loc[:, "segment"] = rfm.apply(_segment, axis=1)
    seg_order = ["Champions", "Loyal / Repeat", "Recent First-Time", "At-Risk High-Value", "Hibernating / Lost"]
    total_rfm_buyers = len(rfm)
    total_rfm_rev = float(rfm["monetary"].sum())

    rfm_rows = []
    for seg in seg_order:
        sub = rfm.loc[rfm["segment"] == seg]
        rev = float(sub["monetary"].sum())
        rfm_rows.append({
            "segment": seg,
            "customers": int(len(sub)),
            "customer_share_pct": round(safe_div(len(sub), total_rfm_buyers, 100.0) or 0.0, 2),
            "revenue": round(rev, 2),
            "revenue_share_pct": round(safe_div(rev, total_rfm_rev, 100.0) or 0.0, 2),
            "avg_recency_days": round(float(sub["recency_days"].mean()), 1) if len(sub) else None,
            "avg_frequency": round(float(sub["frequency"].mean()), 2) if len(sub) else None,
            "avg_monetary": round(float(sub["monetary"].mean()), 2) if len(sub) else None,
        })
    rfm_df = pd.DataFrame(rfm_rows)

    # ── 5. Category, Freight & Payment Economics ──────────────────────────────
    items_enriched = (
        items
        .merge(products[["product_id", "category_en"]], on="product_id", how="left")
        .merge(reviews_agg[["order_id", "review_score_latest"]], on="order_id", how="left")
    )
    items_enriched.loc[:, "category_en"] = items_enriched["category_en"].fillna("uncategorized")
    items_enriched.loc[:, "gross_value"] = items_enriched["price"] + items_enriched["freight_value"]

    cat_df = (
        items_enriched.groupby("category_en", as_index=False)
        .agg(
            orders=("order_id", "nunique"),
            items_sold=("order_item_id", "count"),
            product_revenue=("price", "sum"),
            freight_value=("freight_value", "sum"),
            gmv=("gross_value", "sum"),
            avg_review_score=("review_score_latest", "mean"),
        )
    )
    cat_df.loc[:, "aov"] = (cat_df["gmv"] / cat_df["orders"].replace(0, np.nan)).round(2)
    cat_df.loc[:, "freight_to_price_pct"] = (cat_df["freight_value"] / cat_df["product_revenue"].replace(0, np.nan) * 100.0).round(2)
    cat_df.loc[:, "avg_review_score"] = cat_df["avg_review_score"].round(2)
    cat_df = cat_df.sort_values("gmv", ascending=False).head(15).reset_index(drop=True)
    cat_df.loc[:, "product_revenue"] = cat_df["product_revenue"].round(2)
    cat_df.loc[:, "freight_value"] = cat_df["freight_value"].round(2)
    cat_df.loc[:, "gmv"] = cat_df["gmv"].round(2)

    # Payment method mix
    pay_method = (
        payments.groupby("payment_type", as_index=False)
        .agg(
            transactions=("order_id", "count"),
            orders=("order_id", "nunique"),
            total_value=("payment_value", "sum"),
            avg_value=("payment_value", "mean"),
        )
        .sort_values("total_value", ascending=False)
    )
    total_pay_val = float(pay_method["total_value"].sum())
    pay_method.loc[:, "share_pct"] = (pay_method["total_value"] / total_pay_val * 100.0).round(2)
    pay_method.loc[:, "total_value"] = pay_method["total_value"].round(2)
    pay_method.loc[:, "avg_value"] = pay_method["avg_value"].round(2)

    # Installment distribution (credit card orders)
    cc_pay = payments.loc[payments["payment_type"] == "credit_card"].copy()
    def _inst_bucket(n: int) -> str:
        if n <= 1:
            return "1x (Single)"
        if n <= 6:
            return "2–6x"
        if n <= 12:
            return "7–12x"
        return "13+x"
    inst_order = ["1x (Single)", "2–6x", "7–12x", "13+x"]
    cc_pay.loc[:, "installment_bucket"] = cc_pay["payment_installments"].map(_inst_bucket)
    inst_rows = []
    for b in inst_order:
        sub = cc_pay.loc[cc_pay["installment_bucket"] == b]
        inst_rows.append({
            "installment_bucket": b,
            "transactions": int(len(sub)),
            "share_pct": round(safe_div(len(sub), len(cc_pay), 100.0) or 0.0, 2),
            "avg_order_value": round(float(sub["payment_value"].mean()), 2) if len(sub) else 0.0,
            "total_value": round(float(sub["payment_value"].sum()), 2),
        })

    # ── 6. Seller Concentration & SLA Risk ────────────────────────────────────
    items_seller = (
        items
        .merge(delivered[["order_id", "is_late", "review_score_latest"]], on="order_id", how="left")
    )
    seller_stats = (
        items_seller.groupby("seller_id", as_index=False)
        .agg(
            orders=("order_id", "nunique"),
            items_sold=("order_item_id", "count"),
            revenue=("price", "sum"),
            freight=("freight_value", "sum"),
            late_orders=("is_late", "sum"),
            delivered_orders=("is_late", lambda s: int(s.notna().sum())),
            avg_review_score=("review_score_latest", "mean"),
        )
        .sort_values("revenue", ascending=False)
        .reset_index(drop=True)
    )
    total_sellers = len(seller_stats)
    total_seller_rev = float(seller_stats["revenue"].sum())
    top10_n = max(1, int(math.ceil(total_sellers * 0.10)))
    top20_n = max(1, int(math.ceil(total_sellers * 0.20)))
    top10_share_pct = round(safe_div(float(seller_stats.head(top10_n)["revenue"].sum()), total_seller_rev, 100.0) or 0.0, 2)
    top20_share_pct = round(safe_div(float(seller_stats.head(top20_n)["revenue"].sum()), total_seller_rev, 100.0) or 0.0, 2)

    # Lorenz curve (20 decile/5% buckets)
    seller_sorted = seller_stats.sort_values("revenue", ascending=True).reset_index(drop=True)
    seller_sorted.loc[:, "cum_rev_pct"] = seller_sorted["revenue"].cumsum() / total_seller_rev * 100.0
    lorenz_points = [{"seller_pct": 0.0, "revenue_pct": 0.0}]
    for p in range(5, 101, 5):
        idx = min(total_sellers - 1, int(round(total_sellers * p / 100.0)) - 1)
        lorenz_points.append({
            "seller_pct": float(p),
            "revenue_pct": round(float(seller_sorted.loc[idx, "cum_rev_pct"]), 2),
        })

    # Active sellers with >= 30 orders for scatter plot (cap to top 200 by orders for compact JSON)
    active_sellers = seller_stats.loc[seller_stats["orders"] >= 30].copy()
    active_sellers.loc[:, "late_rate_pct"] = (
        pd.to_numeric(active_sellers["late_orders"], errors="coerce")
        / pd.to_numeric(active_sellers["delivered_orders"], errors="coerce").replace(0, np.nan)
        * 100.0
    ).round(2)
    active_sellers.loc[:, "avg_review_score"] = active_sellers["avg_review_score"].round(2)
    active_sellers.loc[:, "revenue"] = active_sellers["revenue"].round(2)
    active_sellers_export = active_sellers.sort_values("orders", ascending=False).head(200)[
        ["seller_id", "orders", "revenue", "late_rate_pct", "avg_review_score"]
    ]
    active_sellers_export.loc[:, "seller_short"] = active_sellers_export["seller_id"].str[:8]

    # ── Export compact CSVs ───────────────────────────────────────────────────
    monthly.to_csv(OUT_DIR / "monthly_metrics.csv", index=False)
    delay_df.to_csv(OUT_DIR / "delivery_delay_buckets.csv", index=False)
    reg_df.to_csv(OUT_DIR / "regional_delivery_performance.csv", index=False)
    state_df.to_csv(OUT_DIR / "state_delivery_performance.csv", index=False)
    cohort_counts.to_csv(OUT_DIR / "cohort_retention.csv", index=False)
    rfm_df.to_csv(OUT_DIR / "rfm_segments.csv", index=False)
    cat_df.to_csv(OUT_DIR / "category_economics.csv", index=False)
    pay_method.to_csv(OUT_DIR / "payment_economics.csv", index=False)
    active_sellers_export.to_csv(OUT_DIR / "seller_sla_summary.csv", index=False)

    # ── Build & verify summary_metrics.json ───────────────────────────────────
    summary = {
        "meta": {
            "project": "Olist Brazilian E-Commerce Analytics",
            "date_range": f"{order_master['order_purchase_timestamp'].min().strftime('%Y-%m-%d')} to {order_master['order_purchase_timestamp'].max().strftime('%Y-%m-%d')}",
            "snapshot_date": snapshot_date.strftime("%Y-%m-%d"),
            "license": "CC BY-NC-SA 4.0",
            "source": "Kaggle olistbr/brazilian-ecommerce",
        },
        "hygiene": {
            "raw_counts": raw_counts,
            "unique_customer_ids": unique_customer_ids,
            "unique_buyers": unique_buyers,
            "orphaned_orders": orphaned_orders,
            "orphaned_by_status": orphaned_by_status,
            "orders_with_multiple_payments": pay_orders_multi,
            "duplicate_review_rows_collapsed": review_dupes_dropped,
        },
        "kpis": {
            "total_orders": total_orders,
            "completed_orders": completed_orders,
            "in_progress_orders": in_progress_orders,
            "canceled_unavailable_orders": canceled_unavailable,
            "status_breakdown": status_counts,
            "unique_buyers": unique_buyers,
            "repeat_buyers": repeat_buyers,
            "repeat_buyer_rate_pct": round(repeat_buyer_rate_pct or 0.0, 2),
            "product_revenue": round(product_revenue_total, 2),
            "freight_value": round(freight_value_total, 2),
            "gross_gmv": round(gross_gmv_total, 2),
            "checkout_payment_total": round(checkout_payment_total, 2),
            "freight_share_pct": round(freight_share_pct or 0.0, 2),
            "aov_gross": round(aov_gross or 0.0, 2),
            "aov_product": round(aov_product or 0.0, 2),
            "on_time_rate_pct": round(on_time_rate_pct or 0.0, 2),
            "avg_delivery_days": round(avg_delivery_days, 1),
            "median_delivery_days": round(median_delivery_days, 1),
            "yoy_gmv_2017_jan_aug": round(gmv_2017_jan_aug, 2),
            "yoy_gmv_2018_jan_aug": round(gmv_2018_jan_aug, 2),
            "yoy_gmv_growth_pct": round(yoy_gmv_growth_pct or 0.0, 1),
            "yoy_orders_2017_jan_aug": orders_2017_jan_aug,
            "yoy_orders_2018_jan_aug": orders_2018_jan_aug,
            "yoy_orders_growth_pct": round(yoy_orders_growth_pct or 0.0, 1),
        },
        "monthly": monthly.to_dict(orient="records"),
        "delivery_buckets": delay_rows,
        "regions": reg_df.to_dict(orient="records"),
        "states": state_df.to_dict(orient="records"),
        "cohorts": cohort_matrix,
        "rfm": rfm_rows,
        "categories": cat_df.to_dict(orient="records"),
        "payment_methods": pay_method.to_dict(orient="records"),
        "installments": inst_rows,
        "sellers": {
            "total_sellers": total_sellers,
            "active_30_plus_count": int(len(active_sellers)),
            "top_10_pct_count": top10_n,
            "top_10_pct_revenue_share": top10_share_pct,
            "top_20_pct_count": top20_n,
            "top_20_pct_revenue_share": top20_share_pct,
            "lorenz": lorenz_points,
            "scatter": active_sellers_export[
                ["seller_short", "orders", "revenue", "late_rate_pct", "avg_review_score"]
            ].to_dict(orient="records"),
        },
    }

    summary_clean = sanitize_for_json(summary)
    json_path = OUT_DIR / "summary_metrics.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(summary_clean, f, ensure_ascii=False, allow_nan=False, separators=(",", ":"))

    # Round-trip verification
    with open(json_path, "r", encoding="utf-8") as f:
        _ = json.loads(f.read())
    print(f"Exported and round-trip verified {json_path} ({json_path.stat().st_size / 1024:.1f} KB)")

    # ── Load cleaned tables into local SQLite DB (gitignored) ─────────────────
    if DB_PATH.exists():
        DB_PATH.unlink()
    conn = sqlite3.connect(DB_PATH)
    orders_sql = orders.copy()
    for col in date_cols:
        orders_sql[col] = orders_sql[col].dt.strftime("%Y-%m-%d %H:%M:%S")
    reviews_sql = reviews_sorted.copy()
    reviews_sql["review_creation_date"] = reviews_sql["review_creation_date"].dt.strftime("%Y-%m-%d %H:%M:%S")

    orders_sql.to_sql("orders", conn, index=False)
    items.to_sql("order_items", conn, index=False)
    payments.to_sql("order_payments", conn, index=False)
    reviews_sql.to_sql("order_reviews", conn, index=False)
    customers[["customer_id", "customer_unique_id", "customer_zip_code_prefix", "customer_city_clean", "customer_state", "macro_region"]].to_sql("customers", conn, index=False)
    products[["product_id", "product_category_name", "category_en", "product_weight_g"]].to_sql("products", conn, index=False)
    sellers[["seller_id", "seller_city_clean", "seller_state", "macro_region"]].to_sql("sellers", conn, index=False)
    conn.close()
    print(f"Populated local SQLite DB at {DB_PATH}")

    # Log key headline numbers for quick cross-check
    k = summary_clean["kpis"]
    print("\n--- KEY VERIFIED METRICS ---")
    print(f"Total orders: {k['total_orders']:,} (delivered: {k['completed_orders']:,}, canceled/unavail: {k['canceled_unavailable_orders']:,})")
    print(f"Unique buyers: {k['unique_buyers']:,} | Repeat rate: {k['repeat_buyer_rate_pct']}% ({k['repeat_buyers']:,} buyers)")
    print(f"Product rev: R$ {k['product_revenue']:,.2f} | Freight: R$ {k['freight_value']:,.2f} ({k['freight_share_pct']}%) | Gross GMV: R$ {k['gross_gmv']:,.2f}")
    print(f"Checkout payment total: R$ {k['checkout_payment_total']:,.2f} | AOV (gross): R$ {k['aov_gross']:,.2f}")
    print(f"On-time rate: {k['on_time_rate_pct']}% | Avg delivery: {k['avg_delivery_days']} days")
    print(f"Like-for-like Jan-Aug YoY GMV growth: {k['yoy_gmv_growth_pct']}% | Orders growth: {k['yoy_orders_growth_pct']}%")
    print(f"Seller Pareto: Top 10% = {top10_share_pct}% | Top 20% = {top20_share_pct}%")


if __name__ == "__main__":
    main()

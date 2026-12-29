-- =============================================================================
-- Olist Brazilian E-Commerce Analytics — Production SQL (SQLite-compatible)
-- Covers all 6 business questions with CTEs, window functions, and safe division.
-- Grain discipline:
--   - orders = denominator for fulfillment/status KPIs
--   - customer_unique_id = buyer identity (never customer_id)
--   - order_payments & order_reviews aggregated to order_id before joins
-- =============================================================================

-- 1. Executive KPIs & Revenue Reconciliation
WITH items_by_order AS (
    SELECT
        order_id,
        COUNT(*) AS item_count,
        SUM(price) AS product_revenue,
        SUM(freight_value) AS freight_value,
        SUM(price + freight_value) AS gross_order_value
    FROM order_items
    GROUP BY order_id
),
payments_by_order AS (
    SELECT
        order_id,
        SUM(payment_value) AS payment_value_total,
        COUNT(*) AS payment_rows
    FROM order_payments
    GROUP BY order_id
),
buyer_orders AS (
    SELECT
        c.customer_unique_id,
        COUNT(DISTINCT o.order_id) AS order_count
    FROM orders o
    JOIN customers c ON o.customer_id = c.customer_id
    GROUP BY c.customer_unique_id
)
SELECT
    COUNT(DISTINCT o.order_id) AS total_orders,
    SUM(CASE WHEN o.order_status = 'delivered' THEN 1 ELSE 0 END) AS completed_orders,
    SUM(CASE WHEN o.order_status IN ('canceled', 'unavailable') THEN 1 ELSE 0 END) AS canceled_unavailable_orders,
    COUNT(DISTINCT c.customer_unique_id) AS unique_buyers,
    ROUND(100.0 * (SELECT COUNT(*) FROM buyer_orders WHERE order_count >= 2)
        / NULLIF(COUNT(DISTINCT c.customer_unique_id), 0), 2) AS repeat_buyer_rate_pct,
    ROUND(SUM(COALESCE(i.product_revenue, 0)), 2) AS product_revenue,
    ROUND(SUM(COALESCE(i.freight_value, 0)), 2) AS freight_value,
    ROUND(SUM(COALESCE(i.gross_order_value, 0)), 2) AS gross_gmv,
    ROUND(100.0 * SUM(COALESCE(i.freight_value, 0))
        / NULLIF(SUM(COALESCE(i.gross_order_value, 0)), 0), 2) AS freight_share_pct,
    ROUND(SUM(COALESCE(p.payment_value_total, 0)), 2) AS checkout_payment_total,
    ROUND(SUM(COALESCE(i.gross_order_value, 0))
        / NULLIF(COUNT(i.order_id), 0), 2) AS aov_gross
FROM orders o
LEFT JOIN customers c ON o.customer_id = c.customer_id
LEFT JOIN items_by_order i ON o.order_id = i.order_id
LEFT JOIN payments_by_order p ON o.order_id = p.order_id;


-- 2. Delivery-Delay vs. Customer Satisfaction (Core Operations Story)
WITH latest_reviews AS (
    SELECT
        order_id,
        review_score,
        ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY review_creation_date DESC) AS rn
    FROM order_reviews
),
delivered_orders AS (
    SELECT
        o.order_id,
        julianday(o.order_delivered_customer_date) - julianday(o.order_purchase_timestamp) AS delivery_days,
        julianday(o.order_delivered_customer_date) - julianday(o.order_estimated_delivery_date) AS diff_days,
        r.review_score
    FROM orders o
    LEFT JOIN latest_reviews r ON o.order_id = r.order_id AND r.rn = 1
    WHERE o.order_status = 'delivered'
      AND o.order_delivered_customer_date IS NOT NULL
      AND o.order_estimated_delivery_date IS NOT NULL
),
bucketed AS (
    SELECT
        CASE
            WHEN diff_days < -0.5 THEN 'Early'
            WHEN diff_days <= 0.5 THEN 'On Time'
            WHEN diff_days <= 3.0 THEN '1–3 Days Late'
            WHEN diff_days <= 7.0 THEN '4–7 Days Late'
            WHEN diff_days <= 14.0 THEN '8–14 Days Late'
            ELSE '15+ Days Late'
        END AS delay_bucket,
        delivery_days,
        review_score
    FROM delivered_orders
)
SELECT
    delay_bucket,
    COUNT(*) AS orders,
    ROUND(100.0 * COUNT(*) / NULLIF(SUM(COUNT(*)) OVER (), 0), 2) AS share_pct,
    ROUND(AVG(review_score), 2) AS avg_review_score,
    ROUND(100.0 * SUM(CASE WHEN review_score IN (1, 2) THEN 1 ELSE 0 END)
        / NULLIF(COUNT(review_score), 0), 2) AS pct_1_2_star,
    ROUND(AVG(delivery_days), 1) AS avg_delivery_days
FROM bucketed
GROUP BY delay_bucket
ORDER BY
    CASE delay_bucket
        WHEN 'Early' THEN 1
        WHEN 'On Time' THEN 2
        WHEN '1–3 Days Late' THEN 3
        WHEN '4–7 Days Late' THEN 4
        WHEN '8–14 Days Late' THEN 5
        ELSE 6
    END;


-- 3. Monthly Cohort Retention (M+0 through M+11 across customer_unique_id)
WITH valid_orders AS (
    SELECT
        c.customer_unique_id,
        strftime('%Y-%m', o.order_purchase_timestamp) AS order_month,
        CAST(strftime('%Y', o.order_purchase_timestamp) AS INTEGER) * 12
            + CAST(strftime('%m', o.order_purchase_timestamp) AS INTEGER) AS order_month_num
    FROM orders o
    JOIN customers c ON o.customer_id = c.customer_id
    WHERE o.order_status NOT IN ('canceled', 'unavailable')
),
first_purchase AS (
    SELECT
        customer_unique_id,
        MIN(order_month) AS cohort_month,
        MIN(order_month_num) AS cohort_month_num
    FROM valid_orders
    GROUP BY customer_unique_id
),
cohort_activity AS (
    SELECT
        fp.cohort_month,
        (vo.order_month_num - fp.cohort_month_num) AS cohort_index,
        COUNT(DISTINCT vo.customer_unique_id) AS active_buyers
    FROM valid_orders vo
    JOIN first_purchase fp ON vo.customer_unique_id = fp.customer_unique_id
    WHERE (vo.order_month_num - fp.cohort_month_num) BETWEEN 0 AND 11
    GROUP BY fp.cohort_month, cohort_index
),
cohort_sizes AS (
    SELECT cohort_month, active_buyers AS cohort_size
    FROM cohort_activity
    WHERE cohort_index = 0
)
SELECT
    ca.cohort_month,
    cs.cohort_size,
    ca.cohort_index,
    ca.active_buyers,
    ROUND(100.0 * ca.active_buyers / NULLIF(cs.cohort_size, 0), 2) AS retention_pct
FROM cohort_activity ca
JOIN cohort_sizes cs ON ca.cohort_month = cs.cohort_month
WHERE ca.cohort_month BETWEEN '2017-01' AND '2018-08'
ORDER BY ca.cohort_month, ca.cohort_index
LIMIT 24;


-- 4. RFM Customer Segmentation (Recency, Frequency, Monetary)
WITH snapshot AS (
    SELECT MAX(order_purchase_timestamp) AS max_ts FROM orders
),
order_gmv AS (
    SELECT order_id, SUM(price + freight_value) AS gmv
    FROM order_items
    GROUP BY order_id
),
rfm_base AS (
    SELECT
        c.customer_unique_id,
        CAST(julianday((SELECT max_ts FROM snapshot)) - julianday(MAX(o.order_purchase_timestamp)) AS INTEGER) AS recency_days,
        COUNT(DISTINCT o.order_id) AS frequency,
        SUM(COALESCE(og.gmv, 0)) AS monetary
    FROM orders o
    JOIN customers c ON o.customer_id = c.customer_id
    LEFT JOIN order_gmv og ON o.order_id = og.order_id
    WHERE o.order_status NOT IN ('canceled', 'unavailable')
    GROUP BY c.customer_unique_id
),
rfm_scored AS (
    SELECT
        *,
        NTILE(4) OVER (ORDER BY monetary ASC) AS m_quartile
    FROM rfm_base
),
segmented AS (
    SELECT
        CASE
            WHEN frequency >= 2 AND recency_days <= 180 AND m_quartile = 4 THEN 'Champions'
            WHEN frequency >= 2 THEN 'Loyal / Repeat'
            WHEN recency_days <= 90 THEN 'Recent First-Time'
            WHEN recency_days > 180 AND m_quartile = 4 THEN 'At-Risk High-Value'
            ELSE 'Hibernating / Lost'
        END AS segment,
        recency_days,
        frequency,
        monetary
    FROM rfm_scored
)
SELECT
    segment,
    COUNT(*) AS customers,
    ROUND(100.0 * COUNT(*) / NULLIF(SUM(COUNT(*)) OVER (), 0), 2) AS customer_share_pct,
    ROUND(SUM(monetary), 2) AS revenue,
    ROUND(100.0 * SUM(monetary) / NULLIF(SUM(SUM(monetary)) OVER (), 0), 2) AS revenue_share_pct
FROM segmented
GROUP BY segment
ORDER BY revenue DESC;


-- 5. Top 15 Product Categories by Gross Revenue & Freight Ratio
WITH latest_reviews AS (
    SELECT
        order_id,
        review_score,
        ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY review_creation_date DESC) AS rn
    FROM order_reviews
)
SELECT
    COALESCE(p.category_en, 'uncategorized') AS category_en,
    COUNT(DISTINCT oi.order_id) AS orders,
    ROUND(SUM(oi.price), 2) AS product_revenue,
    ROUND(SUM(oi.freight_value), 2) AS freight_value,
    ROUND(SUM(oi.price + oi.freight_value), 2) AS gmv,
    ROUND(100.0 * SUM(oi.freight_value) / NULLIF(SUM(oi.price), 0), 2) AS freight_to_price_pct,
    ROUND(AVG(r.review_score), 2) AS avg_review_score
FROM order_items oi
LEFT JOIN products p ON oi.product_id = p.product_id
LEFT JOIN latest_reviews r ON oi.order_id = r.order_id AND r.rn = 1
GROUP BY COALESCE(p.category_en, 'uncategorized')
ORDER BY gmv DESC
LIMIT 15;


-- 6. Seller Concentration (Pareto Top 10% & 20% Share)
WITH seller_rev AS (
    SELECT
        seller_id,
        SUM(price) AS revenue
    FROM order_items
    GROUP BY seller_id
),
ranked AS (
    SELECT
        seller_id,
        revenue,
        ROW_NUMBER() OVER (ORDER BY revenue DESC) AS rev_rank,
        COUNT(*) OVER () AS total_sellers,
        SUM(revenue) OVER () AS total_revenue
    FROM seller_rev
)
SELECT
    total_sellers,
    ROUND(100.0 * SUM(CASE WHEN rev_rank <= CAST(total_sellers * 0.10 + 0.9999 AS INTEGER) THEN revenue ELSE 0 END)
        / NULLIF(MAX(total_revenue), 0), 2) AS top_10_pct_revenue_share,
    ROUND(100.0 * SUM(CASE WHEN rev_rank <= CAST(total_sellers * 0.20 + 0.9999 AS INTEGER) THEN revenue ELSE 0 END)
        / NULLIF(MAX(total_revenue), 0), 2) AS top_20_pct_revenue_share
FROM ranked;

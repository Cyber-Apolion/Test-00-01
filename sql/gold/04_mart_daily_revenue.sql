-- Gold mart: revenue by day, country and product category.
-- revenue_cents is the exact authoritative total and reconciles to silver with
-- integer equality. revenue is a presentation convenience (cents / 100).
DROP TABLE IF EXISTS gold_mart_daily_revenue;

CREATE TABLE gold_mart_daily_revenue AS
SELECT
    f.order_date,
    c.country,
    p.category,
    COUNT(*)                        AS order_lines,
    SUM(f.quantity)                 AS units,
    SUM(f.line_amount_cents)        AS revenue_cents,
    SUM(f.line_amount_cents) / 100.0 AS revenue
FROM gold_fct_orders AS f
INNER JOIN gold_dim_customer AS c ON c.customer_sk = f.customer_sk
INNER JOIN gold_dim_product  AS p ON p.product_sk  = f.product_sk
GROUP BY f.order_date, c.country, p.category;

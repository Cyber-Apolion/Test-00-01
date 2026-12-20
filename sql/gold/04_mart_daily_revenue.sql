-- Gold mart: revenue by day, country and product category.
-- Revenue is not rounded here so that totals reconcile exactly to silver;
-- rounding belongs in the presentation layer.
DROP TABLE IF EXISTS gold_mart_daily_revenue;

CREATE TABLE gold_mart_daily_revenue AS
SELECT
    f.order_date,
    c.country,
    p.category,
    COUNT(*)        AS order_lines,
    SUM(f.quantity) AS units,
    SUM(f.line_amount) AS revenue
FROM gold_fct_orders AS f
INNER JOIN gold_dim_customer AS c ON c.customer_sk = f.customer_sk
INNER JOIN gold_dim_product  AS p ON p.product_sk  = f.product_sk
GROUP BY f.order_date, c.country, p.category;

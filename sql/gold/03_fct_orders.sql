-- Gold fact: one row per accepted order line, keyed to the dimensions by surrogate
-- key. INNER JOINs are intentional: silver guarantees referential integrity, and the
-- quality layer verifies that no fact row is lost. Amounts are integer cents.
DROP TABLE IF EXISTS gold_fct_orders;

CREATE TABLE gold_fct_orders AS
SELECT
    o.order_id,
    dc.customer_sk,
    dp.product_sk,
    o.order_date,
    o.quantity,
    o.unit_price_cents,
    o.line_amount_cents
FROM silver_orders AS o
INNER JOIN gold_dim_customer AS dc ON dc.customer_id = o.customer_id
INNER JOIN gold_dim_product  AS dp ON dp.product_id  = o.product_id;

CREATE UNIQUE INDEX ix_gold_fct_orders_id ON gold_fct_orders (order_id);
CREATE INDEX ix_gold_fct_orders_date ON gold_fct_orders (order_date);

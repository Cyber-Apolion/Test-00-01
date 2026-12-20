-- Gold dimension: customer.
-- The surrogate key is assigned by natural-key order, so reruns on the same input
-- produce identical keys (see the known limitation in docs/ARCHITECTURE.md).
DROP TABLE IF EXISTS gold_dim_customer;

CREATE TABLE gold_dim_customer AS
SELECT
    ROW_NUMBER() OVER (ORDER BY customer_id) AS customer_sk,
    customer_id,
    name       AS customer_name,
    email,
    country,
    signup_date
FROM silver_customers;

CREATE UNIQUE INDEX ix_gold_dim_customer_sk ON gold_dim_customer (customer_sk);
CREATE UNIQUE INDEX ix_gold_dim_customer_id ON gold_dim_customer (customer_id);

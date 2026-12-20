-- Gold dimension: customer. Surrogate key is assigned deterministically
-- (ordered by natural key) so reruns produce identical keys.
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

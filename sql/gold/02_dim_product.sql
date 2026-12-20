-- Gold dimension: product. Prices stay in integer cents (ADR-015).
DROP TABLE IF EXISTS gold_dim_product;

CREATE TABLE gold_dim_product AS
SELECT
    ROW_NUMBER() OVER (ORDER BY product_id) AS product_sk,
    product_id,
    product_name,
    category,
    list_price_cents
FROM silver_products;

CREATE UNIQUE INDEX ix_gold_dim_product_sk ON gold_dim_product (product_sk);
CREATE UNIQUE INDEX ix_gold_dim_product_id ON gold_dim_product (product_id);

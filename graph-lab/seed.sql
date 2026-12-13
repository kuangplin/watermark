-- Snapshot on Saturday 12 Dec 2026. Fiscal weeks run Sunday to Saturday.
CREATE TABLE calendar AS
SELECT DATE '2026-11-22' + i::INT AS fiscal_date,
       48 + i // 7 AS fiscal_week, strftime(fiscal_date,'%a') AS weekday
FROM range(14) t(i);

CREATE TABLE targets(category, prior_net, latest_net) AS
VALUES ('Footwear',160,146), ('Apparel',140,128), ('Accessories',100,87);

CREATE TABLE fact_sales AS
SELECT row_number() OVER (ORDER BY fiscal_date, category, channel, n) AS line_id,
       fiscal_date, category, channel,
       CASE WHEN n%2=0 THEN 'East' ELSE 'West' END AS region,
       CASE WHEN n%4<2 THEN 'Standard' ELSE 'Express' END AS shipping,
       CASE WHEN n=1000 THEN 'CANCELLED' ELSE 'COMPLETED' END AS status,
       CASE WHEN channel='Store' THEN 90 + fiscal_week-48
            WHEN fiscal_week=48 THEN prior_net ELSE latest_net END + 15 AS gross,
       CASE WHEN fiscal_week=48 THEN 10 ELSE 9 END AS discount,
       CASE WHEN fiscal_week=48 THEN 5 ELSE 6 END AS refunded
FROM targets CROSS JOIN (VALUES ('Online'),('Store')) c(channel)
CROSS JOIN range(1001) s(n)
JOIN calendar ON n%7=date_diff('day',DATE '2026-11-22',fiscal_date)%7;

CREATE TABLE customers AS VALUES (101,'Alice'),(102,'Sam');
ALTER TABLE customers RENAME COLUMN col0 TO customer_id;
ALTER TABLE customers RENAME COLUMN col1 TO full_name;

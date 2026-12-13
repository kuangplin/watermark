-- Extend the department-store receipts. Keep the six sale lines intact for comparison.
INSERT INTO events VALUES ('E3','Winter Edit','2026-12-01','2026-12-06');
INSERT INTO promotions VALUES ('C','Member weekend');
INSERT INTO campaigns VALUES ('F4','C','E3');

-- IDs are strings and dates are ISO strings so the same records survive a snapshot.
CREATE TABLE fiscal_days AS
SELECT strftime(d, '%Y-%m-%d') AS day_id, CASE WHEN d < DATE '2026-11-30' THEN 'W1' ELSE 'W2' END AS week_id,
       1 AS is_closed
FROM generate_series(DATE '2026-11-23', DATE '2026-12-06', INTERVAL 1 DAY) AS t(d);

CREATE TABLE regions AS SELECT * FROM (VALUES
    ('NE','Northeast'), ('W','West')
) t(region_id,region_name);
CREATE TABLE territories AS SELECT * FROM (VALUES
    ('H1','S1','NE','2025-01-01','2030-01-01'), ('H2','S2','W','2025-01-01','2030-01-01')
) t(territory_id,store_id,region_id,valid_from,valid_to);
CREATE TABLE departments AS SELECT * FROM (VALUES
    ('D1','Fashion'), ('D2','Cosmetics'), ('D3','Living')
) t(department_id,department_name);
CREATE TABLE brands AS SELECT * FROM (VALUES
    ('B1','Arbor'), ('B2','Dawn'), ('B3','Wren')
) t(brand_id,brand_name);
CREATE TABLE assortment AS SELECT * FROM (VALUES
    ('A1','P1','B1','D1','2025-01-01','2030-01-01'),
    ('A2','P2','B2','D2','2025-01-01','2030-01-01'),
    ('A3','P3','B3','D1','2025-01-01','2026-11-30'),
    ('A4','P3','B3','D3','2026-11-30','2030-01-01')
) t(assignment_id,product_id,brand_id,department_id,valid_from,valid_to);
CREATE TABLE costs AS SELECT * FROM (VALUES
    ('K1','P1',50,'2025-01-01','2026-11-30'), ('K2','P1',54,'2026-11-30','2030-01-01'),
    ('K3','P2',30,'2025-01-01','2030-01-01'), ('K4','P3',60,'2025-01-01','2030-01-01')
) t(cost_id,product_id,unit_cost,valid_from,valid_to);
CREATE TABLE membership AS SELECT * FROM (VALUES
    ('M1','C1','Silver','2025-01-01','2026-11-30'), ('M2','C1','Gold','2026-11-30','2030-01-01'),
    ('M3','C2','Silver','2025-01-01','2030-01-01'), ('M4','C3','Guest','2025-01-01','2030-01-01')
) t(membership_id,customer_id,tier_at_sale,valid_from,valid_to);
CREATE TABLE identities AS SELECT * FROM (VALUES
    ('V1','C1'), ('V2','C2'), ('V3','C3'), ('V4','C1')
) t(visitor_id,customer_id);
CREATE TABLE segments AS SELECT * FROM (VALUES
    ('C1','Returning','2025-03-14'), ('C2','New','2026-11-28'), ('C3','New','2026-12-04')
) t(customer_id,segment_name,first_order);
CREATE TABLE fulfillment AS SELECT * FROM (VALUES
    ('T1','Online','Ship'), ('T2','Store','Carry'), ('T3','Online','Pickup'), ('T4','Store','Carry')
) t(receipt_id,channel,delivery_method);
CREATE TABLE payments AS SELECT * FROM (VALUES
    ('Y1','T1','Card',250), ('Y2','T2','Cash',150), ('Y3','T3','Card',100),
    ('Y4','T4','Gift card',50), ('Y5','T4','Card',180)
) t(payment_id,receipt_id,tender,paid);
CREATE TABLE return_desks AS SELECT * FROM (VALUES
    ('R1','S2','Store'), ('R2','S2','Store'), ('R3','S1','Mail')
) t(refund_id,store_id,return_channel);

-- A single sale line may be shared by two events. Integer weights sum to 100 per line.
CREATE TABLE allocations AS SELECT * FROM (VALUES
    ('X1','L1','F1',100), ('X2','L2','F1',100), ('X3','L3','F1',100),
    ('X4','L4','F2',65), ('X5','L4','F4',35), ('X6','L5','F3',50),
    ('X7','L5','F4',50), ('X8','L6','F2',100)
) t(allocation_id,line_id,campaign_id,weight_pct);
CREATE TABLE budgets AS SELECT * FROM (VALUES
    ('E1',30), ('E2',40), ('E3',15)
) t(event_id,media_spend);
CREATE TABLE visits AS SELECT * FROM (VALUES
    ('J1','V1','2026-11-24','Phone',1), ('J2','V2','2026-11-25','Desktop',0),
    ('J3','V3','2026-11-29','Phone',0), ('J4','V4','2026-12-01','Desktop',1),
    ('J5','V1','2026-12-03','Phone',0), ('J6','V2','2026-12-04','Phone',0),
    ('J7','V3','2026-12-06','Desktop',0)
) t(visit_id,visitor_id,visited,device,converted);
CREATE TABLE carts AS SELECT * FROM (VALUES
    ('Z1','J1',3), ('Z2','J2',1), ('Z3','J4',1), ('Z4','J5',1), ('Z5','J7',2)
) t(cart_id,visit_id,items_added);
CREATE TABLE stock AS SELECT * FROM (VALUES
    ('N1','P1','S1','2026-11-29',12), ('N2','P2','S1','2026-11-29',4),
    ('N3','P3','S2','2026-11-29',9), ('N4','P2','S2','2026-11-29',2),
    ('N5','P1','S1','2026-12-06',16), ('N6','P2','S1','2026-12-06',4),
    ('N7','P3','S2','2026-12-06',8), ('N8','P2','S2','2026-12-06',0)
) t(snapshot_id,product_id,store_id,snapshot_day,on_hand);
CREATE TABLE movements AS SELECT * FROM (VALUES
    ('U1','P1','S1','2026-12-01',-1), ('U2','P1','S1','2026-12-03',5),
    ('U3','P3','S2','2026-12-04',-1), ('U4','P2','S2','2026-12-04',-2)
) t(movement_id,product_id,store_id,moved,quantity);

-- Three analysts agree on a label but they each wrote a different report.
CREATE VIEW sales_dashboard AS
SELECT r.sold, p.line_id, p.gross, p.discount, 0 AS refund, p.gross AS reported
FROM purchases p JOIN receipts r USING (receipt_id);
CREATE VIEW merchandising_dashboard AS
SELECT sold, line_id, gross, discount, refund, gross - discount AS reported
FROM sales_dashboard;
CREATE VIEW marketing_dashboard AS
SELECT r.sold, p.line_id, p.gross, p.discount, COALESCE(f.amount,0) AS refund,
       p.gross - p.discount - COALESCE(f.amount,0) AS reported
FROM purchases p JOIN receipts r USING (receipt_id) LEFT JOIN refunds f USING (line_id);

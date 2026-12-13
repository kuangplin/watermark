create table customers as select * from (values ('C1','Gold'),('C2','Silver'),('C3','Guest')) t(customer_id,tier);
create table products as select * from (values ('P1','Shoes'),('P2','Beauty'),('P3','Home')) t(product_id,category);
create table stores as select * from (values ('S1','Herald Square'),('S2','Union Square')) t(store_id,store_name);
create table events as select * from (values ('E1','Holiday Preview','2026-11-23','2026-11-29'),('E2','Friends and Family','2026-11-30','2026-12-06')) t(event_id,event_name,starts,ends);
create table promotions as select * from (values ('A','Card offer'),('B','Gift offer')) t(promo_id,promo_name);
create table campaigns as select * from (values ('F1','A','E1'),('F2','A','E2'),('F3','B','E2')) t(campaign_id,promo_id,event_id);
create table receipts as select * from (values ('T1','C1','S1','2026-11-24'),('T2','C2','S2','2026-11-28'),('T3','C1','S1','2026-12-01'),('T4','C3','S2','2026-12-04')) t(receipt_id,customer_id,store_id,sold);
create table purchases as select * from (values ('L1','T1','P1','F1',2,200,20),('L2','T1','P2','F1',1,80,10),('L3','T2','P3','F1',1,150,0),('L4','T3','P1','F2',1,120,20),('L5','T4','P2','F3',2,160,20),('L6','T4','P3','F2',1,100,10)) t(line_id,receipt_id,product_id,campaign_id,units,gross,discount);
create table refunds as select * from (values ('R1','L1','2026-12-02',40),('R2','L5','2026-12-05',10),('R3','L5','2026-12-06',15)) t(refund_id,line_id,posted,amount);

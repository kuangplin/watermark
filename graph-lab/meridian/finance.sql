-- This hand-authored journal lives in a separate database. No import from the sales pipeline.
-- It supplies an independently specified oracle for the fixture, not audited company records.
CREATE TABLE journal(entry_id VARCHAR PRIMARY KEY, line_id VARCHAR, sold VARCHAR, posted VARCHAR,
                     channel VARCHAR, category VARCHAR, entry_type VARCHAR, dollars INTEGER);
INSERT INTO journal VALUES
('01','L1','2026-11-24','2026-11-24','Online','Shoes','Charge',180),
('02','L2','2026-11-24','2026-11-24','Online','Beauty','Charge',70),
('03','L3','2026-11-28','2026-11-28','Store','Home','Charge',150),
('04','L4','2026-12-01','2026-12-01','Online','Shoes','Charge',100),
('05','L5','2026-12-04','2026-12-04','Store','Beauty','Charge',140),
('06','L6','2026-12-04','2026-12-04','Store','Home','Charge',90),
('07','L1','2026-11-24','2026-12-02','Online','Shoes','Refund',-40),
('08','L5','2026-12-04','2026-12-05','Store','Beauty','Refund',-10),
('09','L5','2026-12-04','2026-12-06','Store','Beauty','Refund',-15);
CREATE VIEW finance_dashboard AS
SELECT sold, line_id, sum(dollars) AS reported FROM journal GROUP BY sold, line_id;

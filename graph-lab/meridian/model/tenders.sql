-- Transaction T4 has two tenders. Count payments here, never join them to ungrouped lines.
SELECT p.payment_id, p.receipt_id, p.tender, p.paid, d.week_id, f.channel
FROM refined_payments p
JOIN refined_receipts r ON p.receipt_id = r.receipt_id
JOIN refined_fiscal_days d ON r.sold = d.day_id
JOIN refined_fulfillment f ON p.receipt_id = f.receipt_id

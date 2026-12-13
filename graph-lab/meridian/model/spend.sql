-- Roll sales up to event grain before joining the single budget for that event.
SELECT b.event_id, a.event_name, sum(a.allocated) AS response, b.media_spend
FROM refined_budgets b JOIN model_attribution a ON b.event_id = a.event_id
GROUP BY b.event_id, a.event_name, b.media_spend

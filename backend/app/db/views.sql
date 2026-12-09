-- Views for monitoring and dashboards. Applied by alembic revision 0002
-- (loaded by app/db/repo.py as VIEWS_SQL).
--
-- is_complete = the week has all its days (n_days = 7, or 6 for weeks that contain
-- 25 December because Favorita stores are closed that day).
CREATE VIEW prediction_vs_actual AS
SELECT p.run_id, r.model_version, p.store_nbr, p.family, p.target_week,
       p.prediction, p.naive_prediction, p.lower, p.upper, w.sales AS actual
FROM predictions p
JOIN forecast_runs r ON r.run_id = p.run_id
JOIN weekly_sales w ON w.store_nbr = p.store_nbr AND w.family = p.family
                   AND w.week_end = p.target_week AND w.is_complete;

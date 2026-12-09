# Rajabov Davlat — Data Analysis and Feature Engineering

**Responsibility:** explore, clean and prepare the dataset for demand forecasting.

## 1. The data

Kaggle *Store Sales – Time Series Forecasting* (Corporación Favorita, Ecuador), 2013-01-01 .. 2017-08-15.

| File | Content |
|---|---|
| `train.csv` | Daily sales and number of items on promotion per store × product family |
| `stores.csv` | 54 stores: city, state, type, cluster |
| `holidays_events.csv` | National, regional and local holidays, events, transferred days, work days |
| `oil.csv` | Daily oil price (Ecuador's economy depends on oil) |
| `transactions.csv` | Daily number of receipts per store |

54 stores × 33 families = **1,782 time series**.

## 2. Exploratory data analysis

Done in `Model_Comparison.ipynb` (section 2) and `INHA_AI_project.ipynb`.

| Finding | What we did with it |
|---|---|
| Many zero-sales days; some series never sell or start late (new stores) | Rows before a series' first sale are excluded from training and scoring; `series_age` feature |
| Strong weekday pattern (weekend peaks) | Forecast **weekly** totals: the weekday pattern disappears, the model only learns week-to-week dynamics |
| Yearly seasonality (December peak, January drop) | `sales_lag_52`, `week_of_year`, `month` |
| Paydays (15th and last day of the month) lift sales | Payday count per week (comparison notebook) |
| Promotions start around 2014; lift differs a lot by family | Planned promotions of the target week are a feature (known in advance) |
| Holidays are national, regional or local; some are transferred | Holidays matched to each store's city / state; transferred days ignored |
| Oil price follows the long-term sales level | Oil features, always lagged |
| Transactions correlate strongly with sales, but are known only after the week | Never used for the same week (leakage) — only lagged, in the comparison notebook |
| Stores are closed on 25 December | The Christmas week legitimately has 6 days |
| April 2016 earthquake gives abnormal weeks | Flag (`quake`) in the comparison notebook |

## 3. Weekly aggregation and cleaning

`backend/app/core/features.py` — `aggregate_daily`, `complete_grid`, `weekly_from_daily`:

- A week ends on **Sunday**. Daily rows are summed to weekly `sales` and `onpromotion`.
- `n_days` counts the days that really had data. A week is **complete** only if every expected day is present
  (`expected_days` knows that the Christmas week has 6 days). Incomplete weeks are not used as training targets.
- Every series gets every week (a complete grid), so lags are always "N weeks back", never "N rows back".
- Weeks before a store first sold anything are removed (`store_open_weeks`).

## 4. Features

**One place for feature logic:** `backend/app/core/features.py`. Training, the API and the simulator all call it,
so training and serving cannot compute features differently.

Each row is the week being predicted (*t*). Everything built from sales is shifted by at least the horizon
H = 1 week, so only information known at the end of week *t−1* is used.

| Group | Features |
|---|---|
| Identity (categorical) | `store_nbr`, `family` |
| Promotions | `onpromotion` of the target week (planned in advance) |
| Sales lags | `sales_lag_1, 2, 3, 4, 8, 13, 26, 52` (log scale) |
| Rolling means | `sales_roll4/13/26/52_mean` |
| Holidays | holiday / event / additional / work-day counts in the target week and neighbouring weeks, local and regional holidays matched to the store's city and state |
| Oil | weekly mean, last, min, max, std, change, % change, 4- and 8-week rolling means, trend — all lagged by H |
| Calendar | `week_of_year`, `month` |
| Series age | weeks since the store first sold anything |

### Changes vs. the original notebook (leakage fixes)

1. Holiday "neighbour weeks" come from the calendar, not from shifting rows: the next week's row does not exist
   at forecast time.
2. `series_age` is a date difference, not a row counter, so it does not depend on where the data window starts.
3. **Transactions were removed as a feature:** the notebook merged the *same* week's transactions, which are
   unknown at forecast time (leakage), and its inner join silently dropped rows.
4. Oil is forward-filled only from past values, never back-filled from the future.

## 5. Feature store

`backend/app/core/build_features.py` writes the weekly table `weekly_sales` and the model input table
`feature_store` (versioned by `FEATURE_VERSION`). It is rebuilt by `make features` and refreshed automatically
for the affected weeks whenever new sales arrive.

## 6. Proof that the features are correct

`backend/tests/test_features.py`:

- results match the original notebook (`test_matches_notebook`);
- features built from a 60-week history window equal the ones in the full training table
  (`test_parity_history_window_vs_training_table`): serving = training;
- changing the target week's sales does not change any feature (`test_no_leakage_target_week_sales`);
- oil is never back-filled from the future; incomplete and Christmas weeks are handled.

## 7. Extended features (comparison notebook)

`Model_Comparison.ipynb` adds richer features used in the model comparison: store metadata (type, city, state,
cluster), promotion changes and store promotion share, lagged store and family totals, lagged transactions,
payday counts, sin/cos week of year, momentum and trend ratios, zero-sales share, and an earthquake flag.

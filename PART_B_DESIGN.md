# Part B design note

## Estimate cooling when a reading is unreliable

Build a daily dataset of verified meter deltas, billing adjustments, installation and replacement dates, apartment size and type, building, and local weather. Keep missing reads separate from verified zero usage. Start with each unit’s recent clean readings and comparable units in the same building. Backtest a weather-aware regression against that baseline by hiding known reads in chronological validation windows. Compare bias and error by building, unit type, and length of outage. Hold the bill when history is sparse, the estimate falls outside tested conditions, or the uncertainty is too wide.

Save the input snapshot, excluded readings and reasons, comparable-unit criteria, baseline, predicted kWh range, tariff version, model version, reviewer decision, and the original bill. Give residents a plain-English explanation that shows the affected dates, measured and estimated kWh, tariff, and how to dispute the estimate. Keep neighbouring units anonymous. Billing staff approve the estimate and any later correction. When a trusted reading returns, reconcile the cumulative usage across the affected dates, remove overlap with prior estimates, and retain an audit trail of the adjustment or credit.

Ask billing which estimates it is allowed to issue, which errors trigger a hold, what residents can see, and how corrections cross billing periods.

## Report monthly building efficiency

Collect time-aligned supply and return temperatures, calibrated water flow, delivered cooling, plant chiller and pump electricity, weather, occupancy or load proxies, valve signals, and maintenance history. Summarize how often low temperature difference coincides with meaningful flow and comparable cooling demand. Use valve trends and field checks to distinguish stuck valves, bypasses, sensor errors, and plant conditions. Use AI to draft findings and recommended checks from those measurements. Give the plant operator a chance to validate feasibility.

Estimate savings from a weather- and load-adjusted electricity baseline. Compare similar periods before and after a known intervention and apply the electricity tariff to the estimated plant kWh change. Show the range and whether the result is forecast or measured. Allocate shared plant savings only if metering and an agreed allocation method support it. With meter temperatures alone, report the efficiency signal and proposed checks.

Ask the plant operator which equipment is submetered, what temperature difference is expected at different loads, and whose electricity bill would change after a fix.

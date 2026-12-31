# Relative job priority

Compare scores only within one scheduler and job class. A score cannot
predict a start. Check partition tiers, resource fit and recent starts.

Run `probe` for the proposed account, queue and request. After submission,
add `--job-id ID` and read that job's fields. Put the inputs in a private
JSON file outside Git. Use the earliest `checked_at` of the observations.
Run `python3 <plugin-root>/scripts/job_submit.py priority --snapshot FILE`.
The command works offline. Missing or unsupported inputs, future times
and readings older than five minutes give `score: unknown`.

This example uses synthetic values. Replace them with fresh readings.
Use seconds for `walltime` and `eligible_time`. For an actual job, set
`mode` to `actual` and add `"job_id": "123"`.

```json
{
  "checked_at": "2026-12-31T12:00:00+00:00", "mode": "estimate",
  "system": "cardinal", "queue": "gpu", "account": "example",
  "request": {"nodes": 1, "walltime": 3600, "gpus": 1},
  "fields": {
    "priority_type": "priority/multifactor", "site": 10, "nice": 2,
    "weighted": {"age": 0, "assoc": 100, "fairshare": 0,
                 "jobsize": 3, "partition": 4, "qos": 5, "tres/gpu": 7}
  }
}
```

## Cardinal and Ascend

Check `PriorityType` in `scontrol show config`. Read `sprio -w` for weights
and `sprio -l -j ID` for weighted components. Include all six factors
and each configured resource as `tres/NAME`. Enter zero only when known.
For normalized factors, replace `weighted` with two maps that have the
same keys, `weights` and `normalized` (0 to 1). The command adds `site`
and subtracts `nice`. Keep estimates separate from observed jobs.

## Polaris

Check the routed queue and project balance. Read `qstat -Bf`, `qstat -Qf`
and, after submission, `qstat -f ID`. Use accrued eligible time. Some jobs
do not accrue it. The PBS `Priority` field alone cannot give the score.

Set `system` to `polaris`. Replace `fields` with the exact `job_sort_formula`,
`base_score`, `score_boost`, `eligible_time`, and the three switches
`enable_wfp`, `enable_backfill`, `enable_fifo` (0 or 1). Include each
enabled term's current numeric inputs.

- WFP uses `wfp_factor`, `wfp_eligible_time_exp`, `wfp_req_walltime_exp`,
  `wfp_system_ratio_factor`, `project_priority` and `total_cpus`.
  Set `request.nodes` to `nodect`.
- Backfill uses `backfill_max` and `backfill_factor`.
- FIFO uses `fifo_factor`.

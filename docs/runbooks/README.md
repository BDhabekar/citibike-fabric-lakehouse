# Runbooks

Step-by-step procedures for things that are done by hand.

| Runbook | Written by | Covers |
|---|---|---|
| `eventstream.md` | T046 | building, starting and stopping `es_station_status` in dev and prod (the one item Git and the deployment pipeline cannot carry, ADR-007) |
| `alert-rule.md` | T067 | building `act_citibike_alerts` and its rules by hand outside dev (ADR-016): `pl_daily_failed` now, T050's rush-hour rule later |
| `release.md` | T078 | everything a release needs beyond the deployment pipeline: seed upload, `pl_post_deploy`, the shortcut, the Eventstream, schedules, access moves |

# 0039. Confirm decay from SATCAT before stopping GP polls

- **Status:** Proposed
- **Date:** 2026-12-21
- **Deciders:** Howard Isaacson

## Context

Issue #118. The two-hour CelesTrak GP job still requests NORAD 28485 (Swift). CelesTrak has returned HTTP 404 for `gp-28485` since at least 2026-11-09. Ingest logs that as an error and tries again on the next interval. CelesTrak's [usage policy](https://celestrak.org/usage-policy.php) asks machine clients to stop querying after a non-200 and to report the result. A lone 404 can also be a catalog gap, so the issue asks for confirmation before the object is treated as decayed.

The daily SATCAT job already lands `records.php?CATNR=<id>&FORMAT=json`. It does not open Postgres. On 2026-12-21 the Swift row listed `OPS_STATUS_CODE` `D`, `DECAY_DATE` `2026-11-04`, `LAUNCH_DATE` `2004-11-20`, and `ORBIT_TYPE` `IMP`. CelesTrak's [status page](https://celestrak.org/satcat/status.php) defines `D` as Decayed/Deorbited. The [format page](https://celestrak.org/satcat/satcat-format.php) defines `IMP` as Impact and `DECAY_DATE` as an ISO date.

`GET /api/v1/satellite-decay` already means kilometers per day of two-body perigee. A new decay-event table or route cannot reuse that name.

Public pages may show CelesTrak facts. Space-Track data and analysis stay private ([ADR 0035](0035-what-may-be-shown-publicly.md), issues #105 and #106).

## Options considered

### A. Stop the GP poll on the first 404

- Pros: the 404s stop immediately.
- Cons: a transient catalog miss would drop a live object. The issue forbids treating a lone 404 as decay.

### B. Confirm from SATCAT, then skip the GP GET

- Pros: `DECAY_DATE` plus status `D` is the catalog's own decay record. History in `satellite_gp` and the raw files stay. A 404 without that confirmation stays an error and the next interval still tries.
- Cons: until the next successful SATCAT upsert, a decayed object can still 404. The first GP run after deploy can race the first SATCAT run.

### C. Hard-code Swift as skipped

- Pros: one constant.
- Cons: the next decay would need another code change. Detection would not be a pipeline.

## Decision

We will use **option B**.

- Table `satellite_status` holds one row per tracked catalog number: SATCAT fields, `confirmed_at`, lifetime, scenario note, and drag note. It is not a hypertable.
- Decay is confirmed only when SATCAT `DECAY_DATE` is a date **and** `OPS_STATUS_CODE` is `D`. Either field alone is not enough.
- The SATCAT job still lands the raw JSON, then upserts `satellite_status`. The first confirmation sets `confirmed_at` and is logged at INFO as a lifecycle event.
- The GP job reads confirmed ids and skips those GETs. It logs the skip at INFO. A 404 for an unconfirmed id stays an error.
- Historical `satellite_gp` rows and raw files are kept. SATCAT continues daily, including for decayed objects. Space-Track `gp_history`, when credentials exist, may still fetch a decayed object because that request is history.
- `GET /api/v1/satellite-status` returns the CelesTrak-derived status rows. The km/day route keeps the name `satellite-decay`.
- Lifetime is decay date minus launch date, in days, once both dates exist. The scenario note cites public sources and states what is unknown. A drag number is stored only when the inputs support it; otherwise `drag_status` is `unavailable` and the note says why.

## Consequences

- Easier: a confirmed decay stops the 404 loop without deleting history. The public page can say Swift has re-entered, using CelesTrak and NASA, without Space-Track.
- Harder: a new decayed object needs a cited scenario write-up. Until that exists, the row stores `unclassified` and says the classification is not done.
- The first GP poll after this change can still 404 Swift if SATCAT has not upserted yet. The next SATCAT success closes that gap.
- ADR 0004 is unchanged: raw files still land before the database write.

## How to explain this in an interview

"A 404 from CelesTrak is not proof a satellite decayed. I wait until SATCAT has both a decay date and status D, write that confirmation to `satellite_status`, and then skip the GP download. The old element sets stay in the database. The public API reads the CelesTrak status row; Space-Track stays off that route."

## Learn more

- [CelesTrak SATCAT Operational Status](https://celestrak.org/satcat/status.php) (checked 2026-12-21)
- [CelesTrak SATCAT Format](https://celestrak.org/satcat/satcat-format.php) (checked 2026-12-21)
- [CelesTrak usage policy](https://celestrak.org/usage-policy.php)
- [PostgreSQL INSERT ON CONFLICT](https://www.postgresql.org/docs/current/sql-insert.html)

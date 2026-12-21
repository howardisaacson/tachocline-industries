# Swift decay: first worked example for issue #118

Checked 2026-12-21. This note is the lifetime, scenario, and drag write-up for NORAD 28485. The pipeline is [ADR 0039](../decisions/0039-confirm-decay-from-satcat-before-stopping-gp-polls.md) (Proposed).

## Catalog facts

Live CelesTrak SATCAT, `https://celestrak.org/satcat/records.php?CATNR=28485&FORMAT=json`, returned HTTP 200 on 2026-12-21:

| Field | Value |
|---|---|
| OBJECT_NAME | SWIFT |
| OBJECT_ID | 2004-047A |
| NORAD_CAT_ID | 28485 |
| OPS_STATUS_CODE | `D` |
| LAUNCH_DATE | 2004-11-20 |
| DECAY_DATE | 2026-11-04 |
| ORBIT_TYPE | `IMP` |
| Last PERIGEE / APOGEE | 181 km / 186 km |

CelesTrak defines `D` as Decayed/Deorbited ([status.php](https://celestrak.org/satcat/status.php), checked 2026-12-21). `IMP` is Impact ([satcat-format.php](https://celestrak.org/satcat/satcat-format.php), checked 2026-12-21). Decay is confirmed only when both the date and status `D` are present. A GP HTTP 404 alone is not confirmation.

## Lifetime

NASA's Swift mission page lists launch as Nov. 20, 2004 ([science.nasa.gov/mission/swift](https://science.nasa.gov/mission/swift/), checked 2026-12-21). That matches SATCAT `LAUNCH_DATE`. From 2004-11-20 to 2026-11-04 is **8019 days**. NASA's re-entry note says the observatory re-entered almost 22 years after launch.

## Decay scenario

Classification: **uncontrolled atmospheric re-entry after the end of operations**.

How that was determined:

- [NASA, 2026-10-23](https://science.nasa.gov/blogs/swift/2026/10/23/nasas-swift-mission-ends-ahead-of-re-entry/): operations concluded; recent solar activity increased drag; a servicing mission ended in August without a boost; the team later commanded the spacecraft to end operations and prepare for re-entry.
- [NASA, updated 2026-11-04](https://science.nasa.gov/blogs/swift/2026/11/02/nasas-swift-observatory-to-re-enter-atmosphere/): the U.S. Space Force confirmed re-entry at 7:39 a.m. EST over North Sumatra. NASA expected most of the spacecraft to burn up; some components may have survived.
- SATCAT `ORBIT_TYPE` `IMP` is the catalog's Impact label, not a separate TI reconstruction of the trajectory.

What remains unknown: no cited source describes a commanded deorbit burn. Surviving fragments and the ballistic coefficient in the last days are not measured here. KeepTrack was not used; its reuse terms were not checked for this note.

## Drag estimate

**Unavailable.** Reasons:

- This repo does not store mass or a drag area.
- The two-hour CelesTrak poll stored only the epochs collected while the stack was running, not a lifetime element history.
- NRLMSISE-00 and JB2008 are not in the stack.
- Space-Track `gp_history`, if loaded, is private ([ADR 0035](../decisions/0035-what-may-be-shown-publicly.md)) and is not used for a public drag number.

This is research context, not a re-entry forecast.

## What ingest does now

After SATCAT upserts this confirmation, the GP job skips `gp-28485` and logs that skip at INFO. Historical `satellite_gp` rows and raw files stay. SATCAT still runs daily for 28485. `GET /api/v1/satellite-status` returns the row. `GET /api/v1/satellite-decay` remains the km/day perigee rate.

# 0043. Refresh the six SUVI stills every day at 5am Pacific

- **Status:** Proposed
- **Date:** 2026-12-21
- **Deciders:** Howard Isaacson

## Context

The home-page section "The Sun at six wavelengths" shows six GOES-19 SUVI composite PNGs. Those files were saved once, from 2026-11-09 00:36–00:40 UTC, and baked into the web image. Issue #137 asks for a daily update at 5am Pacific time. Past images are not required.

Checked 2026-12-21, `https://services.swpc.noaa.gov/images/animations/suvi/primary/{094,131,171,195,284,304}/` lists Level 2 files named `or_suvi-l2-ci*_g19_s*_e*_v1-0-2.png`, plus `latest.png`. The newest `latest.png` is not the same four-minute window on every channel. On that check, 094 ended at 20:00 UTC and 304 ended at 20:32 UTC. The page still needs one shared timestamp.

[ADR 0004](0004-python-scheduled-pollers-with-raw-landing-zone.md) already runs pollers in the ingest container with APScheduler 3.x. [ADR 0008](0008-modular-monolith-before-microservices.md) keeps that as one process. The pictures are static files served by nginx, not rows in Postgres.

## Options considered

### A. Keep the saved 2026-11-09 set

- Pros: no new job, no volume.
- Cons: the pictures stay months old. Howard asked for a daily update.

### B. Hotlink NOAA `latest.png` from the browser

- Pros: always the newest file on NOAA.
- Cons: the six channels can disagree on time. Every visit hits NOAA. A failed image is a broken picture on our page.

### C. Daily ingest job, one shared timestamp, overwrite the current set

- Pros: one download a day, six matching frames, nginx still serves local files. A failed run leaves yesterday's set in place.
- Cons: the page is up to a day behind NOAA. A named volume is a new Compose mount.

## Decision

We will use **option C**. The ingest process lists the six SWPC directories, picks the newest start time that exists in all six, downloads those files, and overwrites `/data/suvi/094.png` … `304.png` plus `metadata.json`. The job runs at 05:00 `America/Los_Angeles`, and once at startup so a fresh stack is not stuck on the seed set until the next morning. Only the current set is kept.

A Docker named volume `suvi_current` is mounted in ingest for writing and in `web` for reading. The web image still carries the 2026-11-09 seed files. On first start, if the volume has no `metadata.json`, nginx copies that seed into the volume.

The page reads `/suvi/metadata.json` and shows that start and end time. It does not call NOAA.

## Consequences

- Easier: the gallery stays current without rebuilding the web image.
- Harder: ingest and web share a volume. A missing volume, or a failed download, leaves the previous set or the seed. The pictures are not a live animation.
- No image history is stored. A later request for a time slider would be a new decision.

## How to explain this in an interview

"The six SUVI pictures used to be one saved timestamp baked into the site. A daily job in the ingest container now downloads the newest four-minute window that exists in all six NOAA directories, overwrites the current files, and nginx serves that set. The channels do not share `latest.png`, so the job matches on the filename time instead of taking each channel's newest frame."

## Learn more

- Issue [#137](https://github.com/howardisaacson/tachocline-industries/issues/137)
- [SWPC SUVI image directories](https://services.swpc.noaa.gov/images/animations/suvi/primary/)
- [APScheduler 3.x cron trigger](https://apscheduler.readthedocs.io/en/3.x/modules/triggers/cron.html)
- [Python zoneinfo](https://docs.python.org/3/library/zoneinfo.html)

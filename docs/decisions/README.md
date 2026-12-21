# Architecture Decision Records (ADRs)

## What is an ADR?
An **Architecture Decision Record** is a short markdown file that captures **one** important technical decision: what was decided, why, which alternatives were considered, and what the consequences are. The format was popularised by Michael Nygard in his 2011 post [*Documenting Architecture Decisions*](https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions).

ADRs live in the repo next to the code (`docs/decisions/`), are numbered in order, and are **never deleted**. When a decision changes, a new ADR *supersedes* the old one, so the history stays readable.

## Why teams use them
- **Memory:** six months later, nobody remembers why we chose TimescaleDB over InfluxDB. The ADR does.
- **Onboarding:** new engineers read the ADRs and understand the system's shape in an hour.
- **Better decisions:** writing down the alternatives and trade-offs forces you to actually think about them.
- **Reviewable:** ADRs go through pull requests like code, so decisions get discussed in the open.
- **For this project:** each ADR is also interview prep. If you can explain every ADR, you can defend every part of the site.

Many organisations recommend ADRs, including [Microsoft's Azure Well-Architected Framework](https://learn.microsoft.com/en-us/azure/well-architected/architect-role/architecture-decision-record) and the [Thoughtworks Technology Radar](https://www.thoughtworks.com/radar/techniques/lightweight-architecture-decision-records) (listed as "Adopt"). A community hub with many templates is at [adr.github.io](https://adr.github.io/).

## Status lifecycle

```
Proposed ──► Accepted ──► Superseded by ADR-NNNN
    │
    └──────► Rejected (kept for the record)
```

| Status | Meaning |
|---|---|
| **Proposed** | Drafted and open for discussion; not yet approved by Howard. |
| **Accepted** | Approved; the code should follow it. |
| **Superseded** | Replaced by a newer ADR (link both ways). The old file stays. |
| **Rejected** | Considered and declined. Keeping it shows the option was evaluated. |

Rules of thumb: one decision per ADR; keep it to 1–2 pages; don't edit an Accepted ADR's decision, write a new one instead (fixing typos and links is fine).

## Template
Copy this into `NNNN-short-title-with-dashes.md`:

```markdown
# NNNN. Title in imperative form (e.g., "Use PostgreSQL for storage")

- **Status:** Proposed | Accepted | Superseded by [NNNN](NNNN-....md) | Rejected
- **Date:** YYYY-MM-DD
- **Deciders:** Howard Isaacson

## Context
What problem are we solving? What constraints and forces apply (skills, time, cost, data shape)?
Facts only; no decision yet.

## Options considered
### Option A: ...
- Pros: ...
- Cons: ...
### Option B: ...
- Pros: ...
- Cons: ...

## Decision
"We will ..." Short, active voice.

## Consequences
What becomes easier? What becomes harder? What new risks or follow-up work does this create?

## How to explain this in an interview
2–3 sentences you could say out loud: the problem, the choice, the trade-off.

## Learn more
- 2–3 reputable links (official docs preferred).
```

## Index

| # | Title | Status |
|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | Accepted |
| [0002](0002-build-locally-first-with-docker-compose.md) | Build locally first with Docker Compose | Accepted |
| [0003](0003-first-data-source-noaa-swpc-real-time-solar-wind.md) | First data source: NOAA SWPC real-time solar wind | Accepted |
| [0004](0004-python-scheduled-pollers-with-raw-landing-zone.md) | Python scheduled pollers with a raw landing zone | Accepted |
| [0005](0005-postgresql-timescaledb-for-time-series-storage.md) | PostgreSQL + TimescaleDB for time-series storage | Accepted |
| [0006](0006-fastapi-for-backend-api.md) | FastAPI for the backend API | Accepted |
| [0007](0007-grafana-now-react-later-for-frontend.md) | Grafana now, React later for the frontend | Accepted |
| [0008](0008-modular-monolith-before-microservices.md) | Modular monolith before microservices | Accepted |
| [0009](0009-about-this-page-for-every-section.md) | "About this page" for every section | Accepted |
| [0010](0010-use-git-and-github-from-day-one.md) | Use git and GitHub from day one | Accepted |
| [0011](0011-cloud-deployment-target-deferred-with-criteria.md) | Cloud deployment target: defer, define criteria | Accepted |
| [0012](0012-responsive-design-mobile-and-desktop.md) | Responsive design: mobile and desktop specs | Accepted |
| [0013](0013-design-by-studying-existing-sites.md) | Design by studying existing sites | Accepted |
| [0014](0014-when-to-use-more-than-one-docker-container.md) | When to use more than one Docker container | Accepted |
| [0015](0015-where-rust-could-fit.md) | Where Rust could fit | Accepted |
| [0016](0016-data-science-workflow-as-first-class-feature.md) | Treat the data science workflow as a first-class, documented feature | Accepted |
| [0017](0017-where-ai-agents-fit.md) | Where AI agents fit in TI | Accepted |
| [0018](0018-plan-work-with-github-issues-milestones-projects.md) | Plan work with GitHub Issues, Milestones, and Projects | Accepted |
| [0019](0019-apply-sql-migrations-in-order.md) | Apply schema changes as ordered SQL files | Accepted |
| [0020](0020-radial-time-plots-for-space-weather.md) | Show space weather as radial time plots, not time-on-x line charts | Superseded by [0027](0027-eleven-year-kp-ring-with-gfz.md) |
| [0021](0021-react-vite-page-with-svg-radial-plots.md) | Serve the first public page with Vite, and draw the radial plots in SVG | Accepted |
| [0022](0022-store-gfz-kp-apart-from-swpc-estimates.md) | Store GFZ definitive Kp apart from the SWPC estimated index | Accepted |
| [0023](0023-backfill-gp-history-and-serve-perigee-rate.md) | Backfill GP history from Space-Track and serve the perigee rate | Accepted |
| [0024](0024-render-about-markdown-in-react.md) | Render About markdown in the React site with a small client router | Proposed |
| [0025](0025-brand-accent-from-logo-orange.md) | Use the logo’s dark orange as the brand accent on black | Proposed |
| [0026](0026-render-mermaid-in-doc-pages.md) | Render Mermaid diagrams client-side on doc pages | Proposed |
| [0027](0027-eleven-year-kp-ring-with-gfz.md) | Ship the 11-year radial Kp ring using GFZ history since 1932 | Proposed |
| [0028](0028-version-read-api-under-api-v1.md) | Version the read API under `/api/v1` | Proposed |
| [0029](0029-radial-cartesian-unwind-toggle.md) | Offer a radial↔Cartesian “Change Data View” unwind on each Kp plot | Proposed |
| [0030](0030-apache-2-license-with-trademark-policy.md) | License the code under Apache 2.0 and keep the name and logo out of that grant | Proposed |
| [0031](0031-build-locally-from-develop.md) | Build locally from `develop`; agents may merge there, not to `main` | Proposed |
| [0032](0032-raw-landing-manifest-for-drag-watch.md) | Record a sha256 manifest beside each Drag Watch raw file | Proposed |
| [0033](0033-time-ordered-decay-backtest.md) | Score decay forecasts only with elements from before the cutoff | Proposed |
| [0034](0034-svg-perigee-chart-on-the-public-site.md) | Draw the public perigee chart in SVG | Proposed |
| [0035](0035-what-may-be-shown-publicly.md) | Show CelesTrak orbits publicly and keep Space-Track private | Proposed |
| [0036](0036-plain-language-kp-sentences.md) | Plain-language Kp sentences from fixed rules | Proposed |
| [0037](0037-solar-rv-scalars-from-neid-and-expres.md) | Store NEID and EXPRES solar radial velocity as meters per second | Proposed |
| [0038](0038-run-on-python-3-15.md) | Run the API and pollers on Python 3.15.2 | Proposed |
| [0039](0039-confirm-decay-from-satcat-before-stopping-gp-polls.md) | Confirm decay from SATCAT before stopping GP polls | Proposed |
| [0040](0040-match-ingest-user-to-the-host.md) | Match the ingest user to the host inside one Compose file | Proposed |
| [0041](0041-hourly-solar-summary-grok-locally.md) | Write the landing-page solar summary with Grok locally, and with fixed rules otherwise | Proposed |
| [0042](0042-remove-csv-download-from-the-main-page.md) | Remove CSV download from the main page | Proposed |
| [0043](0043-daily-suvi-stills-at-5am-pacific.md) | Refresh the six SUVI stills every day at 5am Pacific | Proposed |
| [0044](0044-retry-invalid-swpc-json-once.md) | Retry an invalid SWPC JSON body once and keep the bad landing | Proposed |

Tooling (optional): [adr-tools](https://github.com/npryce/adr-tools) is a small CLI that creates numbered ADR files. Copying the template by hand works just as well.

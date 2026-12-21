# About this page: Space weather and power grids

> **Last reviewed:** 2026-12-21 · **Owner:** Howard Isaacson
>
> Written from [the About template](../about-this-page-template.md) ([ADR 0009](../decisions/0009-about-this-page-for-every-section.md)).

The public page is `/power-grids`. It renders [`docs/power-grids.md`](../power-grids.md) ([ADR 0024](../decisions/0024-render-about-markdown-in-react.md)). This file explains the page. It does not repeat the explainer.

## 1. Purpose
Answers how a solar flare relates to a power grid, for a visitor who sees Kp on the home page and wonders what that number means for electricity. The page is educational. It is not a forecast and not a damage assessment (issue #56).

## 2. What you're seeing
- **The chain:** flare (R-scale, radio) → coronal mass ejection → geomagnetic storm (G-scale, Kp) → geomagnetically induced current in long conductors.
- **G1–G5:** NOAA's power-system effect at each level, with the Kp value and the average count per 11-year cycle.
- **Québec, 13 March 1989:** one historic blackout, cited to NOAA and to Hydro-Québec. It is an example, not a model.

There is no chart and no live feed on this page. The home page already shows estimated Kp.

## 3. Data source & cadence
| Item | Value |
|---|---|
| Provider | NOAA SWPC scales and impact page; Hydro-Québec's March 1989 account |
| Endpoint | [NOAA scales](https://www.swpc.noaa.gov/noaa-scales-explanation), [electric power transmission](https://www.swpc.noaa.gov/impacts/electric-power-transmission), [Hydro-Québec](https://www.hydroquebec.com/learning/notions-de-base/tempete-mars-1989.html) |
| Format / access | Public web pages. This site does not poll them. |
| Our update cadence | When `docs/power-grids.md` changes and `web` is rebuilt |
| Processing level | Editorial summary of published descriptions. Not an observation and not a prediction. |

Checked 2026-12-21. The G-level power sentences and the "about N times per cycle" counts are the NOAA scale table. NOAA's impact page is the source for the nine-hour Canadian blackout and a transformer loss on 13 March 1989. Hydro-Québec's page is the source for 10 March, 12 March, 2:44 a.m. on 13 March, "less than a minute," and "more than nine hours."

## 4. Data flow
```mermaid
flowchart LR
  MD["docs/power-grids.md"] -->|Vite ?raw import| WEB["React /power-grids"]
  ABOUTMD["docs/about/power-grids.md"] -->|Vite ?raw import| ABOUT["React /about/power-grids"]
  WEB -->|header About link| ABOUT
```

No poller, no table, and no API route. The page is markdown rendered in the browser, the same way as `/workflow` and `/links`.

## 5. Tech used and why
| Layer | Technology | Why (one line) | Decision |
|---|---|---|---|
| Page | React, Vite, react-markdown | One markdown file is the page. No second copy in JSX. | [ADR 0024](../decisions/0024-render-about-markdown-in-react.md) |
| Layout | Existing site header and prose styles | Mobile-first breakpoints already apply. | [ADR 0012](../decisions/0012-responsive-design-mobile-and-desktop.md) |

Key code: [`web/src/PowerGridsPage.jsx`](../../web/src/PowerGridsPage.jsx), [`web/src/main.jsx`](../../web/src/main.jsx).

## 6. Known limitations
- The page does not read live Kp. A visitor who wants the current number uses the home page.
- NOAA's effect lines are possible effects, averaged over a solar cycle. They are not a probability for the storm in progress.
- The 1989 account is two public pages. This site does not re-check transformer forensics or megawatt totals that those pages do not state.
- A future "given this flare, what happens to the grid" tool would be a model. It needs its own ADR, and it would have to stay labelled as a scenario.

## 7. Interview talking points
- **30-second pitch:** Grid risk follows the G-scale, which is Kp, not the flare class. A changing magnetic field drives a slow current in long lines, and that current can saturate transformers. The page quotes NOAA's scale and one verified blackout. It does not predict damage.
- **Hardest problem:** Keeping the flare and the storm apart. X-rays arrive with the light and bother radio. The grid effect usually waits for a coronal mass ejection.
- **How I know it works:** Playwright opens `/power-grids` at 320, 375, 768, and 1280 px and checks the G5 line, the 1989 example, and the "not a forecast" line. The sentences were checked against the NOAA and Hydro-Québec pages on 2026-12-21.

## 8. Glossary
| Term | Plain-language meaning |
|---|---|
| G-scale | NOAA's geomagnetic-storm scale. G1 is Kp 5. G5 is Kp 9. |
| R-scale | NOAA's radio-blackout scale, tied to the X-ray flare. |
| GIC | Geomagnetically induced current. A slow current driven in long conductors by a changing magnetic field. |
| Kp | A global index of geomagnetic activity, from 0 to 9. |

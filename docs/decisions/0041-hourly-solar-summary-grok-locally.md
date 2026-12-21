# 0041. Write the landing-page solar summary with Grok locally, and with fixed rules otherwise

- **Status:** Proposed
- **Date:** 2026-12-21
- **Deciders:** Howard Isaacson

## Context

Issue #132 replaces the landing-page lede ("Geomagnetic activity as a clock…") with a short natural-language assessment of how active the Sun is. The text should update hourly. While the stack runs on a laptop, Grok can write that assessment. Production does not have a chosen model provider yet ([ADR 0011](0011-cloud-deployment-target-deferred-with-criteria.md)).

[ADR 0017](0017-where-ai-agents-fit.md) already says the first in-product agent is a space-weather briefing: read-only, grounded in our API, labelled, cached, and evaluated. It also says the model and provider choice gets its own ADR when that agent is built. This issue is a narrower first slice of that briefing, not the full agent in #43.

The measurements that describe solar activity here are already stored: GOES 0.1–0.8 nm X-ray flux (the flare-class channel), solar-wind speed, estimated Kp, and SWPC alerts. Kp is Earth's magnetic response, not a solar measurement, so the sentence may mention it only as that response.

## Options considered

### A. Fixed-rule sentence only

- Pros: no API key, same rows always produce the same sentence, easy to test.
- Cons: the wording stays stiff. Howard asked for natural language, and for Grok locally.

### B. Call Grok from the browser

- Pros: no API change.
- Cons: the key would sit in the page. Anyone could spend it. That breaks the secrets rule.

### C. API writes the hourly sentence; Grok only when a local key is set

- Pros: the key stays on the server. One Grok call per UTC hour, not per page view. Without a key, the same route returns a fixed-rule sentence, so production can ship the page before a provider is chosen. The browser never talks to Grok.
- Cons: two writers to explain. The in-memory cache is lost when the API container restarts, which costs one extra local call.

### D. Wait for the full #43 briefing agent

- Pros: one design for citations, evals, and spend caps.
- Cons: the landing page keeps the clock instructions in the meantime.

## Decision

We will use **option C**.

`GET /api/v1/solar-summary` reads the latest stored GOES long-channel flux, the peak of that channel in the last hour, the latest solar-wind speed, the latest estimated Kp, and SWPC alerts from the last 24 hours. It returns one paragraph, the UTC hour it belongs to, and whether Grok or the fixed rules wrote it.

Grok is used only when `XAI_API_KEY` is set. The API calls the [Responses API](https://docs.grok.com/developers/rest-api-reference/inference/responses) at `https://api.grok.com/v1/responses` with model `grok-4.7` unless `GROK_MODEL` overrides it. The prompt contains the numeric facts only. Alert text is treated as data. The reply is rejected if it is the wrong length, talks like a forecast, or contains a number that was not in those facts. A rejected reply, a timeout, or a missing key falls back to the fixed-rule sentence.

The API keeps the sentence in memory for the current UTC hour. The page asks again every five minutes and shows whatever hour the API returns. Production, and any laptop without a key, never calls Grok.

The page labels the paragraph as a summary of real-time NOAA measurements, not a forecast. When Grok wrote it, the label says the text is AI-generated.

This ADR chooses Grok for local development only. A production provider still needs its own decision.

## Consequences

- Easier: the landing page can show an hourly assessment now; production stays keyless; #43 can reuse the facts and the fallback.
- Harder: two writers; a local key in `.env`; the About page must say which writer ran; a full eval set of past hours is still #43's job. This slice tests the rules, the grounding check, and a mocked Grok call.

## How to explain this in an interview

"The landing page asks our API for one hourly paragraph about solar activity. Locally, if a Grok key is in the environment, the API sends Grok only the numbers we stored and checks that the reply did not invent a figure. If the key is missing, or the reply fails that check, a fixed-rule sentence is used instead. The browser never sees the key, and production does not call Grok until we choose a provider."

## Learn more

- Issue [#132](https://github.com/howardisaacson/tachocline-industries/issues/132)
- [ADR 0017](0017-where-ai-agents-fit.md) (Accepted): small, read-only, labelled agents
- SpaceXSI, [Responses API](https://docs.grok.com/developers/rest-api-reference/inference/responses) (checked 2026-12-21)
- NOAA SWPC, [GOES X-ray flux](https://www.spaceweather.gov/products/goes-x-ray-flux) (checked 2026-12-21)
- NOAA SWPC, [Solar flares and radio blackouts](https://www.spaceweather.gov/phenomena/solar-flares-radio-blackouts) (A/B/C/M/X classes; checked 2026-12-21)

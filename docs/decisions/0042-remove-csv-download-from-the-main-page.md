# 0042. Remove CSV download from the main page

- **Status:** Proposed
- **Date:** 2026-12-21
- **Deciders:** Howard Isaacson

## Context

Issue #135 asks to remove the Download CSV button from the main page. [ADR 0021](0021-react-vite-page-with-svg-radial-plots.md) (Accepted) described the first public page as rings with a table and a CSV download. The tables were already gone. The CSV button remained under each Kp ring and saved `time_utc`, `kp`, and `g_scale` for the bins on that ring.

The under-plot readout still shows the UTC time and Kp of the bin under the pointer, or of now. Exact numbers stay on the page. A file download is no longer part of that page.

## Options considered

### A. Keep the CSV button

- Pros: a visitor can save the bins without using the API.
- Cons: Howard asked to remove it. The button sits under every ring and is easy to hit by accident on a phone.

### B. Remove the button and the download path

- Pros: the plot card is only the ring and the readout. No unused CSV helper stays in the page code.
- Cons: a visitor who wants the numbers as a file has to use the API or Grafana.

## Decision

We will use **option B**. The main page does not offer CSV download. This changes the CSV sentence in ADR 0021. That Accepted decision is otherwise unchanged: Vite, React, SVG rings, nginx, `/api` on the same origin.

## Consequences

- Easier: each plot card is the picture and the readout.
- Harder: there is no one-click file of the bins on the public page. The About page no longer mentions CSV.

## How to explain this in an interview

"The Kp rings used to offer a CSV of the bins on that plot. I removed that download from the main page. The readout under each ring still shows the exact time and Kp, and the API still returns the rows."

## Learn more

- Issue [#135](https://github.com/howardisaacson/tachocline-industries/issues/135)
- [ADR 0021](0021-react-vite-page-with-svg-radial-plots.md) (Accepted): first public page, SVG rings

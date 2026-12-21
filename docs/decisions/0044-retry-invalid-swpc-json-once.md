# 0044. Retry an invalid SWPC JSON body once and keep the bad landing

- **Status:** Proposed
- **Date:** 2026-12-21
- **Deciders:** Howard Isaacson

## Context

Issue #120. On 2026-11-10 the GOES job fetched `xrays-6-hour.json` with HTTP 200 and then failed to parse it, twice:

- 01:59:42 UTC: `JSONDecodeError: Unterminated string starting at: line 1 column 163389 (char 163388)`
- 05:34:42 UTC: `JSONDecodeError: Expecting ',' delimiter: line 1 column 163617 (char 163616)`

A normal file that day was about 161,640 bytes. Both errors are past that size, so the body was longer than a normal file, not empty. The next 5-minute poll succeeded each time. The raw landing name is one file per UTC minute (`YYYYMMDDTHHMMSSZ` is minute resolution: `%Y%m%dT%H%M%SZ`). A later minute writes a new file. It does not replace the bad one. A second GET in the same minute would replace it, because the name does not include seconds.

[httpx](https://www.python-httpx.org/exceptions/) raises `RemoteProtocolError` when a `Content-Length` header does not match the body it read. These failures were `JSONDecodeError` after a completed read, so the bytes that arrived were a finished response and were not valid JSON. That fits an upstream file published mid-write, or some other malformed snapshot. The two log lines cannot separate those. The bad files from that day are not in this checkout.

Wind, mag, Kp, and alerts use the same JSON-array parse in `parse_body`. The issue did not record this error on those feeds. The failure mode is the same code path.

`ingest_log` already stores the parse error. The dashboard stat "Minutes since last good ingest" uses the newest row with `error` null, so the next success hides the failure. `/api/v1/health` only answered whether `SELECT 1` worked.

[ADR 0004](0004-python-scheduled-pollers-with-raw-landing-zone.md) says a 4xx is not retried. That still holds. This decision is only about a 200 that is not a JSON array.

## Options considered

### A. Leave it. The next poll usually has the minutes.

- Pros: no extra GET. The 6-hour file overlaps, so one lost poll often loses no unique samples.
- Cons: a cluster of bad bodies can leave a gap, and nothing on the dashboard stays red after the feed recovers.

### B. Reject the body when `Content-Length` disagrees, and do not save it.

- Pros: catches a short read when the header is present.
- Cons: httpx already does that check. It would not have caught these two events. Deleting the bad file removes the evidence.

### C. Retry once, keep the bad file under a different name, and count the failures for 24 hours.

- Pros: the observed failures were transient, so one immediate retry often lands a good file. The bad bytes stay. The count stays visible after recovery. The same helper covers every SWPC JSON array feed.
- Cons: a bad hour can mean two GETs instead of one. A malformed file that is stable for the whole minute still fails twice. The count is in-memory only in the sense that it lives in `ingest_log`, which is lost if that table is wiped.

## Decision

We will use option C.

After a 200, if the saved body is not a JSON array, the poller GETs that URL once more. The second file is named `<product>-retry1` so it does not replace the first. Both attempts are stored. `FetchResult.product` stays the real product name, so the loader still knows the table. A 4xx, a 5xx, and a transport error are not retried. HTTP 429 still stops the rest of that run.

`GET /api/v1/health` adds `parse_failures_24h`: the count of `ingest_log` rows in the last 24 hours whose `error` starts with `JSONDecodeError:` or `UnicodeDecodeError:`, or is exactly `SWPC body is not a JSON array`. The status stays `ok` when the database is up. The Solar wind dashboard adds a full-width stat, "JSON parse failures, 24 h", that turns red when that count is 1 or more. Validation rejects still leave `error` null and are not in this count.

## Consequences

- Easier: a torn GOES file is retried immediately, and the failure is still visible after the next good poll.
- Harder: one bad response costs a second GET. The health JSON has a new field. Clients that require the old two-field body need to ignore unknown fields, which JSON objects already allow; clients that compare the whole object must expect the new field.
- The cause stays bounded. We did not recover the original bad bytes, so "upstream rewrite" and "a complete but malformed snapshot" are both still possible.

## How to explain this in an interview

"SWPC sometimes returned HTTP 200 with JSON that did not parse, at a size bigger than a normal file. httpx would already have thrown if Content-Length did not match, so this was a finished bad body. I retry that URL once, keep the bad file under a different name, and count those parse errors for 24 hours on the health route and the dashboard. A 4xx is still not retried."

## Learn more

- [Python `json.JSONDecodeError`](https://docs.python.org/3/library/json.html#json.JSONDecodeError)
- [httpx exceptions](https://www.python-httpx.org/exceptions/), including `RemoteProtocolError` when the body length does not match `Content-Length`
- [NOAA SWPC JSON data](https://services.swpc.noaa.gov/json/)

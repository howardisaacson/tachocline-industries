"""SELECT statements for the read-only API.

Values go through ``%s`` placeholders. A limit is a parameter, not a
piece of the SQL text, so a caller cannot change the statement by
putting SQL in the query string.
"""

SOLAR_WIND_SQL = """
SELECT time_tag, source, active,
       proton_speed, proton_density, proton_temperature
FROM solar_wind
WHERE time_tag >= %s AND time_tag < %s
ORDER BY time_tag DESC
LIMIT %s
""".strip()

SOURCES_SQL = """
SELECT source, count(*)::int AS rows, max(time_tag) AS latest
FROM solar_wind
GROUP BY source
ORDER BY source
LIMIT %s
""".strip()

INGEST_LOG_SQL = """
SELECT source, started_at, finished_at, http_status,
       rows_received, rows_upserted, rows_rejected, error
FROM ingest_log
ORDER BY finished_at DESC NULLS LAST
LIMIT %s
""".strip()

HEALTH_SQL = "SELECT 1 AS ok"

# JSON decode failures stay visible after the next poll succeeds (issue #120).
# A validation reject leaves error null and is not counted here.
PARSE_FAILURES_24H_SQL = """
SELECT count(*)::int AS parse_failures_24h
FROM ingest_log
WHERE finished_at >= now() - interval '24 hours'
  AND (
    error LIKE 'JSONDecodeError:%'
    OR error LIKE 'UnicodeDecodeError:%'
    OR error = 'SWPC body is not a JSON array'
  )
""".strip()

MAG_SQL = """
SELECT time_tag, source, active,
       bt, bx_gse, by_gse, bz_gse, bx_gsm, by_gsm, bz_gsm
FROM rtsw_mag_1m
WHERE time_tag >= %s AND time_tag < %s
ORDER BY time_tag DESC
LIMIT %s
""".strip()

# A missing energy filter is SQL NULL. ``NULL IS NULL`` is true, so every
# channel in the window is returned. A channel name has to match exactly.
GOES_SQL = """
SELECT time_tag, satellite, energy, flux, observed_flux,
       electron_correction, electron_contamination
FROM goes_xray_flux
WHERE time_tag >= %s AND time_tag < %s
  AND (%s::text IS NULL OR energy = %s)
ORDER BY time_tag DESC
LIMIT %s
""".strip()

KP_1M_SQL = """
SELECT time_tag, kp_index, estimated_kp, kp
FROM planetary_kp_1m
WHERE time_tag >= %s AND time_tag < %s
ORDER BY time_tag DESC
LIMIT %s
""".strip()

KP_3H_SQL = """
SELECT time_tag, kp, a_running, station_count
FROM planetary_kp_3h
WHERE time_tag >= %s AND time_tag < %s
ORDER BY time_tag DESC
LIMIT %s
""".strip()

ALERTS_SQL = """
SELECT issue_datetime, product_id, message
FROM swpc_alert
WHERE issue_datetime >= %s AND issue_datetime < %s
ORDER BY issue_datetime DESC
LIMIT %s
""".strip()

GFZ_KP_SQL = """
SELECT time_tag, kp, ap, definitive
FROM gfz_kp_3h
WHERE time_tag >= %s AND time_tag < %s
ORDER BY time_tag DESC
LIMIT %s
""".strip()

# One row per UTC day. The interpretation sentences compare day means.
# date_trunc on "AT TIME ZONE 'UTC'" keeps the day boundary on UT midnight
# even if the database session is set to another zone.
KP_DAY_SUMMARY_SQL = """
SELECT (date_trunc('day', time_tag AT TIME ZONE 'UTC') AT TIME ZONE 'UTC') AS day_start,
       avg(estimated_kp)::float8 AS mean_kp,
       max(estimated_kp)::float8 AS max_kp,
       (array_agg(time_tag ORDER BY estimated_kp DESC, time_tag ASC))[1] AS max_time,
       count(*)::int AS n
FROM planetary_kp_1m
WHERE time_tag >= %s AND time_tag < %s
  AND estimated_kp IS NOT NULL
GROUP BY 1
ORDER BY 1
""".strip()

GFZ_DAY_SUMMARY_SQL = """
SELECT (date_trunc('day', time_tag AT TIME ZONE 'UTC') AT TIME ZONE 'UTC') AS day_start,
       avg(kp)::float8 AS mean_kp,
       max(kp)::float8 AS max_kp,
       (array_agg(time_tag ORDER BY kp DESC, time_tag ASC))[1] AS max_time,
       count(*)::int AS n
FROM gfz_kp_3h
WHERE time_tag >= TIMESTAMPTZ '1932-01-01 00:00:00+00'
  AND time_tag < %s
  AND kp IS NOT NULL
GROUP BY 1
ORDER BY 1
""".strip()

# The inner query keeps the epoch just before the window so LAG can see it.
# The outer query drops that lookback row and any first point with no rate.
DECAY_SQL = """
SELECT epoch, norad_cat_id, object_name, object_id,
       perigee_altitude_km, km_per_day
FROM (
    SELECT epoch, norad_cat_id, object_name, object_id, perigee_altitude_km,
           (perigee_altitude_km - LAG(perigee_altitude_km) OVER (
               PARTITION BY norad_cat_id ORDER BY epoch
           ))
           / NULLIF(
               EXTRACT(EPOCH FROM (
                   epoch - LAG(epoch) OVER (
                       PARTITION BY norad_cat_id ORDER BY epoch
                   )
               )) / 86400.0,
               0
           ) AS km_per_day
    FROM satellite_gp
    WHERE epoch >= %s
      AND provider = 'celestrak'
      AND (%s::int IS NULL OR norad_cat_id = %s)
) rated
WHERE epoch >= %s AND epoch < %s
  AND km_per_day IS NOT NULL
ORDER BY epoch DESC
LIMIT %s
""".strip()

SOLAR_RV_SQL = """
SELECT time_tag, instrument, rv_m_s, rv_error_m_s,
       snr, exptime_s, archive_jd, archive_time_scale
FROM solar_rv
WHERE time_tag >= %s AND time_tag < %s
ORDER BY time_tag DESC
LIMIT %s
""".strip()

PERIGEE_SQL = """
SELECT epoch, norad_cat_id, object_name, object_id,
       perigee_altitude_km, apogee_altitude_km
FROM satellite_gp
WHERE epoch >= %s AND epoch < %s
  AND provider = 'celestrak'
  AND (%s::int IS NULL OR norad_cat_id = %s)
ORDER BY epoch DESC
LIMIT %s
""".strip()

STATUS_SQL = """
SELECT norad_cat_id, object_name, object_id, ops_status_code,
       launch_date, decay_date, orbit_type, lifetime_days,
       decay_scenario, decay_scenario_note, drag_status, drag_note,
       source, confirmed_at, updated_at
FROM satellite_status
WHERE (%s::int IS NULL OR norad_cat_id = %s)
ORDER BY norad_cat_id
LIMIT %s
""".strip()

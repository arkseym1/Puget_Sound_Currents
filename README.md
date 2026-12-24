# Puget Sound Currents

Live, animated current maps for West Point, Golden Gardens, West Point–Golden Gardens, Richmond Beach–Edmonds,
Double Bluff / Maxwelton / Point No Point, Admiralty Inlet, West Beach, Deception Pass, Jetty Island and Port Susan, from NOAA's Salish Sea and Columbia
River Operational Forecast System (SSCOFS), on the model's native triangle mesh.

A GitHub Actions job runs after each of NOAA's four daily model runs. It pulls the
hourly surface currents once (today 5 AM to the end of the latest 72-hour forecast)
and publishes compact data plus the viewer page to GitHub Pages. The viewer blends
between model hours in the browser, so time moves smoothly.

## Recent changes (December 2026)

- **New Flow lines graphics**: the white streaks over speed-coloured triangles were replaced
  by long, thin lines that trace the water's path, with line colour and length showing speed
  (blue slow → red fast), on dark water. It has finer sampling, smoother line paths and a
  sharper shoreline. The old `flow.html` address now forwards to the main page.
- **Slow water stays visible**: no speed cutoff, a minimum line length and
  brighter slow-end colours, so slack water shows gentle flow instead of blank patches.
- **Labels never overlap**: place names are positioned automatically around their marker or
  area so they never cover another label, a marker, the scale bar or the north arrow, or
  run off the map, at any screen width. The north arrow moves if a marker sits under it.
- **Depth lines from NOAA charts**: the model-derived depth contours and their numbers were
  removed (they were misleading, e.g. near the West Point flats). Faint, unlabelled depth
  lines now come from NOAA's nautical charts, refreshed monthly.
- **Compact location buttons**: two rows that swipe sideways, about 40% of the old height,
  so the tide chart fits on an iPhone screen.
- **Tide chart from NOAA predictions**: each map's tide chart now shows NOAA's tide prediction
  for the nearest tide station (feet above MLLW, the tide-table zero), in 6-minute steps. It used
  to show the model's water level at the mesh point nearest the map's star, which flattened low
  tides wherever that point dries out (e.g. the Jetty Island flats).
- **West Point Lighted Buoy 1**: a small magenta dot at its USCG Light List position
  (47-39-36.696N 122-26-28.375W) on the West Point and West Point–Golden Gardens maps.

## Pieces

- `build_data.py` – fetches SSCOFS output and writes `site/data/*.json` and the viewer
- `web/index.html` – the viewer (canvas, no libraries)
- `web/flow.html` – forwards the old Flow lines address to the viewer
- `chart_depths.py` – depth lines from NOAA's nautical charts (ENC, layer DEPCNT), rebuilt
  about once a month in the GitHub build (needs GDAL's ogr2ogr). Where a detailed harbour
  chart overlaps a broader one, the detailed chart's lines are used.
- `tides.py` – NOAA tide predictions for each map's chart: the station list (nearest first,
  with backups) and the fetch. Harmonic stations give 6-minute values; for subordinate
  stations (high/low only) the curve between highs and lows is the standard cosine shape.
  If NOAA can't be reached the chart falls back to the model's water level.
- `sscofs_westpoint.py` – shared SSCOFS access, area definitions (`REGIONS`), and a
  standalone renderer for still images / GIFs (see the top of the file)
- `.github/workflows/currents.yml` – the schedule

To add an area: add it to `REGIONS` in `sscofs_westpoint.py` and to `SITE_REGIONS`
in `build_data.py`.

Model guidance only – not for navigation.

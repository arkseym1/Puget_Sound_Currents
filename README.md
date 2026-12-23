# Puget Sound Currents

Live, animated current maps for West Point, Golden Gardens, West Point–Golden Gardens, Richmond Beach–Edmonds,
Double Bluff / Maxwelton / Point No Point, Admiralty Inlet, West Beach, Deception Pass, Jetty Island and Port Susan, from NOAA's Salish Sea and Columbia
River Operational Forecast System (SSCOFS), on the model's native triangle mesh.

A GitHub Actions job runs after each of NOAA's four daily model runs. It pulls the
hourly surface currents once (today 5 AM to the end of the latest 72-hour forecast)
and publishes compact data plus two viewer pages to GitHub Pages. The viewers blend
between model hours in the browser, so time moves smoothly.

## Recent changes (December 2026)

- **Flow lines style** (`flow.html`): a second way to view the same data, alongside the
  original (now called Classic). Long, thin lines trace the water's path, with line colour
  and length showing speed (blue slow → red fast), on dark water. It has finer sampling,
  smoother line paths and a sharper shoreline. A "Style" switch links the two pages.
- **Slow water stays visible** in Flow lines: no speed cutoff, a minimum line length and
  brighter slow-end colours, so slack water shows gentle flow instead of blank patches.
- **Labels never overlap**: place names are positioned automatically around their marker or
  area so they never cover another label, a marker, the scale bar or the north arrow, or
  run off the map, at any screen width. The north arrow moves if a marker sits under it.
- **Depth lines from NOAA charts**: the model-derived depth contours and their numbers were
  removed (they were misleading, e.g. near the West Point flats). Faint, unlabelled depth
  lines now come from NOAA's nautical charts, refreshed monthly.
- **West Point Lighted Buoy 1**: a small magenta dot at its USCG Light List position
  (47-39-36.696N 122-26-28.375W) on the West Point and West Point–Golden Gardens maps.

## Pieces

- `build_data.py` – fetches SSCOFS output and writes `site/data/*.json` and the viewers
- `web/index.html` – the Classic viewer (canvas, no libraries)
- `web/flow.html` – the Flow lines viewer (same data)
- `chart_depths.py` – depth lines from NOAA's nautical charts (ENC, layer DEPCNT), rebuilt
  about once a month in the GitHub build (needs GDAL's ogr2ogr). Where a detailed harbour
  chart overlaps a broader one, the detailed chart's lines are used.
- `sscofs_westpoint.py` – shared SSCOFS access, area definitions (`REGIONS`), and a
  standalone renderer for still images / GIFs (see the top of the file)
- `.github/workflows/currents.yml` – the schedule

To add an area: add it to `REGIONS` in `sscofs_westpoint.py` and to `SITE_REGIONS`
in `build_data.py`.

Model guidance only – not for navigation.

"""
NOAA tide predictions for the tide chart on each map (feet above MLLW, the tide-table zero).

Each map uses the nearest NOAA tide-prediction station to its star, with backups. Harmonic
stations give 6-minute predictions directly; subordinate stations only publish high and low
tides, so the curve between them is filled with the standard cosine (half-sine) tide shape.
"""
import json
import math
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API = "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
STEP = 360  # seconds (6 minutes)

# map id -> [(station id, name), ...] in order of preference (first = nearest to the map's star)
STATIONS = {
    "westpoint":               [("9447130", "Seattle")],
    "golden-gardens":          [("9447265", "Meadow Point"), ("9447130", "Seattle")],
    "westpoint-goldengardens": [("9447130", "Seattle")],
    "richmond-edmonds":        [("9447427", "Edmonds"), ("9447130", "Seattle")],
    "useless-bay":             [("9445526", "Hansville"), ("9447130", "Seattle")],
    "admiralty-inlet":         [("9444900", "Port Townsend")],
    "west-beach":              [("9447951", "Sunset Beach"), ("9444900", "Port Townsend")],
    "deception-pass":          [("9448614", "Bowman Bay"), ("9448601", "Yokeko Point"), ("9444900", "Port Townsend")],
    "jetty-island":            [("9447659", "Everett")],
    "port-susan":              [("9448094", "Kayak Point"), ("9448043", "Tulare Beach")],
}


def _get(station, begin, end, interval):
    q = {"product": "predictions", "station": station, "datum": "MLLW", "units": "english",
         "time_zone": "gmt", "format": "json", "interval": interval, "application": "puget_sound_currents",
         "begin_date": begin.strftime("%Y%m%d %H:%M"), "end_date": end.strftime("%Y%m%d %H:%M")}
    url = API + "?" + urllib.parse.urlencode(q)
    req = urllib.request.Request(url, headers={"User-Agent": "puget-sound-currents (personal)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        j = json.loads(r.read().decode())
    if "predictions" not in j:
        raise ValueError((j.get("error") or {}).get("message", "no predictions"))
    out = []
    for p in j["predictions"]:
        t = datetime.strptime(p["t"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp()
        out.append((int(t), float(p["v"]), p.get("type")))
    if len(out) < 2:
        raise ValueError("too few predictions")
    return out


def cosine_fill(extremes, t0, t1):
    """6-minute curve from high/low tides: half a cosine wave between each pair."""
    ex = sorted(extremes)
    ts, vs = [], []
    t = t0
    i = 0
    while t <= t1:
        while i < len(ex) - 2 and ex[i + 1][0] <= t:
            i += 1
        (ta, ha, _), (tb, hb, _) = ex[i], ex[i + 1]
        if t < ta or t > tb:          # outside the highs/lows we have
            t += STEP
            continue
        f = (t - ta) / (tb - ta) if tb > ta else 0
        ts.append(t)
        vs.append(ha + (hb - ha) * (1 - math.cos(math.pi * f)) / 2)
        t += STEP
    return ts, vs


def _fetch(fn, retries=3):
    """Call fn(); retry network trouble a few times. API refusals (ValueError) aren't retried."""
    for attempt in range(retries):
        try:
            return fn()
        except ValueError:
            raise
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(5 * (attempt + 1))


def _regular(ts, vs):
    """Resample (ts, vs) onto a regular 6-minute grid starting at ts[0]."""
    start, n = ts[0], (ts[-1] - ts[0]) // STEP + 1
    grid, j = [], 0
    for k in range(n):
        t = start + k * STEP
        while j < len(ts) - 2 and ts[j + 1] < t:
            j += 1
        ta, tb = ts[j], ts[j + 1]
        w = 0 if tb == ta else min(1, max(0, (t - ta) / (tb - ta)))
        grid.append(round(vs[j] + (vs[j + 1] - vs[j]) * w, 2))
    return start, grid


def series(map_id, t0, t1):
    """6-minute tide curve covering epoch seconds t0..t1 for a map, or None.
    Returns dict(station, name, kind, t0, dt, ft)."""
    utc = lambda t: datetime.fromtimestamp(t, timezone.utc)
    for sid, name in STATIONS.get(map_id, []):
        for kind in ("harmonic", "subordinate"):
            try:
                if kind == "harmonic":           # 6-minute predictions (harmonic stations only)
                    pts = _fetch(lambda: _get(sid, utc(t0 - 3600), utc(t1 + 3600), "6"))
                    ts, vs = [p[0] for p in pts], [p[1] for p in pts]
                else:                            # highs/lows, padded so the window is bracketed
                    pts = _fetch(lambda: _get(sid, utc(t0 - 14 * 3600), utc(t1 + 14 * 3600), "hilo"))
                    ts, vs = cosine_fill(pts, (t0 - 3600) // STEP * STEP, t1 + 3600)
                if len(ts) < 10 or ts[0] > t0 or ts[-1] < t1:
                    raise ValueError("doesn't cover the timeline")
                start, grid = _regular(ts, vs)
                print(f"  tide {map_id}: NOAA {sid} {name} ({kind})")
                return {"station": sid, "name": name, "kind": kind, "t0": int(start), "dt": STEP, "ft": grid}
            except Exception as e:
                print(f"  tide {map_id}: NOAA {sid} {name} {kind}: {e}")
    print(f"  tide {map_id}: no NOAA prediction - chart falls back to the model's water level")
    return None

#!/usr/bin/env python3
"""
Build the live viewer site: pulls NOAA SSCOFS hourly surface currents once
per hour of the timeline and writes compact data for every area, plus the
viewer page itself.

    site/index.html             the viewer (copied from web/index.html)
    site/flow.html              forwards the old Flow lines address to the main page
    site/data/regions.json      list of areas, colour scale, update time
    site/data/<area>.json       mesh, hourly currents, water level, depth contours

The browser interpolates between the hourly model outputs and animates the
flow, so the page is small and smooth.

    python build_data.py                     # today 5 AM to end of the latest forecast
    python build_data.py --date 2025-03-04 --days 3 --out hist   # a past period (nowcasts)
    python build_data.py --files f1.nc ...   # local SSCOFS files (testing)

Past dates (--date) use the model's nowcast for each hour, from midnight Seattle time
on that date, and write only the data (no viewer page); the "Build a past date"
workflow publishes them to the `history` branch, where the viewer's Date button finds them.
"""
import argparse
import base64
import json
import os
import shutil
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.tri as mtri

import sscofs_westpoint as S

SITE_REGIONS = [  # (area id in sscofs_westpoint.REGIONS, tab name)
    ("westpoint", "West Point"),
    ("golden-gardens", "Golden Gardens"),
    ("westpoint-goldengardens", "West Point–Golden Gardens"),
    ("richmond-edmonds", "Richmond–Edmonds"),
    ("useless-bay", "Double Bluff–Pt No Point"),
    ("admiralty-inlet", "Admiralty Inlet"),
    ("west-beach", "West Beach"),
    ("deception-pass", "Deception Pass"),
    ("jetty-island", "Jetty Island"),
    ("port-susan", "Port Susan"),
]
DEPTH_FT = [10, 30, 60, 100, 200, 400, 600]
UV_SCALE = 1000          # stored as int16 mm/s
RETRIES = 4              # tries per hourly file before skipping it
RETRY_WAIT = 20          # seconds; grows with each attempt (20, 40, 60)
MAX_SKIP_FRACTION = 0.2  # fail the update (keep the old site) if more than this many hours are lost
HERE = os.path.dirname(os.path.abspath(__file__))


def b64(a):
    return base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()


def depth_contours(g):
    fig, ax = plt.subplots()
    tri = mtri.Triangulation(g.lon, g.lat, g.tris)
    levels_m = [f / S.M_TO_FT for f in DEPTH_FT]
    if np.nanmax(g.h) <= levels_m[0]:
        plt.close(fig)
        return []
    cs = ax.tricontour(tri, g.h, levels=levels_m)
    out = []
    for ft, path in zip(DEPTH_FT, cs.get_paths()):
        v, c = path.vertices, path.codes
        if len(v) == 0:
            continue
        starts = list(np.where(c == 1)[0]) if c is not None else [0]
        lines = []
        for a, b in zip(starts, starts[1:] + [len(v)]):
            seg = v[a:b]
            if len(seg) >= 2:
                lines.append(np.round(seg.ravel(), 5).tolist())
        if lines:
            out.append({"ft": ft, "lines": lines})
    plt.close(fig)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default="site")
    ap.add_argument("--start-hour", type=int, default=5, help="local hour today to start (default 5)")
    ap.add_argument("--source", choices=["auto", "dap", "s3"], default="auto")
    ap.add_argument("--files", nargs="+", help="local SSCOFS fields files instead of NOAA")
    ap.add_argument("--date", help="past period: first day, YYYY-MM-DD (Seattle time)")
    ap.add_argument("--days", type=int, default=3, help="past period length in days (1-4)")
    a = ap.parse_args()
    hist = None
    if a.date:
        hist = datetime.strptime(a.date, "%Y-%m-%d").replace(tzinfo=S.LOCAL_TZ)   # rejects anything else
        a.days = max(1, min(4, a.days))
        if hist.date() < datetime(2024, 9, 9).date():
            raise SystemExit("SSCOFS started on 2024-09-09 - no model data before that.")

    if a.files:
        sources = [(os.path.basename(p), "local", p) for p in a.files]
        run_note = "local files"
    elif hist:
        loc = S.Locator(a.source)
        plan = []
        t = hist.astimezone(timezone.utc)
        for _ in range(a.days * 24):
            # nowcast: smallest cycle at or after t; n006 is the cycle time itself
            c = t.replace(minute=0, second=0, microsecond=0)
            while c.hour not in S.CYCLES:
                c += timedelta(hours=1)
            plan.append((t, (c, "n", 6 - int((c - t).total_seconds() // 3600))))
            t += timedelta(hours=1)
        print(f"Past period: {a.days} day(s) from {hist:%a %b %d %Y} (Seattle time), {len(plan)} hours")
        sources = []
        for t, (c, kind, hh) in plan:
            hit = loc.find(c, kind, hh)
            if hit:
                sources.append((S.fname(c, kind, hh), hit[0], hit[1]))
            else:
                print("  missing", S.fname(c, kind, hh))
        if len(sources) < 0.5 * len(plan):
            raise SystemExit(f"Only {len(sources)} of {len(plan)} hours are in NOAA's archive for that "
                             "period (it keeps about the last 2 years, a few days behind).")
        run_note = f"nowcast, past period from {hist:%Y-%m-%d}"
    else:
        now = datetime.now(S.LOCAL_TZ)
        start = now.replace(hour=a.start_hour, minute=0, second=0, microsecond=0)
        start = start.astimezone(timezone.utc)
        loc = S.Locator(a.source)
        plan = S.plan_frames(loc, start, 120, 1)        # stops at the forecast's end
        sources = []
        for t, (c, kind, hh) in plan:
            hit = loc.find(c, kind, hh)
            if hit:
                sources.append((S.fname(c, kind, hh), hit[0], hit[1]))
            else:
                print("  missing", S.fname(c, kind, hh))
        if not sources:
            raise SystemExit("No model files available.")
        fc = [s[0] for s in sources if ".fields.f" in s[0]]
        run_note = ("forecast run " + fc[0].split(".")[2] + " " + fc[0].split(".")[1][1:3] + "Z"
                    if fc else "nowcast")

    grids, data, times = {}, {}, []
    e0 = e1 = None
    failed = []

    def read_hour(name, kind, url):
        """Read one hourly file into grids/data/times. Raises on any read problem."""
        nonlocal e0, e1
        ds, cleanup = S.open_any(kind, url, False)
        try:
            if not grids:
                for rid, _ in SITE_REGIONS:
                    S.REGION = S.REGIONS[rid]
                    try:
                        g = S.build_grid(ds, S.REGION["box"], margin=0.004)
                    except SystemExit as e:
                        print(f"    {rid}: skipped ({e})")
                        continue
                    grids[rid] = g
                    data[rid] = {"u": [], "v": [], "z": []}
                    print(f"    {rid}: {len(g.tris)} triangles, median edge {g.med_edge_m:.0f} m")
                if not grids:
                    raise SystemExit("No areas overlap the model mesh.")
                e0 = min(g.e0 for g in grids.values())
                e1 = max(g.e1 for g in grids.values())
            # read everything for this hour first, then commit, so a failure
            # part-way through never leaves the areas out of step
            t = S.file_time(ds)
            u_all = S.arr(ds.variables["u"][0, 0, e0:e1]).astype(np.float32)
            v_all = S.arr(ds.variables["v"][0, 0, e0:e1]).astype(np.float32)
            zs = {rid: float(S.arr(ds.variables["zeta"][0, g.wp_node:g.wp_node + 1])[0])
                  for rid, g in grids.items()}
        finally:
            try:
                ds.close()
            except Exception:
                pass
            if cleanup and os.path.exists(cleanup):
                os.remove(cleanup)
        for rid, g in grids.items():
            idx = g.e0 - e0 + g.eloc
            data[rid]["u"].append(np.nan_to_num(u_all[idx]))
            data[rid]["v"].append(np.nan_to_num(v_all[idx]))
            data[rid]["z"].append(zs[rid])
        times.append(t)

    for i, (name, kind, url) in enumerate(sources, 1):
        print(f"  [{i}/{len(sources)}] {name}", flush=True)
        for attempt in range(1, RETRIES + 1):
            try:
                read_hour(name, kind, url)
                break
            except SystemExit:
                raise
            except Exception as e:                      # NOAA server hiccup, timeout, etc.
                print(f"    attempt {attempt}/{RETRIES} failed: {type(e).__name__}: {e}", flush=True)
                if attempt < RETRIES:
                    time.sleep(RETRY_WAIT * attempt)
        else:
            print(f"    giving up on {name}; the viewer will blend across this hour", flush=True)
            failed.append(name)

    if not times:
        raise SystemExit("Couldn't read any model hours - keeping the previously published site.")
    if len(failed) > MAX_SKIP_FRACTION * len(sources):
        raise SystemExit(f"{len(failed)} of {len(sources)} hours failed - keeping the "
                         f"previously published site rather than publishing a patchy one.")
    if failed:
        print(f"  WARNING: skipped {len(failed)} hour(s): {', '.join(failed)}")

    order = np.argsort([t.timestamp() for t in times])
    keep, seen = [], set()
    for k in order:                       # drop duplicate valid times
        ts = int(times[k].timestamp())
        if ts not in seen:
            seen.add(ts)
            keep.append(k)
    epochs = [int(times[k].timestamp()) for k in keep]

    ddir = os.path.join(a.out, "data")
    os.makedirs(ddir, exist_ok=True)
    regions_index = []
    # depth lines from NOAA nautical charts (made by chart_depths.py, refreshed monthly)
    chart_lines = {}
    cp = os.path.join(HERE, "chart_depths.json")
    if os.path.exists(cp):
        with open(cp) as f:
            chart_lines = json.load(f).get("areas", {})
        print(f"  chart depth lines for {sum(1 for v in chart_lines.values() if v)} areas")
    else:
        print("  no chart_depths.json - maps will have no depth lines")
    for rid, tab in SITE_REGIONS:
        if rid not in grids:
            continue
        R, g, d = S.REGIONS[rid], grids[rid], data[rid]
        # never let the colour scale cap the data: raise it in 0.5 kn steps if needed
        peak = max(float(np.hypot(d["u"][k], d["v"][k]).max()) for k in keep) * S.MS_TO_KN
        vmax = max(R["vmax"], np.ceil(peak * 2) / 2)
        print(f"  {rid}: peak {peak:.2f} kn, scale 0-{vmax:g} kn")
        q = lambda arrs: [b64(np.clip(np.round(arrs[k] * UV_SCALE), -32767, 32767)
                              .astype("<i2")) for k in keep]
        out = {
            "id": rid, "title": R["title"], "box": R["box"], "vmax": float(vmax),
            "ref": {"lon": R["ref"][0], "lat": R["ref"][1]},
            "labels": [{"name": n, "lon": x, "lat": y, "kind": kd} for n, x, y, kd in R["labels"]],
            "lon": b64(g.lon.astype("<f4")), "lat": b64(g.lat.astype("<f4")),
            "tris": b64(g.tris.astype("<u4").ravel()),
            "uvScale": UV_SCALE, "times": epochs,
            "u": q(d["u"]), "v": q(d["v"]),
            "zetaFt": [round(d["z"][k] * S.M_TO_FT, 2) for k in keep],
            "depthLines": chart_lines.get(rid, []),   # NOAA chart depth contours (no labels)
            "meshMedianM": round(g.med_edge_m),
        }
        path = os.path.join(ddir, rid + ".json")
        with open(path, "w") as f:
            json.dump(out, f, separators=(",", ":"))
        print(f"  wrote {path} ({os.path.getsize(path) / 1e6:.2f} MB)")
        regions_index.append({"id": rid, "tab": tab, "title": R["title"]})

    cmap = plt.get_cmap("turbo")
    turbo = ["#%02x%02x%02x" % tuple(int(255 * c) for c in cmap(i / 63)[:3]) for i in range(64)]
    stamp = datetime.now(timezone.utc)
    with open(os.path.join(ddir, "regions.json"), "w") as f:
        json.dump({"regions": regions_index, "turbo": turbo, "run": run_note,
                   "updated": int(stamp.timestamp()), "stamp": stamp.strftime("%Y%m%d%H%M"),
                   **({"historyDate": a.date, "days": a.days} if hist else {})}, f)
    if hist:
        print(f"Built past period {a.date}: {len(regions_index)} areas, {len(epochs)} hours")
        return
    shutil.copy(os.path.join(HERE, "web", "index.html"), os.path.join(a.out, "index.html"))
    shutil.copy(os.path.join(HERE, "web", "flow.html"), os.path.join(a.out, "flow.html"))   # old address -> main page
    print(f"Built {len(regions_index)} areas, {len(epochs)} hours")


if __name__ == "__main__":
    main()

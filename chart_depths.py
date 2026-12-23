#!/usr/bin/env python3
"""
Depth-contour lines for each map area, taken from NOAA's official nautical charts
(NOAA ENC, S-57 format, layer DEPCNT), so the depth lines on the maps match the charts
rather than the current model's coarse mesh.

    python chart_depths.py chart_depths.json

Needs GDAL's ogr2ogr (apt: gdal-bin). Runs in the GitHub build about once a month (the
result is cached); build_data.py adds the lines to each area's data if the file exists.

Where charts of different detail overlap (e.g. a harbour chart inside a coastal chart),
each spot uses only the most detailed chart that covers it, so lines aren't doubled.
"""
import io, json, os, subprocess, sys, tempfile, urllib.request, zipfile, xml.etree.ElementTree as ET
import numpy as np
from matplotlib.path import Path

STATE_ZIP = "https://charts.noaa.gov/ENCs/WA_ENCs.zip"
CATALOG = "https://charts.noaa.gov/ENCs/ENCProdCat.xml"
CELL_ZIP = "https://charts.noaa.gov/ENCs/{}.zip"
UA = {"User-Agent": "puget-sound-currents (personal, non-commercial)"}


def area_boxes():
    import types
    sys.modules.setdefault("netCDF4", types.ModuleType("netCDF4"))   # only the area table is needed
    import sscofs_westpoint as S
    from build_data import SITE_REGIONS
    return {rid: S.REGIONS[rid]["box"] for rid, _ in SITE_REGIONS}


def fetch(url, timeout=600):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def download_cells(boxes, work):
    """Unzip the ENC cells for the area into `work`; returns paths of base cells (*.000)."""
    try:
        print("downloading", STATE_ZIP)
        zipfile.ZipFile(io.BytesIO(fetch(STATE_ZIP))).extractall(work)
    except Exception as e:                     # fall back: pick cells from the product catalogue
        print("  state zip failed:", e, "- using the ENC catalogue")
        names = catalog_cells(boxes)
        print("  cells:", " ".join(names))
        for n in names:
            try:
                zipfile.ZipFile(io.BytesIO(fetch(CELL_ZIP.format(n)))).extractall(work)
            except Exception as e2:
                print("  ", n, "failed:", e2)
    cells = []
    for root, _, files in os.walk(work):
        cells += [os.path.join(root, f) for f in files if f.upper().endswith(".000")]
    return sorted(cells)


def catalog_cells(boxes):
    """Names of ENC cells whose coverage boxes touch any of our map areas."""
    xml = ET.fromstring(fetch(CATALOG))
    lo0 = min(b[0] for b in boxes.values()); lo1 = max(b[1] for b in boxes.values())
    la0 = min(b[2] for b in boxes.values()); la1 = max(b[3] for b in boxes.values())
    out = []
    for cell in xml.iter():
        if not cell.tag.lower().endswith("cell"):
            continue
        name = (cell.findtext("name") or "").strip()
        pts = []
        for v in cell.iter():
            if v.tag.lower() in ("lat", "long", "lon"):
                pts.append((v.tag.lower(), float(v.text)))
        lats = [p for t, p in pts if t == "lat"]; lons = [p for t, p in pts if t != "lat"]
        if not name or not lats or not lons:
            continue
        if min(lons) <= lo1 and max(lons) >= lo0 and min(lats) <= la1 and max(lats) >= la0:
            out.append(name)
    return sorted(set(out))


def ogr_layer(cell, layer):
    """GeoJSON features of one S-57 layer of a cell (empty list if the cell has none)."""
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "o.geojson")
        env = dict(os.environ, OGR_S57_OPTIONS="UPDATES=APPLY,SPLIT_MULTIPOINT=OFF,RETURN_PRIMITIVES=OFF")
        r = subprocess.run(["ogr2ogr", "-f", "GeoJSON", "-t_srs", "EPSG:4326", out, cell, layer],
                           capture_output=True, text=True, env=env)
        if r.returncode or not os.path.exists(out):
            return []
        with open(out) as f:
            return json.load(f).get("features", [])


def lines_of(geom):
    if not geom:
        return []
    if geom["type"] == "LineString":
        return [geom["coordinates"]]
    if geom["type"] == "MultiLineString":
        return geom["coordinates"]
    return []


def rings_of(geom):
    if not geom:
        return []
    if geom["type"] == "Polygon":
        return [geom["coordinates"][0]]
    if geom["type"] == "MultiPolygon":
        return [p[0] for p in geom["coordinates"]]
    return []


def band_of(cell):
    """ENC usage band from the cell name (US5WA22M -> 5); higher = more detailed."""
    n = os.path.basename(cell).upper()
    return int(n[2]) if len(n) > 2 and n[2].isdigit() else 0


def boxes_touch(b, xs, ys):
    return min(xs) <= b[1] and max(xs) >= b[0] and min(ys) <= b[3] and max(ys) >= b[2]


def clip_lines(cells_data, box):
    """Contour lines inside `box`, each spot taken from the most detailed chart covering it.
    cells_data: list of (band, [contour line coords], [coverage rings])."""
    pad_x = (box[1] - box[0]) * 0.02; pad_y = (box[3] - box[2]) * 0.02
    bx = (box[0] - pad_x, box[1] + pad_x, box[2] - pad_y, box[3] + pad_y)
    cover = {}                                   # band -> coverage paths touching the box
    for band, _, rings in cells_data:
        for r in rings:
            r = np.asarray(r, float)
            if boxes_touch(bx, r[:, 0], r[:, 1]):
                cover.setdefault(band, []).append(Path(r[:, :2]))
    m_per_deg_lon = 111320 * np.cos(np.radians((box[2] + box[3]) / 2))
    out = []
    for band, lines, _ in cells_data:
        better = [p for b, ps in cover.items() if b > band for p in ps]
        for L in lines:
            a = np.asarray(L, float)[:, :2]
            if len(a) < 2 or not boxes_touch(bx, a[:, 0], a[:, 1]):
                continue
            keep = (a[:, 0] >= bx[0]) & (a[:, 0] <= bx[1]) & (a[:, 1] >= bx[2]) & (a[:, 1] <= bx[3])
            for p in better:                      # a more detailed chart covers this part
                keep &= ~p.contains_points(a)
            # split into runs of kept points
            run = []
            for ok, pt in zip(keep, a):
                if ok:
                    run.append(pt)
                elif len(run) > 1:
                    out.append(run); run = []
                else:
                    run = []
            if len(run) > 1:
                out.append(run)
    # thin points closer than ~4 m, round to ~1 m, flatten to [lon, lat, lon, lat, ...]
    flat = []
    for run in out:
        pts = [run[0]]
        for pt in run[1:]:
            if np.hypot((pt[0] - pts[-1][0]) * m_per_deg_lon, (pt[1] - pts[-1][1]) * 111320) >= 4:
                pts.append(pt)
        if len(pts) < 2:
            pts.append(run[-1])
        flat.append([round(float(c), 5) for pt in pts for c in pt])
    return flat


def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else "chart_depths.json"
    boxes = area_boxes()
    with tempfile.TemporaryDirectory() as work:
        cells = download_cells(boxes, work)
        print(len(cells), "chart cells")
        data = []                                  # (band, lines, coverage rings, name)
        for c in cells:
            cov = [r for f in ogr_layer(c, "M_COVR")
                   if (f.get("properties") or {}).get("CATCOV", 1) in (1, "1", None)
                   for r in rings_of(f.get("geometry"))]
            if cov and not any(boxes_touch(b, [x for r in cov for x, *_ in r], [y for r in cov for _, y, *_ in r])
                               for b in boxes.values()):
                continue
            lines = [L for f in ogr_layer(c, "DEPCNT") for L in lines_of(f.get("geometry"))]
            if lines or cov:
                data.append((band_of(c), lines, cov, os.path.basename(c)))
                print(f"  {os.path.basename(c)}: band {band_of(c)}, {len(lines)} depth lines")
    result = {}
    for rid, box in boxes.items():
        use = [d for d in data if d[1] or d[2]]
        flat = clip_lines([(b, l, r) for b, l, r, _ in use], box)
        result[rid] = flat
        print(f"{rid}: {len(flat)} depth line pieces, {sum(len(f) // 2 for f in flat)} points")
    if not any(result.values()):
        raise SystemExit("No chart depth lines found - not writing " + out_path)
    with open(out_path, "w") as f:
        json.dump({"source": "NOAA ENC (S-57) DEPCNT", "areas": result}, f, separators=(",", ":"))
    print("wrote", out_path, f"({os.path.getsize(out_path) / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()

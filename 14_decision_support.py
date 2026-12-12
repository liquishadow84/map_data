"""Decision support for Region 1.

This step adds:
1. Uncertainty and sensitivity for the main coverage numbers.
2. Best sites for one new park, school or health centre.
3. Age-weighted need for schools and health care.
4. Walking-network barriers and isolated pockets.
5. One composite neighbourhood priority table.
6. Metro and bus access as separate layers.
7. A package of possible OpenStreetMap fixes.

It reads the CSV/GeoJSON outputs of 09, 11, 12 and 13.  It does not upload
anything to OpenStreetMap.  The OSM package is a proposal for a human editor.
"""
import csv
import json
import math
import os
import random
import statistics
from collections import Counter, defaultdict

import numpy as np
import rasterio
from shapely import wkt
from shapely.geometry import LineString, Point, mapping, shape
from shapely.prepared import prep

REGION = os.environ.get("REGION", "1")
REGION_FA = {"1": "۱", "22": "۲۲"}.get(REGION, REGION)
DISTRICT_POP = 487508
TH = {"pharmacy": 800, "school": 1000, "park": 1000, "transport": 500}
KINDS = ["pharmacy", "school", "park", "transport"]
KIND_FA = {"pharmacy": "داروخانه", "school": "مدرسه", "park": "پارک",
           "transport": "ایستگاه حمل‌ونقل"}
WALK = {"residential", "tertiary", "secondary", "footway", "service", "trunk",
        "primary", "living_street", "trunk_link", "unclassified", "pedestrian",
        "path", "tertiary_link", "steps", "track", "secondary_link", "primary_link"}
LAT0, LON0 = 35.80, 51.46
MX = 111320.0 * math.cos(math.radians(LAT0))
MY = 110574.0
random.seed(42)


def xy(lon, lat):
    return (lon - LON0) * MX, (lat - LAT0) * MY


def lonlat(x, y):
    return LON0 + x / MX, LAT0 + y / MY


def med(v):
    v = sorted(x for x in v if x not in (None, ""))
    return v[len(v) // 2] if v else None


def mean(v):
    v = [x for x in v if x not in (None, "")]
    return sum(v) / len(v) if v else None


def num(v, default=None):
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def pct(a, b):
    return round(100.0 * a / b, 1) if b else None


def read_csv(path):
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def norm_name(s):
    s = str(s)
    for a, b in (("ي", "ی"), ("ك", "ک"), ("آ", "ا"), (" ", ""), ("-", ""),
                 ("\u200c", ""), ("_", ""), ("(", ""), (")", "")):
        s = s.replace(a, b)
    return s.strip()


def norm_vec(v):
    lo, hi = min(v), max(v)
    if hi <= lo:
        return [50.0 for _ in v]
    return [100.0 * (x - lo) / (hi - lo) for x in v]


def norm_vec_inv(v):
    lo, hi = min(v), max(v)
    if hi <= lo:
        return [50.0 for _ in v]
    return [100.0 * (hi - x) / (hi - lo) for x in v]


poly = wkt.loads(open("data/boundary_%s.wkt" % REGION).read())
MINX, MINY, MAXX, MAXY = poly.bounds

areas = json.load(open("data/areas_%s.geojson" % REGION))["features"]
nbs = []
for f in areas:
    p = f["properties"]
    if p.get("level") != "11":
        continue
    geom = shape(f["geometry"])
    nbs.append({"name": p["name"], "geom": geom, "prep": prep(geom),
                "area": geom.area})
nbs.sort(key=lambda n: -n["area"])


def nb_of(lon, lat):
    pt = Point(lon, lat)
    best = None
    for n in nbs:
        if n["prep"].contains(pt) and (best is None or n["area"] < best["area"]):
            best = n
    return best["name"] if best else "بدون محله"


# ---------------------------------------------------------------- base tables
bld = read_csv("out/region%s_access_buildings.csv" % REGION)
for b in bld:
    b["lat"] = float(b["lat"])
    b["lon"] = float(b["lon"])
    for k in KINDS:
        b["d_" + k] = num(b.get("dist_" + k))
    b["far"] = sum(1 for k in KINDS if b["d_" + k] is None or b["d_" + k] > TH[k])

netq = {}
if os.path.exists("out/region%s_walk_buildings.csv" % REGION):
    for r in read_csv("out/region%s_walk_buildings.csv" % REGION):
        netq[r["osm_id"]] = r
for b in bld:
    q = netq.get(b["osm_id"], {})
    for k in KINDS:
        b["q_" + k] = num(q.get("netq_" + k))

nb_rows = read_csv("out/region%s_neighbourhoods.csv" % REGION)
nb = {r["name"]: r for r in nb_rows}
vuln = {r["name"]: r for r in read_csv("out/region%s_vulnerability.csv" % REGION)}
walknb = {}
if os.path.exists("out/region%s_walk_neighbourhoods.csv" % REGION):
    walknb = {r["name"]: r for r in
              read_csv("out/region%s_walk_neighbourhoods.csv" % REGION)}
equity = {r["name"]: r for r in
          read_csv("out/region%s_equity_index.csv" % REGION)}

# Population weights per building.  The base case uses the official
# neighbourhood figure where it exists and the GHS-POP model for the 5
# neighbourhoods that have no official figure.
for n in nb_rows:
    n["_pop"] = num(n.get("pop"), 0) or 0
    n["_model"] = num(n.get("pop_model"), 0) or 0
    n["_bld"] = num(n.get("buildings"), 0) or 0

# The five polygons without an official figure are part of the district total,
# not extra people.  Give them only the residual after the 25 official figures.
_known_sum = sum(n["_pop"] for n in nb_rows)
_missing_model_sum = sum(n["_model"] for n in nb_rows if not n["_pop"])
_residual = max(0.0, DISTRICT_POP - _known_sum)
_missing_factor = _residual / _missing_model_sum if _missing_model_sum else 0.0
print("population control:", {"known": round(_known_sum),
                              "residual": round(_residual),
                              "missing_model": round(_missing_model_sum),
                              "factor": round(_missing_factor, 3)})

using_base = []
for b in bld:
    n = nb.get(b["neighbourhood"], {})
    pop = num(n.get("pop"), 0) or 0
    model = num(n.get("pop_model"), 0) or 0
    count = num(n.get("buildings"), 0) or 0
    b["w_equal"] = DISTRICT_POP / len(bld)
    b["w_official"] = pop / count if pop and count else 0.0
    b["w_ghs"] = model / count if model and count else 0.0
    b["w_base"] = (b["w_official"] if b["w_official"] > 0
                    else (model * _missing_factor / count if count else 0.0))
    b["known_pop"] = b["w_official"] > 0
    b["w_missing_low"] = b["w_base"]
    b["w_missing_high"] = b["w_base"]
    b["w_exclude_missing"] = b["w_base"] if b["known_pop"] else 0.0
    if not b["known_pop"] and b["w_base"] > 0:
        b["w_missing_low"] = b["w_base"] * 0.7
        b["w_missing_high"] = b["w_base"] * 1.3
    using_base.append(b["w_base"])

# WorldPop 2020 raster as an independent population distribution.
wp_ok = False
RASTER_WP = "data/worldpop_irn_2020.tif"
if os.path.exists(RASTER_WP):
    try:
        with rasterio.open(RASTER_WP) as ds:
            arr = ds.read(1).astype("float64")
            for b in bld:
                r, c = ds.index(b["lon"], b["lat"])
                if 0 <= r < arr.shape[0] and 0 <= c < arr.shape[1]:
                    v = arr[r, c]
                    b["w_wp"] = float(v) if np.isfinite(v) and v > 0 else 0.0
                else:
                    b["w_wp"] = 0.0
        wp_ok = any(b["w_wp"] > 0 for b in bld)
    except Exception as exc:
        print("WorldPop sample skipped:", exc)
if wp_ok:
    _wp_sum = sum(b["w_wp"] for b in bld)
    _wp_scale = DISTRICT_POP / _wp_sum if _wp_sum else 0.0
    for b in bld:
        b["w_wp"] *= _wp_scale
else:
    for b in bld:
        b["w_wp"] = b["w_base"]

# ---------------------------------------------------------------- coverage
def total_weight(rows, key):
    return sum(r[key] for r in rows)


def covered_share(rows, key, dist_key, threshold):
    tot = total_weight(rows, key)
    if not tot:
        return None
    cov = sum(r[key] for r in rows
              if r.get(dist_key) is not None and r[dist_key] <= threshold)
    return 100.0 * cov / tot


def all_four_share(rows, key, scale=1.0, prefix="d_"):
    tot = total_weight(rows, key)
    if not tot:
        return None
    cov = 0.0
    for r in rows:
        ok = True
        for k in KINDS:
            d = r.get(prefix + k)
            if d is None or d > TH[k] * scale:
                ok = False
                break
        if ok:
            cov += r[key]
    return 100.0 * cov / tot


def limited_share(rows, key, scale=1.0, prefix="d_"):
    tot = total_weight(rows, key)
    if not tot:
        return None
    cov = 0.0
    for r in rows:
        far = sum(1 for k in KINDS
                  if r.get(prefix + k) is None or r[prefix + k] > TH[k] * scale)
        if far >= 2:
            cov += r[key]
    return 100.0 * cov / tot


def no_access_share(rows, key, scale=1.0, prefix="d_"):
    tot = total_weight(rows, key)
    if not tot:
        return None
    cov = 0.0
    for r in rows:
        far = sum(1 for k in KINDS
                  if r.get(prefix + k) is None or r[prefix + k] > TH[k] * scale)
        if far == 4:
            cov += r[key]
    return 100.0 * cov / tot


def district_metrics(rows, key, scale=1.0, prefix="d_"):
    out = {}
    for k in KINDS:
        out[k] = covered_share(rows, key, prefix + k, TH[k] * scale)
    out["all4"] = all_four_share(rows, key, scale, prefix)
    out["limited"] = limited_share(rows, key, scale, prefix)
    out["no_access"] = no_access_share(rows, key, scale, prefix)
    total = total_weight(rows, key)
    for k in KINDS:
        count = sum(num(n.get(k), 0) or 0 for n in nb_rows)
        out["per10k_" + k] = round(count * 10000.0 / total, 2) if total else None
    out["pop"] = round(total)
    return out


# ---------------------------------------------------------------- sensitivity
base = district_metrics(bld, "w_base")
scenarios = {
    "پایه (آمار رسمی + برآورد GHS)": ("w_base", 1.0, "d_"),
    "توزیع یکنواخت روی ساختمان‌ها": ("w_equal", 1.0, "d_"),
    "مدل GHS برای همه محله‌ها": ("w_ghs", 1.0, "d_"),
    "WorldPop ۲۰۲۰ برای همه": ("w_wp", 1.0, "d_"),
    "برآورد محله‌های بدون آمار: ۳۰٪ کمتر": ("w_missing_low", 1.0, "d_"),
    "برآورد محله‌های بدون آمار: ۳۰٪ بیشتر": ("w_missing_high", 1.0, "d_"),
    "بدون محله‌های بدون آمار": ("w_exclude_missing", 1.0, "d_"),
    "حد دسترسی ۲۰٪ کمتر": ("w_base", 0.8, "d_"),
    "حد دسترسی ۲۰٪ بیشتر": ("w_base", 1.2, "d_"),
    "فاصله معادل پیاده (شبکه + شیب)": ("w_base", 1.0, "q_"),
}
scen_rows = []
for label, (wkey, scale, prefix) in scenarios.items():
    m = district_metrics(bld, wkey, scale, prefix)
    rec = {"scenario": label, "pop": m["pop"]}
    for k in KINDS:
        rec[k] = round(m[k], 1) if m[k] is not None else ""
        rec["per10k_" + k] = m["per10k_" + k]
    rec["all4"] = round(m["all4"], 1) if m["all4"] is not None else ""
    rec["limited"] = round(m["limited"], 1) if m["limited"] is not None else ""
    rec["no_access"] = round(m["no_access"], 1) if m["no_access"] is not None else ""
    scen_rows.append(rec)

# 350-building bootstrap: what would a small sample have said?
SAMPLE = 350
ITER = 1000
boot = {k: [] for k in KINDS + ["all4", "limited", "no_access"]}
for _ in range(ITER):
    sample = [bld[random.randrange(len(bld))] for _ in range(SAMPLE)]
    m = district_metrics(sample, "w_base")
    for k in boot:
        if m[k] is not None:
            boot[k].append(m[k])


def band(v):
    v = sorted(v)
    if not v:
        return None, None
    return v[max(0, int(0.05 * len(v)) - 1)], v[min(len(v) - 1, int(0.95 * len(v)))]


metric_fa = {"pharmacy": "پوشش داروخانه ۸۰۰ متر",
             "school": "پوشش مدرسه ۱۰۰۰ متر",
             "park": "پوشش پارک ۱۰۰۰ متر",
             "transport": "پوشش ایستگاه ۵۰۰ متر",
             "all4": "پوشش هر ۴ خدمت",
             "limited": "ساختمان با ۲ خدمت دور یا بیشتر",
             "no_access": "بدون دسترسی به هر ۴ خدمت",
             "per10k_park": "پارک به ازای ۱۰ هزار نفر",
             "per10k_school": "مدرسه به ازای ۱۰ هزار نفر",
             "per10k_pharmacy": "داروخانه به ازای ۱۰ هزار نفر",
             "per10k_transport": "ایستگاه به ازای ۱۰ هزار نفر"}
sens_rows = []
for k in ["park", "school", "pharmacy", "transport", "all4", "limited", "no_access"]:
    vals = [r[k] for r in scen_rows if r[k] != ""]
    lo, hi = band(boot.get(k, []))
    base_v = base[k]
    if base_v is None:
        continue
    sens_rows.append({
        "metric": k, "metric_fa": metric_fa[k],
        "base": round(base_v, 1),
        "low": min(vals) if vals else "",
        "high": max(vals) if vals else "",
        "p05": round(lo, 1) if lo is not None else "",
        "p95": round(hi, 1) if hi is not None else "",
        "unit": "٪", "note": "بازه سناریوها و نمونه ۳۵۰ ساختمانی"})
for k in KINDS:
    vals = [r["per10k_" + k] for r in scen_rows if r["per10k_" + k] not in (None, "")]
    sens_rows.append({
        "metric": "per10k_" + k, "metric_fa": metric_fa["per10k_" + k],
        "base": base["per10k_" + k], "low": min(vals) if vals else "",
        "high": max(vals) if vals else "", "p05": "", "p95": "",
        "unit": "تعداد", "note": "تغییر فقط از جمعیت و حد دسترسی"})

write_csv("out/region%s_sensitivity.csv" % REGION,
          ["metric", "metric_fa", "base", "low", "high", "p05", "p95",
           "unit", "note"], sens_rows)
write_csv("out/region%s_sensitivity_scenarios.csv" % REGION,
          list(scen_rows[0].keys()), scen_rows)
json.dump({"sample": SAMPLE, "iterations": ITER,
           "base": base, "bootstrap": {k: band(v) for k, v in boot.items()}},
          open("out/region%s_sensitivity.json" % REGION, "w"),
          ensure_ascii=False, indent=1)

# ---------------------------------------------------------------- neighbourhood priority
def nb_metrics(wkey, scale=1.0, prefix="d_"):
    out = {}
    for n in nb_rows:
        name = n["name"]
        rows = [b for b in bld if b["neighbourhood"] == name]
        tot = total_weight(rows, wkey)
        if not tot:
            continue
        gap = 0.0
        for b in rows:
            far = sum(1 for k in KINDS
                      if b.get(prefix + k) is None or b[prefix + k] > 800 * scale)
            if far >= 1:
                gap += b[wkey]
        meds = []
        for k in KINDS:
            v = [b[prefix + k] for b in rows if b.get(prefix + k) is not None]
            if v:
                meds.append(med(v))
        out[name] = {
            "pop": tot,
            "gap800": 100.0 * gap / tot,
            "per10k": (sum(num(n.get(k), 0) or 0 for k in KINDS) * 10000.0 / tot),
            "med_avg": mean(meds) or 0.0,
        }
    return out


def composite(metrics, weights=(0.35, 0.25, 0.20, 0.20)):
    names = list(metrics)
    gap = norm_vec([metrics[n]["gap800"] for n in names])
    per = norm_vec_inv([metrics[n]["per10k"] for n in names])
    dist = norm_vec([metrics[n]["med_avg"] for n in names])
    vul = norm_vec([num(vuln.get(n, {}).get("vulnerability_index"), 0) or 0
                    for n in names])
    scores = {}
    for i, n in enumerate(names):
        scores[n] = (weights[0] * gap[i] + weights[1] * per[i]
                     + weights[2] * dist[i] + weights[3] * vul[i])
    ranked = sorted(names, key=lambda n: -scores[n])
    return {n: {"score": scores[n], "rank": ranked.index(n) + 1,
                "gap": gap[names.index(n)], "per": per[names.index(n)],
                "dist": dist[names.index(n)], "vul": vul[names.index(n)]}
            for n in names}


base_m = nb_metrics("w_base")
base_c = composite(base_m)
rank_scenarios = {}
for label, (wkey, scale, prefix) in scenarios.items():
    m = nb_metrics(wkey, scale, prefix)
    c = composite(m)
    rank_scenarios[label] = {n: c[n]["rank"] for n in c}

priority_rows = []
for n in sorted(base_c, key=lambda x: base_c[x]["rank"]):
    m = base_m[n]
    v = vuln.get(n, {})
    r = base_c[n]
    ranks = [rank_scenarios[label].get(n) for label in rank_scenarios
             if rank_scenarios[label].get(n) is not None]
    priority_rows.append({
        "rank": r["rank"], "name": n,
        "pop_basis": "رسمی" if (num(nb[n].get("pop"), 0) or 0) else "برآورد GHS",
        "pop": round(m["pop"]),
        "per10k": round(m["per10k"], 1),
        "gap800_pct": round(m["gap800"], 1),
        "med_avg_m": round(m["med_avg"]),
        "vulnerability": round(num(v.get("vulnerability_index"), 0) or 0, 1),
        "walk_quality": round(num(walknb.get(n, {}).get("walk_quality"), 0) or 0, 1),
        "score": round(r["score"], 1),
        "rank_min": min(ranks) if ranks else "",
        "rank_max": max(ranks) if ranks else "",
        "main_driver": max([("شکاف پوشش", r["gap"]), ("سرانه", r["per"]),
                            ("فاصله", r["dist"]), ("آسیب‌پذیری", r["vul"])],
                           key=lambda x: x[1])[0],
    })
write_csv("out/region%s_priority.csv" % REGION,
          ["rank", "name", "pop_basis", "pop", "per10k", "gap800_pct",
           "med_avg_m", "vulnerability", "walk_quality", "score",
           "rank_min", "rank_max", "main_driver"], priority_rows)

prio_geo = json.load(open("out/region%s_neighbourhoods.geojson" % REGION))
for f in prio_geo["features"]:
    p = f["properties"]
    row = next((r for r in priority_rows if r["name"] == p["name"]), None)
    if row:
        p.update({"pop": row["pop"], "per10k": row["per10k"],
                  "gap800_pct": row["gap800_pct"], "med_avg_m": row["med_avg_m"],
                  "vuln_index": row["vulnerability"],
                  "walk_quality": row["walk_quality"],
                  "priority_rank": row["rank"], "priority_score": row["score"],
                  "priority_driver": row["main_driver"],
                  "rank_min": row["rank_min"], "rank_max": row["rank_max"]})
json.dump(prio_geo, open("out/region%s_priority.geojson" % REGION, "w",
                        encoding="utf-8"), ensure_ascii=False)

# ---------------------------------------------------------------- siting
cells = read_csv("out/region%s_service_gap_cells.csv" % REGION)
cand = []
for r in cells:
    cand.append((float(r["lon"]), float(r["lat"])))
bx = np.array([b["lon"] for b in bld])
by = np.array([b["lat"] for b in bld])
bxy = np.array([xy(lon, lat) for lon, lat in zip(bx, by)])
w = np.array([b["w_base"] for b in bld])

pois = read_csv("out/region%s_pois.csv" % REGION)


def existing_points(facility):
    if facility == "park":
        cats = {"park", "garden"}
    elif facility == "school":
        cats = {"school"}
    else:
        cats = {"pharmacy", "clinic", "hospital", "doctors"}
    return [(float(p["lon"]), float(p["lat"])) for p in pois
            if p.get("category_raw") in cats]


def facility_threshold(facility):
    # Tight walking catchments make a new facility a real local improvement.
    return {"park": 400.0, "school": 800.0, "health": 800.0}[facility]


siting = []
for facility, label in (("park", "پارک"), ("school", "مدرسه"),
                        ("health", "مرکز درمانی")):
    thr = facility_threshold(facility)
    if facility == "park":
        far = np.array([b["d_park"] is None or b["d_park"] > thr for b in bld])
    elif facility == "school":
        far = np.array([b["d_school"] is None or b["d_school"] > thr for b in bld])
    else:
        far = np.array([b["d_pharmacy"] is None or b["d_pharmacy"] > thr for b in bld])
    uncovered = float(w[far].sum())
    ex = existing_points(facility)
    exy = np.array([xy(lon, lat) for lon, lat in ex]) if ex else np.empty((0, 2))
    found = []
    for lon, lat in cand:
        x, y = xy(lon, lat)
        if len(exy):
            near = float(np.min(np.hypot(exy[:, 0] - x, exy[:, 1] - y)))
        else:
            near = 9999.0
        if near < 150:
            continue
        d = np.hypot(bxy[:, 0] - x, bxy[:, 1] - y)
        hit = far & (d <= thr)
        gain = float(w[hit].sum())
        if gain <= 0:
            continue
        found.append({
            "facility": facility, "facility_fa": label,
            "lat": round(lat, 6), "lon": round(lon, 6),
            "neighbourhood": nb_of(lon, lat),
            "gain_pop": round(gain), "gain_buildings": int(hit.sum()),
            "pct_uncovered": round(100.0 * gain / uncovered, 1) if uncovered else 0,
            "nearest_existing_m": round(near),
            "threshold_m": int(thr),
            "note": "پیشنهاد مکانی؛ زمین و مالکیت بررسی نشده است.",
        })
    found.sort(key=lambda r: -r["gain_pop"])
    picked = []
    for r in found:
        x, y = xy(r["lon"], r["lat"])
        if any(math.hypot(x - xy(s["lon"], s["lat"])[0],
                          y - xy(s["lon"], s["lat"])[1]) < 400 for s in picked):
            continue
        picked.append(r)
        if len(picked) >= 12:
            break
    for i, r in enumerate(picked, 1):
        r["rank"] = i
        siting.append(r)

write_csv("out/region%s_siting.csv" % REGION,
          ["facility", "facility_fa", "rank", "lat", "lon", "neighbourhood",
           "gain_pop", "gain_buildings", "pct_uncovered", "nearest_existing_m",
           "threshold_m", "note"], siting)
siting_geo = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "geometry": {"type": "Point",
                                     "coordinates": [r["lon"], r["lat"]]},
     "properties": {k: r[k] for k in r if k not in ("lat", "lon")}}
    for r in siting]}
json.dump(siting_geo, open("out/region%s_siting.geojson" % REGION, "w",
                           encoding="utf-8"), ensure_ascii=False)

# ---------------------------------------------------------------- age need
age_rows = []
for n in nb_rows:
    name = n["name"]
    v = vuln.get(name, {})
    pop = num(v.get("pop_used"), 0) or num(n.get("_pop"), 0) or num(n.get("_model"), 0) or 0
    under15 = num(v.get("under15"), 0) or 0
    over65 = num(v.get("over65"), 0) or 0
    if not under15:
        under15 = pop * (num(v.get("under15_share"), 0) or 0) / 100.0
    if not over65:
        over65 = pop * (num(v.get("over65_share"), 0) or 0) / 100.0
    rows = [b for b in bld if b["neighbourhood"] == name]
    school_cov = covered_share(rows, "w_base", "d_school", 1000) or 0
    health_cov = covered_share(rows, "w_base", "d_pharmacy", 800) or 0
    all_cov = all_four_share(rows, "w_base") or 0
    child_gap = under15 * (1 - school_cov / 100.0)
    elder_gap = over65 * (1 - health_cov / 100.0)
    age_rows.append({
        "name": name, "pop": round(pop),
        "under15": round(under15), "over65": round(over65),
        "under15_share": round(100.0 * under15 / pop, 1) if pop else 0,
        "over65_share": round(100.0 * over65 / pop, 1) if pop else 0,
        "school_coverage_pct": round(school_cov, 1),
        "health_coverage_pct": round(health_cov, 1),
        "all4_coverage_pct": round(all_cov, 1),
        "child_gap": round(child_gap), "elder_gap": round(elder_gap),
        "age_need_score": round(child_gap * 1.0 + elder_gap * 1.5),
        "pop_basis": "رسمی" if (num(n.get("pop"), 0) or 0) else "برآورد GHS",
    })
age_rows.sort(key=lambda r: -r["age_need_score"])
for i, r in enumerate(age_rows, 1):
    r["age_need_rank"] = i
write_csv("out/region%s_age_need.csv" % REGION,
          ["age_need_rank", "name", "pop", "under15", "over65",
           "under15_share", "over65_share", "school_coverage_pct",
           "health_coverage_pct", "all4_coverage_pct", "child_gap",
           "elder_gap", "age_need_score", "pop_basis"], age_rows)

# ---------------------------------------------------------------- transit
def inside(lon, lat):
    return poly.contains(Point(lon, lat))


def transit_kind(t):
    rw = t.get("railway") or ""
    st = t.get("station") or ""
    pt = t.get("public_transport") or ""
    hw = t.get("highway") or ""
    a = t.get("amenity") or ""
    if rw == "subway_entrance" or (rw in ("station", "halt") and st == "subway") \
            or (rw == "subway") or (pt == "station" and t.get("subway") == "yes"):
        return "metro"
    if hw == "bus_stop" or a == "bus_station" or pt in ("platform", "stop_position"):
        return "bus"
    return None


transit = {"metro": [], "bus": []}
seen = {"metro": {}, "bus": {}}
for path in ("data/raw_nodes.jsonl", "data/raw_ways.jsonl", "data/raw_relations.jsonl"):
    for line in open(path):
        t = json.loads(line)
        lon, lat = t.get("__lon"), t.get("__lat")
        if lon is None or not inside(lon, lat):
            continue
        k = transit_kind(t)
        if not k:
            continue
        x, y = xy(lon, lat)
        cell = (int(x // 100), int(y // 100))
        if cell in seen[k]:
            continue
        seen[k][cell] = True
        transit[k].append((lon, lat, t.get("name:fa") or t.get("name") or ""))

metro_xy = np.array([xy(p[0], p[1]) for p in transit["metro"]]) if transit["metro"] else np.empty((0, 2))
bus_xy = np.array([xy(p[0], p[1]) for p in transit["bus"]]) if transit["bus"] else np.empty((0, 2))


def nearest_arr(arr, x, y):
    if not len(arr):
        return None
    d = np.hypot(arr[:, 0] - x, arr[:, 1] - y)
    return float(d.min())


transit_rows = []
for n in nb_rows:
    name = n["name"]
    rows = [b for b in bld if b["neighbourhood"] == name]
    md, bd = [], []
    for b in rows:
        x, y = xy(b["lon"], b["lat"])
        a = nearest_arr(metro_xy, x, y)
        c = nearest_arr(bus_xy, x, y)
        if a is not None:
            md.append(a)
        if c is not None:
            bd.append(c)
    transit_rows.append({
        "name": name, "metro_count": sum(1 for p in transit["metro"] if nb_of(p[0], p[1]) == name),
        "bus_count": sum(1 for p in transit["bus"] if nb_of(p[0], p[1]) == name),
        "metro_median_m": round(med(md)) if md else "",
        "bus_median_m": round(med(bd)) if bd else "",
        "metro_800_pct": round(100.0 * sum(1 for d in md if d <= 800) / len(md), 1) if md else "",
        "bus_400_pct": round(100.0 * sum(1 for d in bd if d <= 400) / len(bd), 1) if bd else "",
    })
write_csv("out/region%s_transit.csv" % REGION,
          ["name", "metro_count", "bus_count", "metro_median_m", "bus_median_m",
           "metro_800_pct", "bus_400_pct"], transit_rows)
transit_geo = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [p[0], p[1]]},
     "properties": {"kind": k, "kind_fa": "مترو" if k == "metro" else "اتوبوس",
                    "name": p[2]}}
    for k in ("metro", "bus") for p in transit[k]]}
json.dump(transit_geo, open("out/region%s_transit.geojson" % REGION, "w",
                           encoding="utf-8"), ensure_ascii=False)

# ---------------------------------------------------------------- walking barriers
nodes = {}
nx, ny = [], []


def nid(lon, lat):
    key = (round(lon, 7), round(lat, 7))
    i = nodes.get(key)
    if i is None:
        i = len(nx)
        nodes[key] = i
        x, y = xy(lon, lat)
        nx.append(x)
        ny.append(y)
    return i


edges = []
barrier_lines = []
for line in open("data/raw_roads.jsonl"):
    t = json.loads(line)
    hw = t.get("highway")
    coords = t.get("__coords") or []
    if hw in WALK and len(coords) >= 2:
        ids = [nid(c[0], c[1]) for c in coords]
        for a, b in zip(ids, ids[1:]):
            if a == b:
                continue
            length = math.hypot(nx[a] - nx[b], ny[a] - ny[b])
            sidewalk = (t.get("sidewalk") or "").lower()
            foot = (t.get("foot") or "").lower()
            bridge = (t.get("bridge") or "").lower() in ("yes", "viaduct", "boardwalk")
            tunnel = (t.get("tunnel") or "").lower() in ("yes", "building_passage")
            barrier = False
            reason = ""
            if hw in ("trunk", "trunk_link", "primary", "primary_link") and sidewalk not in ("yes", "both", "left", "right") and foot != "yes":
                barrier = True
                reason = "بزرگراه/شریان بدون پیاده‌رو"
            elif bridge and sidewalk not in ("yes", "both", "left", "right"):
                barrier = True
                reason = "پل بدون پیاده‌رو"
            elif tunnel and sidewalk not in ("yes", "both", "left", "right"):
                barrier = True
                reason = "تونل بدون پیاده‌رو"
            edges.append((a, b, length, barrier, reason, hw))
    if t.get("railway") in ("rail", "subway", "light_rail", "tram") and len(coords) >= 2:
        try:
            ls = LineString([(c[0], c[1]) for c in coords])
            for n in nbs:
                if n["geom"].intersects(ls):
                    part = n["geom"].intersection(ls)
                    if not part.is_empty:
                        barrier_lines.append((n["name"], "ریل",
                                              round(part.length * 111.32 * 0.81)))
        except Exception:
            pass

# components without barrier edges
adj = defaultdict(list)
for a, b, length, barrier, reason, hw in edges:
    if barrier:
        continue
    adj[a].append(b)
    adj[b].append(a)

comp = [-1] * len(nx)
sizes = []
for start in range(len(nx)):
    if comp[start] >= 0 or not adj[start]:
        continue
    cid = len(sizes)
    stack = [start]
    comp[start] = cid
    size = 0
    while stack:
        u = stack.pop()
        size += 1
        for v in adj[u]:
            if comp[v] < 0:
                comp[v] = cid
                stack.append(v)
    sizes.append(size)

# map buildings to the nearest walk node
grid = defaultdict(list)
for i in range(len(nx)):
    grid[(int(nx[i] // 250), int(ny[i] // 250))].append(i)


def nearest_node(x, y):
    gx, gy = int(x // 250), int(y // 250)
    best, bi = float("inf"), -1
    for i in range(-2, 3):
        for j in range(-2, 3):
            for idx in grid.get((gx + i, gy + j), ()):
                d = (nx[idx] - x) ** 2 + (ny[idx] - y) ** 2
                if d < best:
                    best, bi = d, idx
    return bi if best ** 0.5 <= 600 else -1


comp_b = Counter()
comp_names = defaultdict(Counter)
comp_members = defaultdict(list)
for b in bld:
    x, y = xy(b["lon"], b["lat"])
    idx = nearest_node(x, y)
    if idx < 0 or comp[idx] < 0:
        continue
    cid = comp[idx]
    comp_b[cid] += 1
    comp_names[cid][b["neighbourhood"]] += 1
    comp_members[cid].append(b)

if comp_b:
    main_cid = max(comp_b, key=lambda c: comp_b[c])
else:
    main_cid = -1

pockets = []
for cid, count in comp_b.items():
    if cid == main_cid or count < 5:
        continue
    members = comp_members.get(cid, [])
    if not members:
        continue
    lon = mean([b["lon"] for b in members])
    lat = mean([b["lat"] for b in members])
    nearest_vals = []
    for b in members:
        ds = [b["d_" + k] for k in KINDS if b["d_" + k] is not None]
        if ds:
            nearest_vals.append(min(ds))
    nearest = med(nearest_vals) or 9999
    kind = "split" if count >= 500 else "pocket"
    pockets.append({
        "pocket_id": cid, "kind": kind, "buildings": len(members),
        "main_neighbourhood": comp_names[cid].most_common(1)[0][0],
        "neighbourhoods": "، ".join(n for n, _ in comp_names[cid].most_common()),
        "lat": round(lat, 6), "lon": round(lon, 6),
        "nearest_service_m": round(nearest) if nearest < 9999 else "",
        "pop_est": round(sum(b["w_base"] for b in members)),
        "note": ("بخش بزرگی که پس از حذف معابر بزرگ بدون پیاده‌رو جدا شده است."
                 if kind == "split" else
                 "جیب کوچک که پس از حذف معابر بزرگ بدون پیاده‌رو جدا شده است."),
    })
pockets.sort(key=lambda r: (-r["buildings"], r["kind"]))
write_csv("out/region%s_pockets.csv" % REGION,
          ["pocket_id", "kind", "buildings", "main_neighbourhood", "neighbourhoods",
           "lat", "lon", "nearest_service_m", "pop_est", "note"], pockets)
pocket_geo = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "geometry": {"type": "Point",
                                     "coordinates": [r["lon"], r["lat"]]},
     "properties": {k: r[k] for k in r if k not in ("lat", "lon")}}
    for r in pockets]}
json.dump(pocket_geo, open("out/region%s_pockets.geojson" % REGION, "w",
                           encoding="utf-8"), ensure_ascii=False)
barrier_agg = Counter()
for a, b, length, barrier, reason, hw in edges:
    if not barrier:
        continue
    lon, lat = lonlat((nx[a] + nx[b]) / 2, (ny[a] + ny[b]) / 2)
    barrier_agg[(nb_of(lon, lat), reason)] += length
barrier_lines = barrier_lines + [(n, t, round(l)) for (n, t), l in barrier_agg.items()]
write_csv("out/region%s_barrier_lines.csv" % REGION,
          ["neighbourhood", "barrier_type", "length_m"],
          [{"neighbourhood": n, "barrier_type": t, "length_m": l}
           for n, t, l in barrier_lines])

# ---------------------------------------------------------------- OSM fixes
def poi_like(t):
    a = t.get("amenity")
    generic = {"bench", "waste_basket", "drinking_water", "toilets", "shelter",
               "bicycle_parking", "parking", "parking_space", "vending_machine",
               "recycling", "clock", "fountain", "post_box", "telephone",
               "hunting_stand", "grit_bin", "street_cabinet", "traffic_signals",
               "crossing", "motorway_junction", "speed_camera"}
    if a in generic:
        return False
    return bool(t.get("amenity") or t.get("shop") or t.get("tourism")
                or t.get("healthcare") or t.get("office") or t.get("craft")
                or t.get("leisure") in ("park", "garden", "playground",
                                        "sports_centre", "fitness_centre",
                                        "stadium", "swimming_pool", "pitch"))


fix_rows = []
seen_osm = set()
for path in ("data/raw_nodes.jsonl", "data/raw_ways.jsonl", "data/raw_relations.jsonl"):
    for line in open(path):
        t = json.loads(line)
        lon, lat = t.get("__lon"), t.get("__lat")
        if lon is None or not inside(lon, lat):
            continue
        osm = t.get("__osm", "")
        if osm in seen_osm:
            continue
        seen_osm.add(osm)
        if not poi_like(t):
            continue
        name = (t.get("name:fa") or t.get("name") or t.get("name:en")
                or t.get("official_name") or t.get("brand") or "").strip()
        cat = (t.get("amenity") or t.get("shop") or t.get("tourism")
               or t.get("healthcare") or t.get("office") or t.get("craft")
               or t.get("leisure") or "")
        if not name:
            fix_rows.append({
                "issue": "بی‌نام", "osm_type": osm.split("/")[0],
                "osm_id": osm, "name": "", "category": cat,
                "lat": round(lat, 7), "lon": round(lon, 7),
                "suggestion": "نام فارسی و در صورت امکان name:en اضافه شود.",
                "note": "فقط اگر نام واقعی در محل تأیید شد.",
            })

# conservative duplicate check: same normalised name, same category, within 80 m
raw_named = []
for path in ("data/raw_nodes.jsonl", "data/raw_ways.jsonl", "data/raw_relations.jsonl"):
    for line in open(path):
        t = json.loads(line)
        lon, lat = t.get("__lon"), t.get("__lat")
        if lon is None or not inside(lon, lat) or not poi_like(t):
            continue
        name = (t.get("name:fa") or t.get("name") or t.get("name:en")
                or t.get("official_name") or "").strip()
        if not name:
            continue
        cat = (t.get("amenity") or t.get("shop") or t.get("tourism")
               or t.get("healthcare") or t.get("office") or t.get("craft")
               or t.get("leisure") or "")
        if cat in ("bus_stop", "platform", "stop_position"):
            continue
        raw_named.append((norm_name(name), name, cat, lon, lat,
                          t.get("__osm", "")))
raw_named.sort(key=lambda x: (x[0], x[2], x[4], x[3]))
for i, a in enumerate(raw_named):
    for b in raw_named[i + 1:]:
        if a[0] != b[0] or a[2] != b[2]:
            continue
        d = math.hypot((a[3] - b[3]) * MX, (a[4] - b[4]) * MY)
        if d <= 80:
            fix_rows.append({
                "issue": "تکراری احتمالی", "osm_type": b[5].split("/")[0],
                "osm_id": b[5], "name": b[1], "category": b[2],
                "lat": round(b[4], 7), "lon": round(b[3], 7),
                "suggestion": "با رکورد %s مقایسه شود؛ اگر یکی است، تکراری حذف شود." % a[5],
                "note": "فاصله کمتر از ۸۰ متر و نام و دسته یکسان.",
            })
        if d > 80:
            break

write_csv("out/region%s_osm_fixes.csv" % REGION,
          ["issue", "osm_type", "osm_id", "name", "category", "lat", "lon",
           "suggestion", "note"], fix_rows)
fix_geo = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "geometry": {"type": "Point",
                                     "coordinates": [r["lon"], r["lat"]]},
     "properties": {k: r[k] for k in r if k not in ("lat", "lon")}}
    for r in fix_rows]}
json.dump(fix_geo, open("out/region%s_osm_fixes.geojson" % REGION, "w",
                        encoding="utf-8"), ensure_ascii=False)

# ---------------------------------------------------------------- summary
summary = {
    "region": REGION,
    "base": base,
    "sensitivity_rows": len(sens_rows),
    "sample350": {"n": SAMPLE, "iterations": ITER,
                  "park_p05_p95": band(boot["park"]),
                  "school_p05_p95": band(boot["school"]),
                  "transport_p05_p95": band(boot["transport"])},
    "siting_top": {f: next((r for r in siting if r["facility"] == f), None)
                   for f in ("park", "school", "health")},
    "age_top": age_rows[:5],
    "metro_stations": len(transit["metro"]),
    "bus_stops": len(transit["bus"]),
    "pockets": sum(1 for r in pockets if r["kind"] == "pocket"),
    "splits": sum(1 for r in pockets if r["kind"] == "split"),
    "unnamed_fixes": sum(1 for r in fix_rows if r["issue"] == "بی‌نام"),
    "duplicate_fixes": sum(1 for r in fix_rows if r["issue"] == "تکراری احتمالی"),
    "priority_top": priority_rows[:5],
}
json.dump(summary, open("out/region%s_decision_stats.json" % REGION, "w"),
          ensure_ascii=False, indent=1)
print("decisions:", json.dumps({k: summary[k] for k in
                               ("sensitivity_rows", "metro_stations", "bus_stops",
                                "pockets", "splits", "unnamed_fixes", "duplicate_fixes")},
                              ensure_ascii=False))
print("siting top:", {f: (r["neighbourhood"], r["gain_pop"]) if r else None
                      for f, r in summary["siting_top"].items()})
print("decision outputs written")

"""Population per neighborhood, services per capita, and access distances.

For every place and every building in the district, find the straight-line
distance to the nearest pharmacy, school, park and transport stop, then
aggregate by neighborhood (admin_level 11) and by population.
"""
import csv
import json
import math
import os
from collections import Counter, defaultdict
from datetime import date

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from shapely import wkt
from shapely.geometry import Point, mapping, shape
from shapely.prepared import prep

REGION = os.environ.get("REGION", "1")
REGION_FA = {"22": "۲۲", "1": "۱"}[REGION]
REL_ID = {"22": 6729506, "1": 6728830}[REGION]
DISTRICT_POP = 487508  # census 1395, municipality district 1

# thresholds in meters: inside this distance a service counts as reachable
TH = {"pharmacy": 800, "school": 1000, "park": 1000, "transport": 500}
KINDS = ["pharmacy", "school", "park", "transport"]
KIND_FA = {"pharmacy": "داروخانه", "school": "مدرسه", "park": "پارک",
           "transport": "ایستگاه حمل‌ونقل"}
COL_FA = {"pharmacy": "فاصله تا داروخانه (متر)", "school": "فاصله تا مدرسه (متر)",
          "park": "فاصله تا پارک (متر)", "transport": "فاصله تا ایستگاه حمل‌ونقل (متر)"}

# ---------------------------------------------------------------- numbers
def fa(s):
    return str(s).translate(str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹."))


poly = wkt.loads(open("data/boundary_%s.wkt" % REGION).read())
MINX, MINY, MAXX, MAXY = poly.bounds
LAT0, LON0 = 35.80, 51.46
MX = 111320.0 * math.cos(math.radians(LAT0))
MY = 110574.0


def xy(lon, lat):
    return (lon - LON0) * MX, (lat - LAT0) * MY


# ---------------------------------------------------------------- services
def kind_of(t):
    a = t.get("amenity")
    le = t.get("leisure")
    hw = t.get("highway")
    pt = t.get("public_transport")
    rw = t.get("railway")
    hc = t.get("healthcare")
    if a == "pharmacy" or hc == "pharmacy":
        return "pharmacy"
    if a == "school":
        return "school"
    if le in ("park", "garden"):
        return "park"
    if (hw in ("bus_stop",) or pt in ("platform", "station", "stop_position")
            or rw in ("station", "halt", "subway_entrance", "tram_stop")
            or a in ("bus_station",)):
        return "transport"
    return None


def gname(t):
    return (t.get("name:fa") or t.get("name") or t.get("name:en")
            or t.get("official_name") or "").strip()


svc = {k: [] for k in KINDS}  # list of (x, y, lon, lat, name)
seen = {k: {} for k in KINDS}
DEDUP_M = 120.0
raw = Counter()
for path in ("data/raw_nodes.jsonl", "data/raw_ways.jsonl", "data/raw_relations.jsonl"):
    for line in open(path):
        t = json.loads(line)
        lon, lat = t.get("__lon"), t.get("__lat")
        if lon is None:
            continue
        if not (MINX <= lon <= MAXX and MINY <= lat <= MAXY):
            continue
        k = kind_of(t)
        if not k:
            continue
        if not poly.contains(Point(lon, lat)):
            continue
        raw[k] += 1
        x, y = xy(lon, lat)
        cell = (int(x // DEDUP_M), int(y // DEDUP_M))
        prev = seen[k].get(cell)
        if prev is not None:
            px, py, _, _, pname = svc[k][prev]
            if pname or not gname(t):
                continue
            svc[k][prev] = (x, y, lon, lat, gname(t))
            continue
        seen[k][cell] = len(svc[k])
        svc[k].append((x, y, lon, lat, gname(t)))
print("service points raw:", dict(raw), "deduped:", {k: len(v) for k, v in svc.items()})

# ---------------------------------------------------------------- nearest search
CELL = 500.0
grid = {}
for k in KINDS:
    g = defaultdict(list)
    for i, p in enumerate(svc[k]):
        g[(int(p[0] // CELL), int(p[1] // CELL))].append(i)
    grid[k] = g


def nearest(k, x, y, limit=25000.0):
    g = grid[k]
    pts = svc[k]
    cx, cy = int(x // CELL), int(y // CELL)
    best2, bi = float("inf"), -1
    r, maxr = 0, int(limit // CELL) + 1
    while r <= maxr:
        if r > 0 and (r - 1) * CELL > math.sqrt(best2):
            break
        for i in range(-r, r + 1):
            for j in range(-r, r + 1):
                if max(abs(i), abs(j)) != r:
                    continue
                for idx in g.get((cx + i, cy + j), ()):
                    px, py = pts[idx][0], pts[idx][1]
                    d2 = (px - x) ** 2 + (py - y) ** 2
                    if d2 < best2:
                        best2, bi = d2, idx
        r += 1
    if bi < 0:
        return None, ""
    return math.sqrt(best2), pts[bi][4]


# ---------------------------------------------------------------- areas
areas = json.load(open("data/areas_%s.geojson" % REGION))["features"]
nbs = []
for f in areas:
    p = f["properties"]
    if p.get("level") != "11":
        continue
    geom = shape(f["geometry"])
    nbs.append({"name": p["name"], "osm_id": p["osm_id"], "geom": geom,
                "prep": prep(geom), "area": geom.area})
nbs.sort(key=lambda n: -n["area"])
print("neighborhood polygons:", len(nbs))


def nb_of(lon, lat):
    pt = Point(lon, lat)
    best = None
    for n in nbs:
        if n["prep"].contains(pt) and (best is None or n["area"] < best["area"]):
            best = n
    return best["name"] if best else "بدون محله"


# ---------------------------------------------------------------- population
def norm(s):
    s = str(s)
    for a, b in (("ي", "ی"), ("ك", "ک"), ("آ", "ا"), ("\u200c", ""), (" ", ""), ("-", ""),
                 ("_", ""), ("(", ""), (")", ""), ("‌", "")):
        s = s.replace(a, b)
    return s.strip()


ALIAS = {"دیباجیفرمانیه": "فرمانیه", "شهرکنفتالبرز": "شهرکنفت",
         "شهرکگلها": "دانشگاهگلها"}

pop_file = "data/tehran_mahalat_population.xlsx"
poprows = []
if os.path.exists(pop_file):
    ws = load_workbook(pop_file, data_only=True).worksheets[0]
    for r in ws.iter_rows(min_row=2, values_only=True):
        try:
            d = int(str(r[2]).strip())
            n = str(r[1]).strip()
            p = int(r[3])
        except (TypeError, ValueError):
            continue
        if d == int(REGION):
            poprows.append((n, p))
popmap = {norm(n): p for n, p in poprows}
print("population rows for district:", len(poprows), "total:", sum(p for _, p in poprows))

used = set()
for n in nbs:
    key = norm(n["name"])
    key = ALIAS.get(key, key)
    if key in popmap:
        n["pop"] = popmap[key]
        n["pop_src"] = "آمار محله (نزدیک ۱۳۹۵)"
        used.add(key)
    else:
        # no published figure: estimate via GHS-POP (stored in pop_model)
        n["pop"] = None
        n["pop_src"] = "بدون آمار جمعیت (برآورد GHS-POP)"
left_pop = [(k, v) for k, v in popmap.items() if k not in used]
left_nb = [n for n in nbs if n["pop"] is None]
print("neighbourhoods without population:", [n["name"] for n in left_nb])
print("unmatched population rows:", [k for k, _ in left_pop])
print("population matched to polygons:", sum(n["pop"] or 0 for n in nbs))

# ---------------------------------------------------------------- model population
# GHS-POP R2023A 100 m grid, summed inside each polygon and scaled to the census
# total of the district. It is an estimate, so it never enters the official ranking.
RASTER_GHS = "data/ghs_pop_irn.tif"
RASTER_WP = "data/worldpop_irn_2020.tif"
model_note = ""
for n in nbs:
    n["pop_model"] = ""
if os.path.exists(RASTER_GHS):
    try:
        import numpy as np
        import rasterio
        from rasterio.mask import mask
        from rasterio.warp import transform_geom

        sums = []
        with rasterio.open(RASTER_GHS) as ds:
            for n in nbs:
                geom = transform_geom("EPSG:4326", ds.crs, mapping(n["geom"]))
                arr, _ = mask(ds, [geom], crop=True, nodata=ds.nodata, all_touched=False)
                a = arr[0]
                valid = (a != ds.nodata) & np.isfinite(a)
                sums.append(float(a[valid].sum()))
        total = float(sum(sums))
        scale = DISTRICT_POP / total if total else 0.0
        for i, n in enumerate(nbs):
            n["pop_model"] = int(round(sums[i] * scale)) if sums[i] > 0 else ""
        pairs = [(n["pop"], n["pop_model"]) for n in nbs if n["pop"] and n["pop_model"]]
        errs = sorted(abs(m - p) / float(p) for p, m in pairs)
        close = sum(1 for e in errs if e <= 0.3)
        model_note = ("جمعیت هر چندضلعی با شبکه ۱۰۰ متری GHS-POP R2023A (۲۰۲۵) حساب شد و به جمعیت "
                      "منطقه در سرشماری ۱۳۹۵ مقیاس شد. این عدد برآورد است. برای %d محله‌ای که "
                      "آمار رسمی دارند، میانه خطای مطلق %d٪ شد و در %d محله از %d محله خطا "
                      "کمتر از ۳۰٪ بود."
                      % (len(pairs), round(100 * errs[len(errs) // 2]) if errs else 0,
                         close, len(pairs)))
        print("model population ready;", model_note.splitlines()[0])
    except Exception as exc:  # raster is optional
        print("model population skipped:", exc)
elif os.path.exists(RASTER_WP):
    try:
        import numpy as np
        import rasterio
        from rasterio.features import rasterize
        from rasterio.windows import from_bounds

        with rasterio.open(RASTER_WP) as ds:
            win = from_bounds(MINX, MINY, MAXX, MAXY, ds.transform)
            band = ds.read(1, window=win, boundless=True, masked=True).astype("float64")
            tr = ds.window_transform(win)
        arr = np.nan_to_num(band.filled(0), nan=0.0, posinf=0.0, neginf=0.0)
        arr[arr < 0] = 0.0
        ids = rasterize([(n["geom"], i + 1) for i, n in enumerate(nbs)],
                        out_shape=arr.shape, transform=tr, fill=0, dtype="int32")
        sums = np.bincount(ids.ravel(), weights=arr.ravel(), minlength=len(nbs) + 1)
        total = float(arr.sum())
        scale = DISTRICT_POP / total if total else 0.0
        for i, n in enumerate(nbs):
            n["pop_model"] = int(round(sums[i + 1] * scale)) if sums[i + 1] > 0 else ""
        pairs = [(n["pop"], n["pop_model"]) for n in nbs if n["pop"] and n["pop_model"]]
        errs = sorted(abs(m - p) / float(p) for p, m in pairs)
        close = sum(1 for e in errs if e <= 0.3)
        model_note = ("جمعیت هر چندضلعی با شبکه ۱۰۰ متری WorldPop ۲۰۲۰ حساب شد و به جمعیت "
                      "منطقه در سرشماری ۱۳۹۵ مقیاس شد. این عدد برآورد است. برای %d محله‌ای که "
                      "آمار رسمی دارند، میانه خطای مطلق %d٪ شد و در %d محله از %d محله خطا "
                      "کمتر از ۳۰٪ بود."
                      % (len(pairs), round(100 * errs[len(errs) // 2]) if errs else 0,
                         close, len(pairs)))
        print("model population ready;", model_note.splitlines()[0])
    except Exception as exc:  # raster is optional
        print("model population skipped:", exc)

# ---------------------------------------------------------------- POIs
pois = list(csv.DictReader(open("out/region%s_pois.csv" % REGION, encoding="utf-8-sig")))
buildings = list(csv.DictReader(open("out/region%s_buildings.csv" % REGION, encoding="utf-8-sig")))

# service counts per neighborhood
svc_by_nb = defaultdict(Counter)
for k in KINDS:
    for p in svc[k]:
        svc_by_nb[nb_of(p[2], p[3])][k] += 1

# distances for each named place
rows = []
for r in pois:
    lon, lat = float(r["lon"]), float(r["lat"])
    x, y = xy(lon, lat)
    rec = {"name": r["name"], "group": r["group"], "category": r["category"],
           "lat": r["lat"], "lon": r["lon"], "neighbourhood": nb_of(lon, lat),
           "osm_id": r["osm_id"]}
    far = 0
    for k in KINDS:
        d, nm = nearest(k, x, y)
        rec["dist_" + k] = int(round(d)) if d is not None else ""
        rec["near_" + k] = nm
        if d is None or d > TH[k]:
            far += 1
    rec["worst_dist"] = max([rec["dist_" + k] for k in KINDS if rec["dist_" + k] != ""] or [""])
    rec["no_access"] = "بله" if far == 4 else "خیر"
    rec["out_of_reach"] = far
    rows.append(rec)

# distances for each building
brows = []
for r in buildings:
    lon, lat = float(r["lon"]), float(r["lat"])
    x, y = xy(lon, lat)
    rec = {"name": r["name"], "neighbourhood": nb_of(lon, lat),
           "lat": r["lat"], "lon": r["lon"], "osm_id": r["osm_id"]}
    far = 0
    for k in KINDS:
        d, _ = nearest(k, x, y)
        rec["dist_" + k] = int(round(d)) if d is not None else ""
        if d is None or d > TH[k]:
            far += 1
    rec["no_access"] = "بله" if far == 4 else "خیر"
    rec["out_of_reach"] = far
    brows.append(rec)

# neighborhood aggregates from buildings
by_nb = defaultdict(list)
for b in brows:
    by_nb[b["neighbourhood"]].append(b)


def med(v):
    v = sorted(v)
    if not v:
        return ""
    m = len(v) // 2
    return v[m] if len(v) % 2 else int(round((v[m - 1] + v[m]) / 2))


poi_by_nb = Counter(r["neighbourhood"] for r in rows)
for n in nbs:
    bs = by_nb.get(n["name"], [])
    n["buildings"] = len(bs)
    for k in KINDS:
        vals = [b["dist_" + k] for b in bs if b["dist_" + k] != ""]
        n["med_" + k] = med(vals)
        n[k] = svc_by_nb[n["name"]][k]
    n["svc_total"] = sum(n[k] for k in KINDS)
    n["no_access"] = sum(1 for b in bs if b["no_access"] == "بله")
    n["no_access_pct"] = round(100.0 * n["no_access"] / len(bs), 1) if bs else ""
    n["limited"] = sum(1 for b in bs if b["out_of_reach"] >= 2)
    n["limited_pct"] = round(100.0 * n["limited"] / len(bs), 1) if bs else ""
    n["pois"] = poi_by_nb[n["name"]]
    n["per10k_pois"] = round(n["pois"] * 10000.0 / n["pop"], 1) if n["pop"] else ""
    n["per10k"] = round(n["svc_total"] * 10000.0 / n["pop"], 1) if n["pop"] else ""
    for k in KINDS:
        n["per10k_" + k] = round(n[k] * 10000.0 / n["pop"], 1) if n["pop"] else ""
    n["density"] = round(n["pop"] / (n["area"] * 111.32 * 111.32 * 0.81), 0) if n["pop"] else ""

# ---------------------------------------------------------------- CSV out
PCOLS = (["name", "neighbourhood", "group", "category", "lat", "lon"]
         + ["dist_" + k for k in KINDS] + ["near_" + k for k in KINDS]
         + ["worst_dist", "out_of_reach", "no_access", "osm_id"])
with open("out/region%s_access_points.csv" % REGION, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=PCOLS, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)

BCOLS2 = (["name", "neighbourhood", "lat", "lon"]
          + ["dist_" + k for k in KINDS] + ["out_of_reach", "no_access", "osm_id"])
with open("out/region%s_access_buildings.csv" % REGION, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=BCOLS2, extrasaction="ignore")
    w.writeheader()
    for r in brows:
        w.writerow(r)

NCOLS = (["name", "pop", "pop_src", "pop_model", "density", "area_km2", "buildings", "pois"]
         + KINDS + ["svc_total", "per10k", "per10k_pois"]
         + ["per10k_" + k for k in KINDS]
         + ["med_" + k for k in KINDS]
         + ["limited", "limited_pct", "no_access", "no_access_pct"])
with open("out/region%s_neighbourhoods.csv" % REGION, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=NCOLS, extrasaction="ignore")
    w.writeheader()
    for n in sorted(nbs, key=lambda n: -(n["pop"] or 0)):
        w.writerow({"name": n["name"], "pop": n["pop"] or "", "pop_src": n["pop_src"],
                    "pop_model": n["pop_model"],
                    "density": n["density"], "area_km2": round(n["area"] * 111.32 * 111.32 * 0.81, 3),
                    "buildings": n["buildings"], "pois": n["pois"],
                    "svc_total": n["svc_total"],
                    "per10k": n["per10k"], "per10k_pois": n["per10k_pois"],
                    "limited": n["limited"], "limited_pct": n["limited_pct"],
                    "no_access": n["no_access"], "no_access_pct": n["no_access_pct"],
                    **{k: n[k] for k in KINDS},
                    **{"per10k_" + k: n["per10k_" + k] for k in KINDS},
                    **{"med_" + k: n["med_" + k] for k in KINDS}})
print("access CSVs written")

# ---------------------------------------------------------------- summary numbers
stats = {}
for k in KINDS:
    v = [r["dist_" + k] for r in rows if r["dist_" + k] != ""]
    stats[k] = {"median": med(v), "mean": int(round(sum(v) / len(v))) if v else 0,
                "out": sum(1 for r in rows if r["dist_" + k] == "" or r["dist_" + k] > TH[k])}
nb_no = [n for n in nbs if n["pop"]]
stats["no_access_pois"] = sum(1 for r in rows if r["no_access"] == "بله")
stats["no_access_buildings"] = sum(1 for b in brows if b["no_access"] == "بله")
stats["limited_buildings"] = sum(1 for b in brows if b["out_of_reach"] >= 2)
stats["one_gap_buildings"] = sum(1 for b in brows if b["out_of_reach"] >= 1)
stats["totals"] = {k: len(svc[k]) for k in KINDS}
stats["pop"] = sum(n["pop"] or 0 for n in nbs)
stats["pop_total"] = sum(p for _, p in poprows) if poprows else DISTRICT_POP
stats["no_pop"] = len(left_nb)
stats["med_all"] = med([r["worst_dist"] for r in rows if r["worst_dist"] != ""])
for k in KINDS:
    print(k, stats[k], "threshold", TH[k])
print("POIs with no access:", stats["no_access_pois"], "of", len(rows))
print("buildings with no access:", stats["no_access_buildings"], "of", len(brows))

# ---------------------------------------------------------------- Excel
HDR = {"name": "نام", "neighbourhood": "محله", "group": "گروه", "category": "نوع",
       "lat": "عرض جغرافیایی", "lon": "طول جغرافیایی", "pop": "جمعیت",
       "pop_src": "منبع جمعیت", "density": "تراکم (نفر بر کیلومترمربع)",
       "area_km2": "مساحت (کیلومترمربع)", "buildings": "تعداد ساختمان",
       "svc_total": "مجموع ۴ خدمت", "per10k": "۴ خدمت به ازای ۱۰ هزار نفر",
       "pois": "همه مکان‌های دارای نام", "per10k_pois": "مکان دارای نام به ازای ۱۰ هزار نفر",
       "limited": "ساختمان با ۲ خدمت دور یا بیشتر",
       "limited_pct": "درصد ساختمان کم‌به‌دسترسی",
       "no_access": "بدون دسترسی", "no_access_pct": "درصد بدون دسترسی",
       "worst_dist": "دورترین فاصله از ۴ خدمت (متر)", "out_of_reach": "تعداد خدمت خارج از دسترس",
       "osm_id": "شناسه OSM"}
for k in KINDS:
    HDR["dist_" + k] = COL_FA[k]
    HDR["near_" + k] = "نزدیک‌ترین " + KIND_FA[k]
    HDR["per10k_" + k] = KIND_FA[k] + " به ازای ۱۰ هزار نفر"
    HDR["med_" + k] = "میانه فاصله تا " + KIND_FA[k] + " (متر)"

HEAD_FILL = PatternFill("solid", fgColor="1F4E78")
HEAD_FONT = Font(color="FFFFFF", bold=True, size=11)


def put_sheet(wb, title, cols, data):
    ws = wb.create_sheet(title[:31])
    ws.sheet_view.rightToLeft = True
    ws.freeze_panes = "A2"
    for i, c in enumerate(cols, 1):
        cell = ws.cell(row=1, column=i, value=HDR.get(c, c))
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = 26 if c == "name" else 16
    for r_i, rec in enumerate(data, 2):
        for c_i, c in enumerate(cols, 1):
            ws.cell(row=r_i, column=c_i, value=rec.get(c, ""))
    ws.auto_filter.ref = "A1:%s%d" % (get_column_letter(len(cols)), len(data) + 1)


wb = Workbook()
wb.remove(wb.active)
ws = wb.create_sheet("خلاصه")
ws.sheet_view.rightToLeft = True
ws.column_dimensions["A"].width = 52
ws.column_dimensions["B"].width = 22
ws["A1"] = "جمعیت، خدمات و دسترسی — منطقه %s تهران" % REGION_FA
ws["A1"].font = Font(bold=True, size=15, color="1F4E78")
ws.merge_cells("A1:B1")
info = [("تاریخ", date.today().isoformat())]
info.append(("منبع جمعیت", "آمار محله‌های شهرداری تهران (نزدیک سرشماری ۱۳۹۵)"))
info.append(("جمعیت منطقه (آمار شهرداری)", stats["pop_total"]))
info.append(("جمعیت محله‌های دارای آمار", stats["pop"]))
info.append(("محله‌های بدون آمار جمعیت", stats["no_pop"]))
for k in KINDS:
    info.append(("میانه فاصله تا " + KIND_FA[k] + " (متر)", stats[k]["median"]))
    info.append(("حد دسترسی " + KIND_FA[k] + " (متر)", TH[k]))
    info.append(("مکان با " + KIND_FA[k] + " دورتر از حد", stats[k]["out"]))
info.append(("مکان‌های دارای نام بدون دسترسی به هر ۴ خدمت", stats["no_access_pois"]))
info.append(("ساختمان‌های بدون دسترسی به هر ۴ خدمت", stats["no_access_buildings"]))
info.append(("ساختمان با ۲ خدمت دور یا بیشتر", stats["limited_buildings"]))
for i, (k, v) in enumerate(info, 3):
    ws.cell(row=i, column=1, value=k).font = Font(bold=True)
    ws.cell(row=i, column=2, value=v)

put_sheet(wb, "محله‌ها و جمعیت", NCOLS, sorted(nbs, key=lambda n: -(n["pop"] or 0)))
put_sheet(wb, "دسترسی مکان‌ها", PCOLS, rows)
put_sheet(wb, "ساختمان‌های کم‌به‌دسترسی", BCOLS2,
          [b for b in brows if b["out_of_reach"] >= 2])
wb.save("out/region%s_access.xlsx" % REGION)
print("xlsx sheets:", wb.sheetnames)

# ---------------------------------------------------------------- report
def fnum(v):
    return "{:,}".format(v) if isinstance(v, int) else v


ranked = sorted([n for n in nbs if n["pop"]], key=lambda n: -(n["per10k"] or 0))
nb_rows = "".join(
    "<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
    "<td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
    % (i, n["name"], fnum(n["pop"]), n["pois"], n["per10k_pois"] or "—",
       fnum(n["svc_total"]), n["per10k"] or "—",
       n["med_pharmacy"], n["med_school"], n["med_park"], n["med_transport"],
       n["limited_pct"] if n["limited_pct"] != "" else "—")
    for i, n in enumerate(ranked, 1))

est = sorted([n for n in nbs if not n["pop"]], key=lambda n: -n["svc_total"])
est_rows = "".join(
    "<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
    "<td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
    % (i, n["name"], round(n["area"] * 111.32 * 111.32 * 0.81, 2),
       fnum(n["pop_model"]) if n["pop_model"] else "—", n["buildings"],
       n["svc_total"], n["med_pharmacy"], n["med_school"], n["med_park"],
       n["med_transport"])
    for i, n in enumerate(est, 1))

gap_rows = "".join(
    "<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
    % (i, n["name"] + ("" if n["pop"] else "*"),
       fnum(n["pop"]) if n["pop"] else "—", n["per10k"] or "—", n["limited"],
       n["limited_pct"] if n["limited_pct"] != "" else "—")
    for i, n in enumerate(sorted(nbs, key=lambda n: -(n["limited_pct"] or 0))[:10], 1))

worst = sorted([r for r in rows if r["out_of_reach"] >= 2],
               key=lambda r: -(r["worst_dist"] or 0))[:20]
worst_rows = "".join(
    "<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
    % (i, r["name"], r["neighbourhood"], r["dist_pharmacy"], r["dist_school"],
       r["dist_park"], r["dist_transport"]) for i, r in enumerate(worst, 1))

report = """<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>جمعیت و دسترسی به خدمات — منطقه {rfa} تهران</title>
<style>
body{{font-family:Tahoma,sans-serif;max-width:1050px;margin:0 auto;padding:24px;line-height:1.9;color:#222}}
h1{{color:#1f4e78;border-bottom:3px solid #1f4e78;padding-bottom:8px}}
h2{{color:#1f4e78;margin-top:30px}}
table{{width:100%;border-collapse:collapse;font-size:12.5px;margin:12px 0}}
th{{background:#1f4e78;color:#fff;padding:7px;text-align:right}}
td{{padding:6px 7px;border-bottom:1px solid #e3e3e3}}
tr:nth-child(even){{background:#f7f9fc}}
.kpi{{display:flex;flex-wrap:wrap;gap:12px;margin:18px 0}}
.kpi div{{background:#eef3f9;border-right:4px solid #1f4e78;padding:10px 14px;border-radius:4px;min-width:170px}}
.kpi b{{display:block;font-size:21px;color:#1f4e78}}
.note{{background:#fff8e1;border-right:4px solid #f0ad4e;padding:12px 16px;border-radius:4px}}
</style></head><body>
<h1>جمعیت، خدمات و دسترسی — منطقه {rfa} تهران</h1>
<p>تاریخ: {date} — منبع مکان‌ها: OpenStreetMap — منبع جمعیت: آمار محله‌های شهرداری تهران</p>
<div class="kpi">
<div><b>{pop:,}</b>جمعیت منطقه</div>
<div><b>{nph}</b>داروخانه</div><div><b>{nsc}</b>مدرسه</div>
<div><b>{npk}</b>پارک</div><div><b>{ntr}</b>ایستگاه حمل‌ونقل</div>
<div><b>{na}</b>ساختمان کم‌به‌دسترسی</div>
<div><b>{no_pop}</b>محله بدون آمار جمعیت</div>
</div>
<h2>۱. روش کار</h2>
<p>مرز محله‌ها از OpenStreetMap گرفته شد. جمعیت هر محله از آمار محله‌های شهرداری تهران
(نزدیک سرشماری ۱۳۹۵) اضافه شد. تعداد هر خدمت با شمارش نقاط داخل هر محله به دست آمد
و بر جمعیت همان محله تقسیم شد (تعداد به ازای ۱۰ هزار نفر).</p>
<p>فاصله‌ها خط مستقیم و بر حسب متر است. برای هر مکان و هر ساختمان، نزدیک‌ترین
داروخانه، مدرسه، پارک و ایستگاه حمل‌ونقل پیدا شد. حد دسترسی: داروخانه {th_ph} متر،
مدرسه {th_sc} متر، پارک {th_pk} متر، ایستگاه {th_tr} متر. «بدون دسترسی» یعنی
هر چهار خدمت دورتر از این حد باشند.</p>
<h2>۲. فاصله معمول تا خدمات</h2>
<table><tr><th>خدمت</th><th>میانه فاصله (متر)</th><th>میانگین (متر)</th>
<th>حد دسترسی (متر)</th><th>مکان با خدمت دورتر از حد</th></tr>
{svc_rows}
</table>
<p>{none_txt}</p>
<table><tr><th>تعداد خدمت دور از دسترس</th><th>ساختمان</th></tr>{reach_rows}</table>
<h2>۳. خدمات به ازای جمعیت، به تفکیک محله</h2>
<p>ترتیب بر اساس تعداد خدمت به ازای ۱۰ هزار نفر است. فقط محله‌هایی در این جدول هستند
که آمار جمعیت رسمی دارند ({n_ranked} محله).</p>
<table><tr><th>#</th><th>محله</th><th>جمعیت</th><th>مکان دارای نام</th>
<th>مکان به ازای ۱۰ هزار نفر</th><th>مجموع ۴ خدمت</th><th>۴ خدمت به ازای ۱۰ هزار نفر</th>
<th>میانه فاصله داروخانه</th><th>مدرسه</th><th>پارک</th><th>ایستگاه</th>
<th>درصد ساختمان کم‌به‌دسترسی</th></tr>
{nb_rows}
</table>
<h2>۳ب. محله‌های بدون آمار جمعیت</h2>
<p>این {no_pop} محله در آمار محله‌های شهرداری نبودند. جمعیت رسمی ندارند و در
رتبه‌بندی سرانه نیستند. ستون «برآورد مدل» از شبکه جمعیت GHS-POP R2023A آمده است. این عدد
برآورد است، نه آمار، و برای مقایسه نسبی است.</p>
<table><tr><th>#</th><th>محله</th><th>مساحت (کیلومترمربع)</th><th>برآورد مدل</th><th>ساختمان</th>
<th>مجموع ۴ خدمت</th><th>میانه فاصله داروخانه</th><th>مدرسه</th><th>پارک</th>
<th>ایستگاه</th></tr>
{est_rows}
</table>
<h2>۴. محله‌های ضعیف‌تر در دسترسی</h2>
<p>معیار: درصد ساختمان‌هایی که به ۲ خدمت یا بیشتر دورتر از حد دسترسی دارند.
این جدول به جمعیت نیاز ندارد. ستاره (*) یعنی آمار جمعیت آن محله در دست نیست.</p>
<table><tr><th>#</th><th>محله</th><th>جمعیت</th><th>۴ خدمت به ازای ۱۰ هزار نفر</th>
<th>ساختمان کم‌به‌دسترسی</th><th>درصد</th></tr>
{gap_rows}
</table>
<h2>۵. نمونه مکان‌های کم‌به‌دسترسی</h2>
<p>۲۰ مکانی که به ۲ خدمت یا بیشتر دور از دسترس دارند و دورترین فاصله را دارند.</p>
<table><tr><th>#</th><th>نام مکان</th><th>محله</th><th>داروخانه</th><th>مدرسه</th>
<th>پارک</th><th>ایستگاه</th></tr>
{worst_rows}
</table>
<h2>۶. محدودیت‌ها</h2>
<div class="note">
<p>فاصله خط مستقیم است، نه مسیر پیاده‌روی. در شیب‌های منطقه ۱ فاصله واقعی بیشتر است.</p>
<p>{no_pop} محله (الهیه، اقدسیه، شهرک قائم، صاحبقرانیه، زرگنده) در آمار محله‌های
شهرداری نبودند. برای آنها جمعیت با مدل GHS-POP برآورد شده است (ستون «برآورد مدل»). این عدد
برآورد است، نه آمار رسمی. از رتبه‌بندی سرانه بیرون هستند و در نقشه خاکستری نشان داده می‌شوند.</p>
<p>{model_note}</p>
<p>دو محله اراج و کوهسار در آمار شهرداری جمعیت دارند، ولی در مرز OpenStreetMap
چندضلعی جدا ندارند. جمعیتشان در جمع کل منطقه هست، ولی به هیچ محله‌ای نسبت داده نشد.</p>
<p>پوشش OpenStreetMap کامل نیست. اگر خدمتی در نقشه ثبت نشده باشد، فاصله بیشتر از واقع
نشان داده می‌شود.</p>
</div>
<h2>۷. فایل‌های خروجی</h2>
<table>
<tr><th>فایل</th><th>محتوا</th></tr>
<tr><td>region{r}_access_points.csv</td><td>فاصله هر مکان دارای نام تا ۴ خدمت</td></tr>
<tr><td>region{r}_access_buildings.csv</td><td>فاصله هر ساختمان تا ۴ خدمت</td></tr>
<tr><td>region{r}_neighbourhoods.csv</td><td>جمعیت و خدمات هر محله</td></tr>
<tr><td>region{r}_access.xlsx</td><td>همه جدول‌ها در یک فایل اکسل</td></tr>
<tr><td>region{r}_access_map.html</td><td>نقشه خدمات به ازای جمعیت و نقاط بدون دسترسی</td></tr>
</table>
</body></html>""".format(
    rfa=REGION_FA, r=REGION, date=date.today().isoformat(), pop=stats["pop_total"],
    no_pop=stats["no_pop"], n_ranked=len(ranked), est_rows=est_rows,
    model_note=model_note,
    nph=stats["totals"]["pharmacy"], nsc=stats["totals"]["school"],
    npk=stats["totals"]["park"], ntr=stats["totals"]["transport"],
    na=stats["limited_buildings"],
    none_txt=("هیچ مکان دارای نامی از هر چهار خدمت دور نیست. "
              "%d ساختمان هم از هر چهار خدمت دور است. "
              "گلوگاه اصلی ایستگاه حمل‌ونقل است: %d مکان بیش از %d متر تا ایستگاه فاصله دارند."
              % (stats["no_access_buildings"], stats["transport"]["out"], TH["transport"])),
    reach_rows="".join("<tr><td>%s خدمت</td><td>%s</td></tr>" % (i, n)
                       for i, n in sorted(Counter(b["out_of_reach"] for b in brows).items())),
    th_ph=TH["pharmacy"], th_sc=TH["school"], th_pk=TH["park"], th_tr=TH["transport"],
    svc_rows="".join(
        "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
        % (KIND_FA[k], stats[k]["median"], stats[k]["mean"], TH[k], stats[k]["out"])
        for k in KINDS),
    nb_rows=nb_rows, gap_rows=gap_rows, worst_rows=worst_rows)
open("out/region%s_access_report.html" % REGION, "w", encoding="utf-8").write(report)

# ---------------------------------------------------------------- map
features = []
for n in nbs:
    f = next(x for x in areas if x["properties"]["name"] == n["name"]
             and x["properties"]["level"] == "11")
    features.append({"type": "Feature", "geometry": f["geometry"],
                     "properties": {"name": n["name"], "pop": n["pop"] or 0,
                                    "known": bool(n["pop"]),
                                    "model": n["pop_model"] or 0,
                                    "per10k": n["per10k"] or 0, "svc": n["svc_total"],
                                    "ph": n["pharmacy"], "sc": n["school"],
                                    "pk": n["park"], "tr": n["transport"],
                                    "src": n["pop_src"],
                                    "na": n["no_access_pct"]}})
na_pts = [[float(b["lat"]), float(b["lon"]), b["neighbourhood"], b["dist_pharmacy"],
           b["dist_school"], b["dist_park"], b["dist_transport"]] for b in brows
          if b["out_of_reach"] >= 2]
boundary = json.load(open("data/boundary_%s.geojson" % REGION))
map_html = """<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>دسترسی به خدمات — منطقه {rfa} تهران</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>
body{{margin:0;font-family:Tahoma,sans-serif;background:#f5f6f8}}
#head{{padding:10px 16px;background:#1f4e78;color:#fff}}
#bar{{padding:8px 16px;background:#fff;border-bottom:1px solid #ddd;font-size:12px}}
#map{{height:calc(100vh - 140px)}}
.pop{{font-size:12px;line-height:1.7}}
.lg span{{display:inline-block;width:12px;height:12px;margin-left:4px;border-radius:2px}}
</style></head><body>
<div id="head"><b>خدمات به ازای جمعیت — منطقه {rfa} تهران</b> &nbsp;|&nbsp; نقشه پایه: Esri</div>
<div id="bar" class="lg">رنگ محله = ۴ خدمت به ازای ۱۰ هزار نفر:
<span style="background:#1a9850"></span>بیش از ۴۵
<span style="background:#91cf60"></span>۱۸ تا ۴۵
<span style="background:#fee08b"></span>۱۲ تا ۱۸
<span style="background:#fc8d59"></span>۸ تا ۱۲
<span style="background:#d73027"></span>کمتر از ۸
<span style="background:#cccccc"></span>بدون آمار جمعیت
&nbsp;|&nbsp; <span style="background:#8b0000;border-radius:50%"></span>ساختمان با ۲ خدمت دور یا بیشتر
</div>
<div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
var NB={nb}, NA={na}, BD={bd};
var map=L.map('map').setView({center},13);
L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{{z}}/{{y}}/{{x}}',{{maxZoom:19,attribution:'Tiles &copy; Esri &mdash; Source: Esri, HERE, Garmin, USGS, Intermap, INCREMENT P, NRCan, Esri Japan, METI, Esri China (Hong Kong), Esri Korea, Esri (Thailand), NGCC, &copy; OpenStreetMap contributors, and the GIS User Community'}}).addTo(map);
function col(v,k){{if(!k)return '#cccccc';return v>45?'#1a9850':v>18?'#91cf60':v>12?'#fee08b':v>8?'#fc8d59':'#d73027';}}
L.geoJSON(NB,{{style:function(f){{return {{color:'#666',weight:1,fillColor:col(f.properties.per10k,f.properties.known),fillOpacity:.55}};}},
onEachFeature:function(f,l){{var p=f.properties;var pop=p.known?'جمعیت: '+p.pop.toLocaleString():'جمعیت رسمی: نامعلوم (در رتبه‌بندی سرانه نیست)'+(p.model?' — برآورد مدل: '+p.model.toLocaleString():'');
var per=p.known?'به ازای ۱۰ هزار نفر: '+p.per10k:'سرانه: محاسبه نشده';
l.bindPopup('<div class="pop"><b>'+p.name+'</b><br>'+pop+'<br>مجموع ۴ خدمت: '+p.svc+'<br>'+per+'<br>داروخانه: '+p.ph+' — مدرسه: '+p.sc+'<br>پارک: '+p.pk+' — ایستگاه: '+p.tr+'<br>ساختمان کم‌به‌دسترسی: '+p.na+'%</div>');}}}}).addTo(map);
var bdl=L.geoJSON(BD,{{style:{{color:'#c0392b',weight:3,fill:false,dashArray:'6 4'}}}}).addTo(map);
map.fitBounds(bdl.getBounds());
var nm=L.layerGroup();
NA.forEach(function(d){{L.circleMarker([d[0],d[1]],{{radius:3,color:'#8b0000',weight:0,fillColor:'#8b0000',fillOpacity:.7}}).bindPopup('<div class="pop">'+d[2]+'<br>داروخانه: '+d[3]+' م<br>مدرسه: '+d[4]+' م<br>پارک: '+d[5]+' م<br>ایستگاه: '+d[6]+' م</div>').addTo(nm);}});
nm.addTo(map);
</script></body></html>""".format(
    rfa=REGION_FA, nb=json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False),
    na=json.dumps(na_pts), bd=json.dumps(boundary, ensure_ascii=False),
    center=json.dumps([35.8027, 51.46225]))
open("out/region%s_access_map.html" % REGION, "w", encoding="utf-8").write(map_html)
print("report + map written")

# ---------------------------------------------------------------- main map layer
geo = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "geometry": mapping(n["geom"]),
     "properties": {"name": n["name"], "pop": n["pop"] or 0, "known": bool(n["pop"]),
                    "model": n["pop_model"] or 0, "per10k": n["per10k"] or 0,
                    "svc": n["svc_total"], "ph": n["pharmacy"], "sc": n["school"],
                    "pk": n["park"], "tr": n["transport"],
                    "na": n["no_access_pct"]}} for n in nbs]}
json.dump(geo, open("out/region%s_neighbourhoods.geojson" % REGION, "w", encoding="utf-8"),
          ensure_ascii=False)

MAIN = "out/region%s_map.html" % REGION
if os.path.exists(MAIN):
    html = open(MAIN, encoding="utf-8").read()
    if "pop-layer" not in html:
        block = """<!-- pop-layer -->
<div id="poplegend" style="position:fixed;bottom:10px;left:10px;z-index:999;background:rgba(255,255,255,.95);border:1px solid #ccc;border-radius:4px;padding:8px 10px;font-family:Tahoma,sans-serif;font-size:12px;direction:rtl;line-height:1.8">
<b>جمعیت محله‌ها</b><br>
<span style="display:inline-block;width:12px;height:12px;background:#1a9850"></span> بیش از ۴۵ خدمت به ازای ۱۰ هزار نفر<br>
<span style="display:inline-block;width:12px;height:12px;background:#91cf60"></span> ۱۸ تا ۴۵<br>
<span style="display:inline-block;width:12px;height:12px;background:#fee08b"></span> ۱۲ تا ۱۸<br>
<span style="display:inline-block;width:12px;height:12px;background:#fc8d59"></span> ۸ تا ۱۲<br>
<span style="display:inline-block;width:12px;height:12px;background:#d73027"></span> کمتر از ۸<br>
<span style="display:inline-block;width:12px;height:12px;background:#cccccc"></span> بدون آمار رسمی جمعیت
</div>
<script>
(function(){
  if (typeof map === 'undefined') return;
  map.createPane('nbpop');
  map.getPane('nbpop').style.zIndex = 410;
  function col(v,k){ if(!k) return '#cccccc'; return v>45?'#1a9850':v>18?'#91cf60':v>12?'#fee08b':v>8?'#fc8d59':'#d73027'; }
  fetch('region%s_neighbourhoods.geojson').then(function(r){return r.json();}).then(function(g){
    L.geoJSON(g,{pane:'nbpop',
      style:function(f){var p=f.properties;return {color:'#555',weight:1,fillColor:col(p.per10k,p.known),fillOpacity:0.45};},
      onEachFeature:function(f,l){var p=f.properties;
        var pop=p.known?('جمعیت: '+p.pop.toLocaleString()):('جمعیت رسمی: نامعلوم'+(p.model?(' — برآورد مدل: '+p.model.toLocaleString()):''));
        l.bindPopup('<div style="font-family:Tahoma;font-size:12px;direction:rtl;line-height:1.8"><b>'+p.name+'</b><br>'+pop+'<br>مجموع ۴ خدمت: '+p.svc+'<br>به ازای ۱۰ هزار نفر: '+(p.known?p.per10k:'—')+'<br>داروخانه: '+p.ph+' — مدرسه: '+p.sc+'<br>پارک: '+p.pk+' — ایستگاه: '+p.tr+'<br>ساختمان کم‌به‌دسترسی: '+p.na+'%%</div>');
      }}).addTo(map);
  });
})();
</script>
""" % REGION
        html = html.replace("</body>", block + "</body>")
        open(MAIN, "w", encoding="utf-8").write(html)
        print("population layer added to main map")

json.dump({k: stats[k] for k in KINDS} | {"pop": stats["pop"],
          "pop_total": stats["pop_total"], "no_pop": stats["no_pop"],
          "no_access_pois": stats["no_access_pois"],
          "no_access_buildings": stats["no_access_buildings"],
          "thresholds": TH, "neighbourhoods": len(nbs)},
          open("out/access_stats.json", "w"), ensure_ascii=False, indent=1)

# ---------------------------------------------------------------- run downstream steps
# 09_access.py builds the base report and maps. 11_network.py adds street-network
# distances, 12_service_gap.py adds service-gap/equity layers, and
# 13_walk_vulnerability.py adds walking quality, routes and vulnerability weights.
# Run them here so a single rerun of 09 keeps every section and map layer.
if __name__ == "__main__":
    import subprocess
    import sys

    _root = os.path.dirname(os.path.abspath(__file__))
    for _script in ("11_network.py", "12_service_gap.py", "13_walk_vulnerability.py",
                    "14_decision_support.py", "15_atlas_dashboard.py"):
        _path = os.path.join(_root, _script)
        if os.path.exists(_path):
            print("running", _script)
            subprocess.run([sys.executable, _path], cwd=_root,
                          env=os.environ, check=True)

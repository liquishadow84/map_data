"""Street-network distances to the four services.

09_access.py measures straight-line distance. This script builds a walking
graph from the OpenStreetMap road and path geometry, runs one multi-source
Dijkstra per service, and measures distance along the network for every named
place and every building. The straight-line number stays in the output so the
two can be compared.
"""
import csv
import json
import math
import os
import os.path
from collections import defaultdict
from datetime import date
from heapq import heappop, heappush

from shapely import wkt
from shapely.geometry import Point
from shapely.prepared import prep

REGION = os.environ.get("REGION", "1")
REGION_FA = {"22": "۲۲", "1": "۱"}[REGION]

TH = {"pharmacy": 800, "school": 1000, "park": 1000, "transport": 500}
KINDS = ["pharmacy", "school", "park", "transport"]
KIND_FA = {"pharmacy": "داروخانه", "school": "مدرسه", "park": "پارک",
           "transport": "ایستگاه حمل‌ونقل"}
WALK = {"residential", "tertiary", "secondary", "footway", "service", "trunk",
        "primary", "living_street", "trunk_link", "unclassified", "pedestrian",
        "path", "tertiary_link", "steps", "track", "secondary_link", "primary_link"}
CELL_SNAP = 200.0
MAX_SNAP = 800.0

poly = wkt.loads(open("data/boundary_%s.wkt" % REGION).read())
MINX, MINY, MAXX, MAXY = poly.bounds
LAT0, LON0 = 35.80, 51.46
MX = 111320.0 * math.cos(math.radians(LAT0))
MY = 110574.0


def xy(lon, lat):
    return (lon - LON0) * MX, (lat - LAT0) * MY


# ---------------------------------------------------------------- services
def kind_of(t):
    a, le, hw = t.get("amenity"), t.get("leisure"), t.get("highway")
    pt, rw, hc = t.get("public_transport"), t.get("railway"), t.get("healthcare")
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


svc = {k: [] for k in KINDS}
seen = {k: {} for k in KINDS}
DEDUP_M = 120.0
for path in ("data/raw_nodes.jsonl", "data/raw_ways.jsonl", "data/raw_relations.jsonl"):
    for line in open(path):
        t = json.loads(line)
        lon, lat = t.get("__lon"), t.get("__lat")
        if lon is None or not (MINX <= lon <= MAXX and MINY <= lat <= MAXY):
            continue
        k = kind_of(t)
        if not k or not poly.contains(Point(lon, lat)):
            continue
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
print("services:", {k: len(v) for k, v in svc.items()})

# ---------------------------------------------------------------- graph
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


adj = defaultdict(list)
ways = edges = 0
for line in open("data/raw_roads.jsonl"):
    t = json.loads(line)
    if t.get("highway") not in WALK:
        continue
    coords = t.get("__coords") or []
    if len(coords) < 2:
        continue
    ways += 1
    ids = [nid(c[0], c[1]) for c in coords]
    for a, b in zip(ids, ids[1:]):
        if a == b:
            continue
        w = math.hypot(nx[a] - nx[b], ny[a] - ny[b])
        adj[a].append((b, w))
        adj[b].append((a, w))
        edges += 1
N = len(nx)
print("walk ways:", ways, "edges:", edges, "nodes:", N)

# keep the largest connected component: small fragments are yards and private
# paths that are not joined to the street network, and they make routes absurd
comp = [-1] * N
sizes = []
for start in range(N):
    if comp[start] >= 0 or not adj[start]:
        continue
    cid = len(sizes)
    stack, size = [start], 0
    comp[start] = cid
    while stack:
        u = stack.pop()
        size += 1
        for v, _ in adj[u]:
            if comp[v] < 0:
                comp[v] = cid
                stack.append(v)
    sizes.append(size)
main_id = max(range(len(sizes)), key=lambda i: sizes[i])
KEEP = sizes[main_id]
print("components:", len(sizes), "largest:", KEEP, "second:",
      sorted(sizes)[-2] if len(sizes) > 1 else 0)

# node grid for snapping (largest component only)
grid = defaultdict(list)
for i in range(N):
    if comp[i] == main_id:
        grid[(int(nx[i] // CELL_SNAP), int(ny[i] // CELL_SNAP))].append(i)

snap_cache = {}


def snap(x, y, keep=4):
    """Nearest nodes on the main network, up to keep of them."""
    key = (round(x, 1), round(y, 1))
    hit = snap_cache.get(key)
    if hit is not None:
        return hit
    gx, gy = int(x // CELL_SNAP), int(y // CELL_SNAP)
    cand = []
    r = 0
    maxr = int(MAX_SNAP // CELL_SNAP)
    while r <= maxr:
        if cand and (r - 1) * CELL_SNAP > cand[0][0] + 60:
            break
        for i in range(-r, r + 1):
            for j in range(-r, r + 1):
                if max(abs(i), abs(j)) != r:
                    continue
                for idx in grid.get((gx + i, gy + j), ()):
                    d = math.hypot(nx[idx] - x, ny[idx] - y)
                    cand.append((d, idx))
        r += 1
    cand.sort()
    res = [(idx, d) for d, idx in cand[:keep] if d <= (cand[0][0] + 60 if cand else 0)]
    snap_cache[key] = res
    return res


def dijkstra(sources):
    """sources: dict node -> initial cost (distance from door to the node)."""
    dist = [float("inf")] * N
    heap = []
    for s, c in sources.items():
        if c < dist[s]:
            dist[s] = c
            heappush(heap, (c, s))
    while heap:
        d, u = heappop(heap)
        if d > dist[u]:
            continue
        for v, w in adj[u]:
            nd = d + w
            if nd < dist[v] - 1e-9:
                dist[v] = nd
                heappush(heap, (nd, v))
    return dist


nets = {}
for k in KINDS:
    src = {}
    off = []
    for p in svc[k]:
        for n, o in snap(p[0], p[1]):
            off.append(o)
            if o < src.get(n, float("inf")):
                src[n] = o
    nets[k] = dijkstra(src)
    print(k, "sources:", len(src), "max snap m:", round(max(off), 1) if off else None)


def measure(x, y):
    cand = snap(x, y)
    out = {}
    for k in KINDS:
        best = float("inf")
        for n, off in cand:
            d = nets[k][n]
            if d != float("inf"):
                best = min(best, off + d)
        out[k] = "" if best == float("inf") else int(round(best))
    return out


# ---------------------------------------------------------------- compare
straight = {}
for r in csv.DictReader(open("out/region%s_access_points.csv" % REGION, encoding="utf-8-sig")):
    straight[r["osm_id"]] = r

PCOLS = (["name", "neighbourhood", "group", "category", "lat", "lon"]
         + ["net_" + k for k in KINDS] + ["st_" + k for k in KINDS]
         + ["net_worst", "st_worst", "net_out_of_reach", "st_out_of_reach", "osm_id"])
prows = []
for r in csv.DictReader(open("out/region%s_pois.csv" % REGION, encoding="utf-8-sig")):
    x, y = xy(float(r["lon"]), float(r["lat"]))
    m = measure(x, y)
    rec = {"name": r["name"], "neighbourhood": (straight.get(r["osm_id"], {}).get("neighbourhood", "")),
           "group": r.get("group", ""), "category": r.get("category", ""),
           "lat": r["lat"], "lon": r["lon"], "osm_id": r["osm_id"]}
    for k in KINDS:
        rec["net_" + k] = m[k]
        s = straight.get(r["osm_id"])
        rec["st_" + k] = s["dist_" + k] if s else ""
    nv = [rec["net_" + k] for k in KINDS if rec["net_" + k] != ""]
    sv = [rec["st_" + k] for k in KINDS if rec["st_" + k] != ""]
    rec["net_worst"] = max(nv) if nv else ""
    rec["st_worst"] = max(sv) if sv else ""
    rec["net_out_of_reach"] = sum(1 for k in KINDS
                                  if rec["net_" + k] == "" or rec["net_" + k] > TH[k])
    rec["st_out_of_reach"] = sum(1 for k in KINDS
                                 if rec["st_" + k] == "" or int(rec["st_" + k]) > TH[k])
    prows.append(rec)

with open("out/region%s_network_points.csv" % REGION, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, PCOLS)
    w.writeheader()
    w.writerows(prows)

BCOLS = (["name", "neighbourhood", "lat", "lon"] + ["net_" + k for k in KINDS]
         + ["st_" + k for k in KINDS] + ["net_out_of_reach", "st_out_of_reach", "osm_id"])
sb = {}
for r in csv.DictReader(open("out/region%s_access_buildings.csv" % REGION, encoding="utf-8-sig")):
    sb[r["osm_id"]] = r
brows = []
for r in csv.DictReader(open("out/region%s_buildings.csv" % REGION, encoding="utf-8-sig")):
    x, y = xy(float(r["lon"]), float(r["lat"]))
    m = measure(x, y)
    rec = {"name": r.get("name", ""), "neighbourhood": (sb.get(r["osm_id"], {}).get("neighbourhood", "")),
           "lat": r["lat"], "lon": r["lon"], "osm_id": r["osm_id"]}
    for k in KINDS:
        rec["net_" + k] = m[k]
        s = sb.get(r["osm_id"])
        rec["st_" + k] = s["dist_" + k] if s else ""
    rec["net_out_of_reach"] = sum(1 for k in KINDS
                                  if rec["net_" + k] == "" or rec["net_" + k] > TH[k])
    rec["st_out_of_reach"] = sum(1 for k in KINDS
                                 if rec["st_" + k] == "" or int(rec["st_" + k]) > TH[k])
    brows.append(rec)
with open("out/region%s_network_buildings.csv" % REGION, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, BCOLS)
    w.writeheader()
    w.writerows(brows)
print("network CSVs written:", len(prows), "places,", len(brows), "buildings")

# ---------------------------------------------------------------- stats
def med(v):
    v = sorted(v)
    return v[len(v) // 2] if v else None


stats = {}
for k in KINDS:
    nv = [r["net_" + k] for r in prows if r["net_" + k] != ""]
    sv = [r["st_" + k] for r in prows if r["st_" + k] != ""]
    stats[k] = {
        "median_st": med([int(v) for v in sv]),
        "median_net": med([int(v) for v in nv]),
        "mean_st": round(sum(int(v) for v in sv) / len(sv)) if sv else None,
        "mean_net": round(sum(int(v) for v in nv) / len(nv)) if nv else None,
        "over_st": sum(1 for v in sv if int(v) > TH[k]),
        "over_net": sum(1 for v in nv if int(v) > TH[k]),
        "threshold": TH[k],
    }
    stats[k]["ratio"] = (round(stats[k]["median_net"] / stats[k]["median_st"], 2)
                         if stats[k]["median_st"] else None)
print(json.dumps(stats, ensure_ascii=False, indent=1))

b_counts = {}
for r in brows:
    b_counts[r["net_out_of_reach"]] = b_counts.get(r["net_out_of_reach"], 0) + 1
stats["buildings"] = {"total": len(brows),
                      "net_by_count": b_counts,
                      "net_no_access": b_counts.get(4, 0),
                      "net_limited": sum(v for c, v in b_counts.items() if c >= 2),
                      "st_limited": sum(1 for r in brows if r["st_out_of_reach"] >= 2),
                      "net_out_total": sum(1 for r in brows if r["net_out_of_reach"] >= 1),
                      "st_out_total": sum(1 for r in brows if r["st_out_of_reach"] >= 1)}
stats["pois"] = {"total": len(prows),
                 "net_no_access": sum(1 for r in prows if r["net_out_of_reach"] == 4),
                 "st_no_access": sum(1 for r in prows if r["st_out_of_reach"] == 4)}
json.dump(stats, open("out/region%s_network_stats.json" % REGION, "w"),
          ensure_ascii=False, indent=1)

# ---------------------------------------------------------------- by neighborhood
nbrows = []
for r in csv.DictReader(open("out/region%s_neighbourhoods.csv" % REGION, encoding="utf-8-sig")):
    nb = r["name"]
    pts = [p for p in prows if p["neighbourhood"] == nb]
    bl = [b for b in brows if b["neighbourhood"] == nb]
    rec = {"name": nb, "pop": r["pop"], "pop_src": r["pop_src"],
           "buildings": r["buildings"], "pois": r["pois"], "svc_total": r["svc_total"],
           "per10k": r["per10k"]}
    for k in KINDS:
        rec["net_med_" + k] = med([int(p["net_" + k]) for p in pts if p["net_" + k] != ""]) or ""
        rec["st_med_" + k] = r["med_" + k]
    rec["net_limited"] = sum(1 for b in bl if b["net_out_of_reach"] >= 2)
    rec["net_limited_pct"] = (round(100.0 * rec["net_limited"] / len(bl), 1) if bl else "")
    rec["st_limited_pct"] = r["limited_pct"]
    nbrows.append(rec)
nbrows.sort(key=lambda n: -(n["net_limited_pct"] if n["net_limited_pct"] != "" else -1))
with open("out/region%s_network_neighbourhoods.csv" % REGION, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, list(nbrows[0].keys()))
    w.writeheader()
    w.writerows(nbrows)

# ---------------------------------------------------------------- report
def fnum(v):
    return "{:,}".format(v) if isinstance(v, int) else ("—" if v in (None, "") else v)


svc_rows = "".join(
    "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
    % (KIND_FA[k], fnum(stats[k]["median_st"]), fnum(stats[k]["median_net"]),
       "%.1f×" % (stats[k]["median_net"] / stats[k]["median_st"]) if stats[k]["median_st"] else "—",
       TH[k], stats[k]["over_st"], stats[k]["over_net"])
    for k in KINDS)

nb_rows = "".join(
    "<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
    "<td>%s</td><td>%s</td></tr>"
    % (i, n["name"], fnum(n["pop"] if n["pop"] != "" else None),
       n["net_med_pharmacy"], n["net_med_school"], n["net_med_park"],
       n["net_med_transport"], n["st_limited_pct"] or "—", n["net_limited_pct"] or "—")
    for i, n in enumerate(nbrows, 1))

count_rows = "".join("<tr><td>%s خدمت دور</td><td>%s</td><td>%s</td></tr>"
                     % (c, b_counts.get(c, 0),
                        sum(1 for r in brows if r["st_out_of_reach"] == c))
                     for c in (0, 1, 2, 3, 4))

report = """<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>فاصله از شبکه معابر — منطقه {rfa} تهران</title>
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
<h1>فاصله از شبکه معابر — منطقه {rfa} تهران</h1>
<p>تاریخ: {date} — منبع معابر و خدمات: OpenStreetMap</p>
<div class="kpi">
<div><b>{nplaces}</b>مکان دارای نام</div>
<div><b>{nbld}</b>ساختمان</div>
<div><b>{pct_net:,}</b>ساختمان با ۲ خدمت دور یا بیشتر</div>
<div><b>{no_acc}</b>ساختمان دور از هر ۴ خدمت</div>
<div><b>{nnode}</b>گره شبکه معابر</div>
</div>
<h2>۱. روش کار</h2>
<p>این بار فاصله از روی خیابان‌ها حساب شد، نه خط مستقیم. از هندسه معابر و پیاده‌روهای
OpenStreetMap یک شبکه ساخته شد. هر مکان و هر ساختمان به نزدیک‌ترین گره شبکه وصل شد
(فاصله درِ خانه تا معبر هم به مسیر اضافه می‌شود). برای هر خدمت یک جست‌وجوی کوتاه‌ترین
مسیر از همه آن خدمت‌ها به همه گره‌ها اجرا شد.</p>
<p>حد دسترسی همان قبلی است: داروخانه {th_ph} متر، مدرسه {th_sc} متر، پارک {th_pk} متر،
ایستگاه {th_tr} متر. یک‌طرفه بودن خیابان‌ها نادیده گرفته شد، چون برای پیاده تفاوت کم است.</p>
<h2>۲. خط مستقیم در برابر شبکه معابر</h2>
<table><tr><th>خدمت</th><th>میانه خط مستقیم (متر)</th><th>میانه شبکه (متر)</th>
<th>نسبت شبکه به خط مستقیم</th><th>حد دسترسی</th><th>مکان دورتر از حد (خط مستقیم)</th>
<th>مکان دورتر از حد (شبکه)</th></tr>
{svc_rows}
</table>
<h2>۳. ساختمان‌ها</h2>
<table><tr><th>تعداد خدمت دور از دسترس</th><th>ساختمان (شبکه معابر)</th>
<th>ساختمان (خط مستقیم)</th></tr>
{count_rows}
</table>
<h2>۴. محله‌ها با شبکه معابر</h2>
<p>میانه فاصله هر مکان داخل محله تا نزدیک‌ترین خدمت، این بار از روی معابر.
دو ستون آخر درصد ساختمان‌های کم‌به‌دسترسی را با دو روش نشان می‌دهد.</p>
<table><tr><th>#</th><th>محله</th><th>جمعیت</th><th>میانه داروخانه</th>
<th>مدرسه</th><th>پارک</th><th>ایستگاه</th><th>درصد کم‌دسترسی (خط مستقیم)</th>
<th>درصد کم‌دسترسی (شبکه)</th></tr>
{nb_rows}
</table>
<h2>۵. محدودیت‌ها</h2>
<div class="note">
<p>شبکه از معابر ثبت‌شده در OpenStreetMap ساخته شده است. کوچه‌های ثبت‌نشده در آن نیستند.</p>
<p>اگر ساختمانی بیش از ۸۰۰ متر تا معبر فاصله داشته باشد، به شبکه وصل نمی‌شود و فاصله‌اش
خالی می‌ماند.</p>
<p>این مسیر پیاده است. برای ایستگاه حمل‌ونقل، مسیر سواره ممکن است کوتاه‌تر باشد.</p>
</div>
<h2>۶. فایل‌های خروجی</h2>
<table>
<tr><th>فایل</th><th>محتوا</th></tr>
<tr><td>region{r}_network_points.csv</td><td>فاصله ۴ خدمت با شبکه و با خط مستقیم، برای هر مکان دارای نام</td></tr>
<tr><td>region{r}_network_buildings.csv</td><td>همان دو روش برای هر ساختمان</td></tr>
<tr><td>region{r}_network_neighbourhoods.csv</td><td>میانه شبکه و درصد کم‌دسترسی هر محله</td></tr>
<tr><td>region{r}_network_stats.json</td><td>خلاصه آمار</td></tr>
</table>
</body></html>""".format(
    rfa=REGION_FA, r=REGION, date=date.today().isoformat(),
    nplaces=fnum(len(prows)), nbld=fnum(len(brows)),
    pct_net=stats["buildings"]["net_limited"], no_acc=stats["buildings"]["net_no_access"],
    nnode=fnum(N), th_ph=TH["pharmacy"], th_sc=TH["school"], th_pk=TH["park"],
    th_tr=TH["transport"], svc_rows=svc_rows, count_rows=count_rows, nb_rows=nb_rows)
open("out/region%s_network_report.html" % REGION, "w", encoding="utf-8").write(report)
print("network report written")

# ---------------------------------------------------------------- integrate into main report and map
import json as _json
netmap = {n["name"]: n for n in nbrows}

# 1. add network medians to neighbourhood geojson
_geo_path = "out/region%s_neighbourhoods.geojson" % REGION
if os.path.exists(_geo_path):
    _geo = _json.load(open(_geo_path, encoding="utf-8"))
    for _f in _geo["features"]:
        _n = netmap.get(_f["properties"]["name"])
        if _n:
            for _k, _col in (("pharmacy", "net_ph"), ("school", "net_sc"),
                             ("park", "net_pk"), ("transport", "net_tr")):
                _v = _n.get("net_med_" + _k, "")
                _f["properties"][_col] = _v if _v != "" else 0
    _json.dump(_geo, open(_geo_path, "w", encoding="utf-8"), ensure_ascii=False)

# 2. update access map popups with network medians
_acc_map = "out/region%s_access_map.html" % REGION
if os.path.exists(_acc_map):
    _h = open(_acc_map, encoding="utf-8").read()
    _old = "داروخانه: '+p.ph+' — مدرسه: '+p.sc+'<br>پارک: '+p.pk+' — ایستگاه: '+p.tr+'<br>ساختمان کم‌به‌دسترسی: '+p.na+'%</div>');"
    _new = ("داروخانه: '+p.ph+' — مدرسه: '+p.sc+'<br>پارک: '+p.pk+' — ایستگاه: '+p.tr+'<br>"
            "شبکه معابر (میانه) — داروخانه: '+(p.net_ph||'—')+' م، مدرسه: '+(p.net_sc||'—')+' م، "
            "پارک: '+(p.net_pk||'—')+' م، ایستگاه: '+(p.net_tr||'—')+' م<br>ساختمان کم‌به‌دسترسی: '+p.na+'%</div>');")
    if _old in _h:
        _h = _h.replace(_old, _new)
        open(_acc_map, "w", encoding="utf-8").write(_h)
        print("access map updated with network medians")

# 3. update main map popups with network medians
_main_map = "out/region%s_map.html" % REGION
if os.path.exists(_main_map):
    _h = open(_main_map, encoding="utf-8").read()
    _old = "داروخانه: '+p.ph+' — مدرسه: '+p.sc+'<br>پارک: '+p.pk+' — ایستگاه: '+p.tr+'<br>ساختمان کم‌به‌دسترسی: '+p.na+'%</div>');"
    _new = ("داروخانه: '+p.ph+' — مدرسه: '+p.sc+'<br>پارک: '+p.pk+' — ایستگاه: '+p.tr+'<br>"
            "شبکه معابر (میانه) — داروخانه: '+(p.net_ph||'—')+' م، مدرسه: '+(p.net_sc||'—')+' م، "
            "پارک: '+(p.net_pk||'—')+' م، ایستگاه: '+(p.net_tr||'—')+' م<br>ساختمان کم‌به‌دسترسی: '+p.na+'%</div>');")
    if _old in _h:
        _h = _h.replace(_old, _new)
        open(_main_map, "w", encoding="utf-8").write(_h)
        print("main map updated with network medians")

# 4. append comparison section to access report
_acc_rep = "out/region%s_access_report.html" % REGION
if os.path.exists(_acc_rep):
    _h = open(_acc_rep, encoding="utf-8").read()
    _rows = "".join(
        "<tr><td>%s</td><td>%s</td><td>%s</td><td>%.1f×</td><td>%s</td><td>%s</td><td>%s</td></tr>"
        % (KIND_FA[k], fnum(stats[k]["median_st"]), fnum(stats[k]["median_net"]),
           (stats[k]["median_net"] / stats[k]["median_st"]) if stats[k]["median_st"] else 0,
           TH[k], stats[k]["over_st"], stats[k]["over_net"])
        for k in KINDS)
    _brows = "".join(
        "<tr><td>%s خدمت دور</td><td>%s</td><td>%s</td></tr>"
        % (c, b_counts.get(c, 0),
           sum(1 for r in brows if r["st_out_of_reach"] == c))
        for c in (0, 1, 2, 3, 4))
    _nbrows = "".join(
        "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
        % (n["name"],
           fnum(n["st_med_pharmacy"]) if n["st_med_pharmacy"] != "" else "—",
           fnum(n["net_med_pharmacy"]) if n["net_med_pharmacy"] != "" else "—",
           fnum(n["st_med_school"]) if n["st_med_school"] != "" else "—",
           fnum(n["net_med_school"]) if n["net_med_school"] != "" else "—",
           fnum(n["st_med_park"]) if n["st_med_park"] != "" else "—",
           fnum(n["net_med_park"]) if n["net_med_park"] != "" else "—",
           fnum(n["st_med_transport"]) if n["st_med_transport"] != "" else "—")
        for n in nbrows)
    _section = ("""<h2>۷ب. مقایسه خط مستقیم و شبکه معابر</h2>
<p>فاصله خط مستقیم در برابر فاصله از روی معابر، برای ۴ خدمت. نسبت بیش از ۱ یعنی
شبکه معابر فاصله را بیشتر نشان می‌دهد.</p>
<table><tr><th>خدمت</th><th>میانه خط مستقیم (متر)</th><th>میانه شبکه (متر)</th>
<th>نسبت</th><th>حد دسترسی</th><th>دورتر از حد (خط مستقیم)</th>
<th>دورتر از حد (شبکه)</th></tr>
%s</table>
<h3>ساختمان‌ها</h3>
<table><tr><th>تعداد خدمت دور از دسترس</th><th>ساختمان (شبکه معابر)</th>
<th>ساختمان (خط مستقیم)</th></tr>
%s</table>
<h3>محله‌ها (میانه فاصله)</h3>
<table><tr><th>محله</th><th>داروخانه (خط مستقیم)</th><th>داروخانه (شبکه)</th>
<th>مدرسه (خط مستقیم)</th><th>مدرسه (شبکه)</th><th>پارک (خط مستقیم)</th>
<th>پارک (شبکه)</th><th>ایستگاه (خط مستقیم)</th></tr>
%s</table>
""" % (_rows, _brows, _nbrows))
    if "۷ب. مقایسه خط مستقیم و شبکه معابر" not in _h:
        _h = _h.replace("</body>", _section + "</body>")
        open(_acc_rep, "w", encoding="utf-8").write(_h)
        print("access report updated with network comparison")

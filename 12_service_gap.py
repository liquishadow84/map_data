"""Service gaps (400/800 m), a cell-based heatmap, and an equity/access index.

This script runs after 09_access.py and 11_network.py. It reads their CSV
outputs, computes new indicators, writes new CSV/GeoJSON files, and adds
sections and layers to the existing report and map files.
"""
import csv
import json
import math
import os
from collections import defaultdict

REGION = os.environ.get("REGION", "1")
REGION_FA = {"22": "۲۲", "1": "۱"}[REGION]

poly = None
from shapely import wkt as _wkt
from shapely.geometry import Point, mapping, shape

poly = _wkt.loads(open("data/boundary_%s.wkt" % REGION).read())
MINX, MINY, MAXX, MAXY = poly.bounds
LAT0, LON0 = 35.80, 51.46
MX = 111320.0 * math.cos(math.radians(LAT0))
MY = 110574.0


def xy(lon, lat):
    return (lon - LON0) * MX, (lat - LAT0) * MY


def lonlat(x, y):
    return LON0 + x / MX, LAT0 + y / MY


KINDS = ["pharmacy", "school", "park", "transport"]
KIND_FA = {"pharmacy": "داروخانه", "school": "مدرسه", "park": "پارک",
           "transport": "ایستگاه حمل‌ونقل"}

# ---------------------------------------------------------------- services (same extraction as 09_access.py)
def kind_of(t):
    a = t.get("amenity"); le = t.get("leisure"); hw = t.get("highway")
    pt = t.get("public_transport"); rw = t.get("railway"); hc = t.get("healthcare")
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
raw_counts = defaultdict(int)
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
        raw_counts[k] += 1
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

all_svc = []
for k in KINDS:
    for p in svc[k]:
        all_svc.append((p[0], p[1], k))

SCELL = 500.0

# per-kind spatial index for nearest-distance by service type
kpts = {k: [] for k in KINDS}
kgrid = {k: defaultdict(list) for k in KINDS}
for k in KINDS:
    for p in svc[k]:
        idx = len(kpts[k])
        kpts[k].append((p[0], p[1]))
        kgrid[k][(int(p[0] // SCELL), int(p[1] // SCELL))].append(idx)


def nearest_kind_dist(k, x, y):
    pts = kpts[k]
    g = kgrid[k]
    gx, gy = int(x // SCELL), int(y // SCELL)
    best = float("inf")
    r = 0
    maxr = 6
    while r <= maxr:
        if r > 0 and (r - 1) * SCELL > math.sqrt(best):
            break
        for i in range(-r, r + 1):
            for j in range(-r, r + 1):
                if max(abs(i), abs(j)) != r:
                    continue
                for idx in g.get((gx + i, gy + j), ()):
                    sx, sy = pts[idx]
                    d2 = (sx - x) ** 2 + (sy - y) ** 2
                    if d2 < best:
                        best = d2
        r += 1
    return math.sqrt(best) if best != float("inf") else None

# spatial index for services (500 m cells)
SCELL = 500.0
sgrid = defaultdict(list)
for i, (x, y, k) in enumerate(all_svc):
    sgrid[(int(x // SCELL), int(y // SCELL))].append(i)


def services_within(x, y, radius):
    """Return count of service points within radius meters of (x, y)."""
    gx, gy = int(x // SCELL), int(y // SCELL)
    r = int(radius // SCELL) + 1
    cnt = 0
    for i in range(-r, r + 1):
        for j in range(-r, r + 1):
            for idx in sgrid.get((gx + i, gy + j), ()):
                sx, sy, _ = all_svc[idx]
                if (sx - x) ** 2 + (sy - y) ** 2 <= radius * radius:
                    cnt += 1
    return cnt


def nearest_service_dist(x, y):
    """Straight-line distance to the nearest service point of any kind."""
    gx, gy = int(x // SCELL), int(y // SCELL)
    best = float("inf")
    r = 0
    maxr = 6
    while r <= maxr:
        if r > 0 and (r - 1) * SCELL > math.sqrt(best):
            break
        for i in range(-r, r + 1):
            for j in range(-r, r + 1):
                if max(abs(i), abs(j)) != r:
                    continue
                for idx in sgrid.get((gx + i, gy + j), ()):
                    sx, sy, _ = all_svc[idx]
                    d2 = (sx - x) ** 2 + (sy - y) ** 2
                    if d2 < best:
                        best = d2
        r += 1
    return math.sqrt(best) if best != float("inf") else None

# ---------------------------------------------------------------- buildings
buildings = list(csv.DictReader(
    open("out/region%s_access_buildings.csv" % REGION, encoding="utf-8-sig")))
for b in buildings:
    ds = [int(b["dist_" + k]) for k in KINDS if b.get("dist_" + k) not in ("", None)]
    b["_gap400"] = 1 if any(b.get("dist_" + k) in ("", None)
                               or int(b["dist_" + k]) > 400 for k in KINDS) else 0
    b["_gap800"] = 1 if any(b.get("dist_" + k) in ("", None)
                               or int(b["dist_" + k]) > 800 for k in KINDS) else 0

# aggregate by neighbourhood
by_nb = defaultdict(list)
for b in buildings:
    by_nb[b["neighbourhood"]].append(b)

nb_gap = {}
for name, bs in by_nb.items():
    n = len(bs)
    nb_gap[name] = {
        "buildings": n,
        "gap400": sum(b["_gap400"] for b in bs),
        "gap800": sum(b["_gap800"] for b in bs),
        "gap400_pct": round(100.0 * sum(b["_gap400"] for b in bs) / n, 1) if n else 0.0,
        "gap800_pct": round(100.0 * sum(b["_gap800"] for b in bs) / n, 1) if n else 0.0,
    }

# ---------------------------------------------------------------- cell grid (250 m)
CELL_M = 250.0
cells = []
# iterate in lon/lat with a step derived from meters
step_lon = CELL_M / MX
step_lat = CELL_M / MY
lon = MINX
while lon <= MAXX:
    lat = MINY
    while lat <= MAXY:
        pt = Point(lon, lat)
        if poly.contains(pt):
            x, y = xy(lon, lat)
            svc400 = services_within(x, y, 400)
            svc800 = services_within(x, y, 800)
            kind_nd = {k: nearest_kind_dist(k, x, y) for k in KINDS}
            nd = min((d for d in kind_nd.values() if d is not None), default=None)
            missing400 = sum(1 for k in KINDS if kind_nd[k] is None or kind_nd[k] > 400)
            missing800 = sum(1 for k in KINDS if kind_nd[k] is None or kind_nd[k] > 800)
            gap400 = 1 if missing400 > 0 else 0
            gap800 = 1 if missing800 > 0 else 0
            cells.append({
                "lon": round(lon, 6), "lat": round(lat, 6),
                "x": round(x, 1), "y": round(y, 1),
                "svc400": svc400, "svc800": svc800,
                "nearest_service_m": int(round(nd)) if nd is not None else None,
                "missing400": missing400, "missing800": missing800,
                "gap400": gap400, "gap800": gap800,
            })
        lat += step_lat
    lon += step_lon

# ---------------------------------------------------------------- equity / access index
nb_csv = list(csv.DictReader(
    open("out/region%s_neighbourhoods.csv" % REGION, encoding="utf-8-sig")))
net_nb = {}
if os.path.exists("out/region%s_network_neighbourhoods.csv" % REGION):
    for r in csv.DictReader(open("out/region%s_network_neighbourhoods.csv" % REGION,
                                 encoding="utf-8-sig")):
        net_nb[r["name"]] = r

def to_int(v):
    try:
        return int(str(v).replace(",", "").strip())
    except (ValueError, TypeError):
        return None

def to_float(v):
    try:
        return float(str(v).replace(",", "").strip())
    except (ValueError, TypeError):
        return None

rows_eq = []
for r in nb_csv:
    name = r["name"]
    pop = to_int(r.get("pop"))
    pop_model = to_int(r.get("pop_model"))
    pop_used = pop if pop else pop_model
    svc_total = to_int(r.get("svc_total")) or 0
    if pop_used:
        per10k = round(svc_total * 10000.0 / pop_used, 1)
    else:
        per10k = None
    # medians: prefer network medians
    nr = net_nb.get(name, {})
    meds = []
    for k in KINDS:
        v = nr.get("net_med_" + k)
        if v in (None, ""):
            v = r.get("med_" + k)
        iv = to_int(v)
        if iv is not None:
            meds.append(iv)
    med_avg = (sum(meds) / len(meds)) if meds else None
    gap_share = to_float(nr.get("net_limited_pct"))
    if gap_share is None:
        gap_share = to_float(r.get("limited_pct"))
    if gap_share is None:
        gap_share = 0.0
    g = nb_gap.get(name, {})
    rows_eq.append({
        "name": name,
        "pop": pop if pop else "",
        "pop_model": pop_model if pop_model else "",
        "pop_used": pop_used if pop_used else "",
        "pop_src": r.get("pop_src", ""),
        "svc_total": svc_total,
        "per10k": per10k if per10k is not None else "",
        "med_avg_m": int(round(med_avg)) if med_avg is not None else "",
        "gap800_pct": g.get("gap800_pct", 0.0),
        "gap400_pct": g.get("gap400_pct", 0.0),
        "_per10k": per10k,
        "_med_avg": med_avg,
        "_gap_share": gap_share,
    })

# min-max normalisation
def minmax(vals):
    lo = min(v for v in vals if v is not None)
    hi = max(v for v in vals if v is not None)
    if hi == lo:
        return [0.5 if v is not None else 0.0 for v in vals]
    out = []
    for v in vals:
        if v is None:
            out.append(0.0)
        else:
            out.append((v - lo) / (hi - lo))
    return out

per_vals = [r["_per10k"] for r in rows_eq]
med_vals = [r["_med_avg"] for r in rows_eq]
gap_vals = [r["_gap_share"] for r in rows_eq]
per_n = minmax(per_vals)          # higher service density -> better
med_n = minmax(med_vals)          # lower distance -> better, invert below
gap_n = minmax(gap_vals)          # lower gap share -> better, invert below

for i, r in enumerate(rows_eq):
    density_score = per_n[i]
    distance_score = 1.0 - med_n[i]
    gap_score = 1.0 - gap_n[i]
    access = 100.0 * (0.40 * density_score + 0.35 * distance_score + 0.25 * gap_score)
    r["equity_index"] = round(access, 1)
    r["priority_score"] = round(100.0 - access, 1)

rows_eq.sort(key=lambda r: -r["priority_score"])
for i, r in enumerate(rows_eq, 1):
    r["priority_rank"] = i

# ---------------------------------------------------------------- write CSVs
def write_csv(path, cols, data):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in data:
            w.writerow(r)

gap_cols = ["name", "buildings", "gap400", "gap800", "gap400_pct", "gap800_pct"]
gap_rows = []
for name in sorted(nb_gap):
    g = nb_gap[name]
    gap_rows.append({"name": name, **g})
write_csv("out/region%s_service_gap_neighbourhoods.csv" % REGION,
          gap_cols + [], gap_rows)

eq_cols = ["priority_rank", "name", "pop", "pop_model", "pop_src", "svc_total",
           "per10k", "med_avg_m", "gap400_pct", "gap800_pct", "equity_index",
           "priority_score"]
write_csv("out/region%s_equity_index.csv" % REGION, eq_cols, rows_eq)

cell_cols = ["lon", "lat", "svc400", "svc800", "nearest_service_m",
              "missing400", "missing800", "gap400", "gap800"]
write_csv("out/region%s_service_gap_cells.csv" % REGION, cell_cols, cells)

# cell geojson (as squares)
features = []
half_lon = (CELL_M / 2.0) / MX
half_lat = (CELL_M / 2.0) / MY
for c in cells:
    lon, lat = c["lon"], c["lat"]
    poly_cell = [[lat - half_lat, lon - half_lon],
                 [lat - half_lat, lon + half_lon],
                 [lat + half_lat, lon + half_lon],
                 [lat + half_lat, lon - half_lon]]
    features.append({"type": "Feature", "geometry": {
        "type": "Polygon", "coordinates": [[[lon - half_lon, lat - half_lat],
                                            [lon + half_lon, lat - half_lat],
                                            [lon + half_lon, lat + half_lat],
                                            [lon - half_lon, lat + half_lat],
                                            [lon - half_lon, lat - half_lat]]]},
        "properties": {"svc400": c["svc400"], "svc800": c["svc800"],
                       "nearest": c["nearest_service_m"],
                       "missing400": c["missing400"], "missing800": c["missing800"],
                       "gap400": c["gap400"], "gap800": c["gap800"]}})
json.dump({"type": "FeatureCollection", "features": features},
          open("out/region%s_service_gap_cells.geojson" % REGION, "w", encoding="utf-8"),
          ensure_ascii=False)

# update neighbourhood geojson with equity fields
geo_path = "out/region%s_neighbourhoods.geojson" % REGION
if os.path.exists(geo_path):
    geo = json.load(open(geo_path, encoding="utf-8"))
    eqmap = {r["name"]: r for r in rows_eq}
    gapmap = {r["name"]: r for r in gap_rows}
    for f in geo["features"]:
        n = f["properties"]["name"]
        e = eqmap.get(n, {})
        g = gapmap.get(n, {})
        f["properties"]["gap400_pct"] = g.get("gap400_pct", 0.0)
        f["properties"]["gap800_pct"] = g.get("gap800_pct", 0.0)
        f["properties"]["equity_index"] = e.get("equity_index", 0)
        f["properties"]["priority_score"] = e.get("priority_score", 0)
        f["properties"]["priority_rank"] = e.get("priority_rank", 0)
    json.dump(geo, open(geo_path, "w", encoding="utf-8"), ensure_ascii=False)

# ---------------------------------------------------------------- update report
def fnum(v):
    return "{:,}".format(v) if isinstance(v, int) else ("—" if v in (None, "") else v)

# gap summary
total_b = len(buildings)
gap400_total = sum(b["_gap400"] for b in buildings)
gap800_total = sum(b["_gap800"] for b in buildings)
top_gap = sorted(nb_gap.items(), key=lambda kv: -kv[1]["gap800_pct"])[:10]
top_gap_rows = "".join(
    "<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s%%</td><td>%s%%</td></tr>"
    % (i, name, g["buildings"], g["gap800"], g["gap400_pct"], g["gap800_pct"])
    for i, (name, g) in enumerate(top_gap, 1))

# equity table (all, sorted by priority)
eq_rows = "".join(
    "<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
    "<td>%s</td><td>%s</td></tr>"
    % (r["priority_rank"], r["name"],
       fnum(r["pop"]) if r["pop"] not in ("", None) else (fnum(r["pop_model"]) + "*"),
       r["per10k"] if r["per10k"] not in ("", None) else "—",
       r["med_avg_m"] if r["med_avg_m"] not in ("", None) else "—",
       r["gap800_pct"], r["equity_index"], r["priority_score"])
    for r in rows_eq)

section = """
<h2>۸. شکاف خدمات (۴۰۰/۸۰۰ متر)</h2>
<p>برای هر ساختمان، نزدیک‌ترین خدمت از میان ۴ خدمت پیدا شد. اگر این فاصله
بیش از ۴۰۰ متر باشد، ساختمان در «شکاف ۴۰۰ متر» و اگر بیش از ۸۰۰ متر باشد،
در «شکاف ۸۰۰ متر» است. در کل منطقه %s ساختمان بررسی شد: %s ساختمان (%s%%)
بیش از ۴۰۰ متر و %s ساختمان (%s%%) بیش از ۸۰۰ متر تا نزدیک‌ترین خدمت فاصله دارند.</p>
<p>جدول: ۱۰ محله با بیشترین شکاف ۸۰۰ متری.</p>
<table><tr><th>#</th><th>محله</th><th>ساختمان</th><th>ساختمان با شکاف ۸۰۰ متر</th>
<th>شکاف ۴۰۰ متر (%%)</th><th>شکاف ۸۰۰ متر (%%)</th></tr>
%s</table>
<p>نقشه: لایه «شکاف خدمات (۸۰۰ متر)» سلول‌هایی را که هیچ خدمتی در ۸۰۰ متری
ندارند نشان می‌دهد. لایه «Heatmap خدمات (سلولی)» تعداد خدمات در ۴۰۰ متری هر
سلول را نشان می‌دهد.</p>

<h2>۹. شاخص عدالت دسترسی</h2>
<p>برای هر محله یک شاخص ۰ تا ۱۰۰ محاسبه شد. عدد بیشتر یعنی دسترسی بهتر.
ترکیب: ۴۰%% تراکم خدمات به ازای ۱۰ هزار نفر، ۳۵%% میانه فاصله تا ۴ خدمت
(کمتر بهتر)، ۲۵%% سهم ساختمان‌های با شکاف ۸۰۰ متری (کمتر بهتر). محله‌های
بدون آمار جمعیت با جمعیت برآوردی GHS-POP حساب شدند (با ستاره * مشخص شده‌اند).
«اولویت» = ۱۰۰ منهای شاخص؛ عدد بیشتر یعنی نیاز بیشتر به مداخله.</p>
<table><tr><th>اولویت</th><th>محله</th><th>جمعیت</th><th>خدمت به ازای ۱۰ هزار نفر</th>
<th>میانه فاصله (متر)</th><th>شکاف ۸۰۰ متر (%%)</th><th>شاخص عدالت</th>
<th>اولویت</th></tr>
%s</table>
""" % (fnum(total_b), fnum(gap400_total), round(100.0 * gap400_total / total_b, 1),
       fnum(gap800_total), round(100.0 * gap800_total / total_b, 1), top_gap_rows, eq_rows)

# inject into access report
acc_rep = "out/region%s_access_report.html" % REGION
if os.path.exists(acc_rep):
    h = open(acc_rep, encoding="utf-8").read()
    if "شکاف خدمات (۴۰۰/۸۰۰ متر)" not in h:
        h = h.replace("</body>", section + "</body>")
        open(acc_rep, "w", encoding="utf-8").write(h)
        print("access report updated with service gap + equity")

# ---------------------------------------------------------------- update maps
cell_geo = "region%s_service_gap_cells.geojson" % REGION
nb_geo = "region%s_neighbourhoods.geojson" % REGION

layer_js = """
<!-- service-gap-layer -->
<script>
(function(){
  if (typeof map === 'undefined') return;
  var cellUrl = '%s';
  var nbUrl = '%s';
  // service density grid (colored squares)
  fetch(cellUrl).then(function(r){return r.json();}).then(function(g){
    var density = L.geoJSON(g, {
      style: function(f){
        var v = f.properties.svc400 || 0;
        var fill = v>=8?'#1a9850':v>=4?'#91cf60':v>=2?'#fee08b':v>=1?'#fc8d59':'#d73027';
        return {color:'#999', weight:0.3, fillColor:fill, fillOpacity:0.35};
      },
      onEachFeature: function(f,l){
        var p=f.properties;
        l.bindPopup('<div style="font-family:Tahoma;font-size:12px;direction:rtl;line-height:1.7">'+
          'خدمات در ۴۰۰ متری: '+p.svc400+'<br>خدمات در ۸۰۰ متری: '+p.svc800+
          '<br>نزدیک‌ترین خدمت: '+(p.nearest||'—')+' م</div>');
      }
    });
    // gap cells (no service within 800 m)
    var gap = L.geoJSON(g, {
      filter: function(f){ return f.properties.gap800 === 1; },
      style: function(f){ return {color:'#8b0000', weight:0.5, fillColor:'#8b0000', fillOpacity:0.55}; },
      onEachFeature: function(f,l){
        var p=f.properties;
        l.bindPopup('<div style="font-family:Tahoma;font-size:12px;direction:rtl">شکاف ۸۰۰ متری<br>نزدیک‌ترین خدمت: '+(p.nearest||'—')+' م</div>');
      }
    });
    // equity choropleth on neighbourhoods (already loaded by pop layer; add separate)
    fetch(nbUrl).then(function(r){return r.json();}).then(function(g2){
      var equity = L.geoJSON(g2, {
        style: function(f){
          var v = f.properties.equity_index || 0;
          var fill = v>=70?'#1a9850':v>=50?'#91cf60':v>=35?'#fee08b':v>=20?'#fc8d59':'#d73027';
          return {color:'#555', weight:1, fillColor:fill, fillOpacity:0.30};
        },
        onEachFeature: function(f,l){
          var p=f.properties;
          l.bindPopup('<div style="font-family:Tahoma;font-size:12px;direction:rtl;line-height:1.7"><b>'+p.name+'</b><br>'+
            'شاخص عدالت: '+p.equity_index+'<br>اولویت: '+p.priority_rank+
            '<br>شکاف ۸۰۰ متر: '+p.gap800_pct+'%%</div>');
        }
      });
      // layer control
      var overlays = {};
      window._gapOverlays = overlays;
      overlays['Heatmap خدمات (سلولی)'] = density;
      overlays['شکاف خدمات (۸۰۰ متر)'] = gap;
      overlays['شاخص عدالت (محله)'] = equity;
      L.control.layers(null, overlays, {collapsed:false, position:'topright'}).addTo(map);
      // add gap layer by default
      gap.addTo(map);
    });
  });
})();
</script>
""" % (cell_geo, nb_geo)

for path in ("out/region%s_access_map.html" % REGION, "out/region%s_map.html" % REGION):
    if os.path.exists(path):
        h = open(path, encoding="utf-8").read()
        if "service-gap-layer" not in h:
            h = h.replace("</body>", layer_js + "</body>")
            open(path, "w", encoding="utf-8").write(h)
            print("map updated:", path)

print("service gap cells:", len(cells))
print("neighbourhoods with equity index:", len(rows_eq))
print("buildings gap400:", gap400_total, "gap800:", gap800_total)

"""Exports: Excel workbook, interactive Leaflet map, Persian HTML/MD report."""
import csv
import json
import os
import html
from collections import Counter, defaultdict
from datetime import date
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter

REGION = os.environ.get("REGION", "22")
REGION_FA = {"22": "۲۲", "1": "۱"}[REGION]
REL_ID = {"22": 6729506, "1": 6728830}[REGION]


def fa(s):
    return str(s).translate(str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹."))


rows = list(csv.DictReader(open("out/region%s_pois.csv" % REGION, encoding="utf-8-sig")))
streets = list(csv.DictReader(open("out/region%s_streets.csv" % REGION, encoding="utf-8-sig")))
buildings = list(csv.DictReader(open("out/region%s_buildings.csv" % REGION, encoding="utf-8-sig")))
road_feats = list(csv.DictReader(open("out/region%s_road_features.csv" % REGION, encoding="utf-8-sig")))
stats = json.load(open("out/stats.json"))
AREA_FA = fa("%.1f" % stats["area_km2"])
CENTER_FA = "%s شمالی، %s شرقی" % (fa("%.4f" % stats["center"][0]), fa("%.4f" % stats["center"][1]))

HDR = {
    "name": "نام", "name_en": "نام لاتین", "group": "گروه", "category": "نوع",
    "category_raw": "کد نوع", "lat": "عرض جغرافیایی", "lon": "طول جغرافیایی",
    "has_name": "دارای نام", "addr:street": "خیابان", "addr:housenumber": "پلاک",
    "addr:postcode": "کد پستی", "phone": "تلفن", "mobile": "موبایل",
    "contact:phone": "تلفن تماس", "website": "وبگاه", "contact:website": "وبگاه تماس",
    "email": "ایمیل", "contact:email": "ایمیل تماس", "opening_hours": "ساعت کاری",
    "operator": "بهره‌بردار", "brand": "برند", "cuisine": "نوع آشپزی", "capacity": "ظرفیت",
    "wheelchair": "دسترسی ویلچر", "religion": "دین", "denomination": "شاخه",
    "healthcare:speciality": "تخصص", "beds": "تعداد تخت", "description": "توضیح",
    "wikipedia": "ویکی‌پدیا", "wikidata": "ویکی‌داده", "internet_access": "اینترنت",
    "outdoor_seating": "فضای باز", "takeaway": "بیرون‌بر", "delivery": "ارسال",
    "area_m2": "مساحت (مترمربع)", "osm_id": "شناسه OSM", "other_tags": "سایر برچسب‌ها",
    "type": "نوع معبر", "highway": "کد معبر", "length_m": "طول (متر)", "lanes": "تعداد خط",
    "surface": "روسازی", "oneway": "یک‌طرفه", "maxspeed": "سرعت مجاز", "bridge": "پل",
    "tunnel": "تونل",
}

COLS = ["name", "name_en", "category", "category_raw", "lat", "lon", "addr:street",
        "addr:housenumber", "phone", "mobile", "website", "email", "opening_hours",
        "operator", "brand", "cuisine", "wheelchair", "area_m2", "description",
        "wikipedia", "wikidata", "osm_id", "other_tags"]
SCOLS = ["name", "name_en", "type", "highway", "length_m", "lanes", "surface", "oneway",
         "maxspeed", "bridge", "tunnel", "lat", "lon", "osm_id"]
BCOLS = ["name", "name_en", "category", "category_raw", "addr:street", "addr:housenumber",
         "area_m2", "lat", "lon", "osm_id", "other_tags"]
RCOLS = ["name", "name_en", "category", "category_raw", "lat", "lon", "osm_id", "other_tags"]

HEAD_FILL = PatternFill("solid", fgColor="1F4E78")
HEAD_FONT = Font(color="FFFFFF", bold=True, size=11)

def sheet(wb, title, cols, data):
    ws = wb.create_sheet(title[:31])
    ws.sheet_view.rightToLeft = True
    ws.freeze_panes = "A2"
    for i, c in enumerate(cols, 1):
        cell = ws.cell(row=1, column=i, value=HDR.get(c, c))
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = 28 if c in ("name", "other_tags", "description") else 16
    for r_i, rec in enumerate(data, 2):
        for c_i, c in enumerate(cols, 1):
            v = rec.get(c, "")
            if c in ("lat", "lon", "area_m2", "length_m") and v not in ("", None):
                try:
                    v = float(v)
                except ValueError:
                    pass
            ws.cell(row=r_i, column=c_i, value=v)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{len(data) + 1}"
    return ws

wb = Workbook()
wb.remove(wb.active)

# ---- summary sheet
ws = wb.create_sheet("خلاصه")
ws.sheet_view.rightToLeft = True
ws.column_dimensions["A"].width = 46
ws.column_dimensions["B"].width = 22
ws.column_dimensions["C"].width = 22
ws["A1"] = "استخراج داده‌های منطقه %s شهرداری تهران" % REGION_FA
ws["A1"].font = Font(bold=True, size=16, color="1F4E78")
ws.merge_cells("A1:C1")
meta = [
    ("مساحت محدوده (کیلومترمربع)", AREA_FA),
    ("مرکز تقریبی", CENTER_FA),
    ("مرز اداری (OSM)", "relation/%d" % REL_ID),
    ("تاریخ استخراج", date.today().isoformat()),
    ("منبع داده", "OpenStreetMap (پایگاه داده آزاد، استخراج ایران)"),
    ("تعداد مکان دارای نام (POI)", stats["total"]),
    ("تعداد ساختمان (لایه خام)", stats["buildings"]),
    ("ساختمان‌های دارای نام", stats["buildings_named"]),
    ("عارضه‌های راه (لایه خام)", stats["road_features"]),
    ("تعداد قطعه خیابان", stats["streets"]),
    ("تعداد نام خیابان یکتا", stats["street_names"]),
    ("رکوردهای دارای تلفن", stats["with_phone"]),
    ("رکوردهای دارای وبگاه", stats["with_web"]),
    ("رکوردهای دارای ساعت کاری", stats["with_hours"]),
    ("رکوردهای دارای آدرس", stats["with_addr"]),
]
r0 = 3
ws.cell(row=r0, column=1, value="مشخصات کلی").font = Font(bold=True, size=12)
for i, (k, v) in enumerate(meta, r0 + 1):
    ws.cell(row=i, column=1, value=k).font = Font(bold=True)
    ws.cell(row=i, column=2, value=v)

start = r0 + len(meta) + 3
ws.cell(row=start, column=1, value="تعداد رکورد به تفکیک گروه").font = Font(bold=True, size=12)
ws.cell(row=start + 1, column=1, value="گروه")
ws.cell(row=start + 1, column=2, value="تعداد")
for c in ("A", "B"):
    ws[f"{c}{start + 1}"].fill = HEAD_FILL
    ws[f"{c}{start + 1}"].font = HEAD_FONT
for i, (g, n) in enumerate(stats["groups"].items(), start + 2):
    ws.cell(row=i, column=1, value=g)
    ws.cell(row=i, column=2, value=n)

start2 = start + len(stats["groups"]) + 5
ws.cell(row=start2, column=1, value="تعداد رکورد به تفکیک نوع (۲۰ مورد پرتکرار)").font = Font(bold=True, size=12)
ws.cell(row=start2 + 1, column=1, value="گروه")
ws.cell(row=start2 + 1, column=2, value="نوع")
ws.cell(row=start2 + 1, column=3, value="تعداد")
for c in ("A", "B", "C"):
    ws[f"{c}{start2 + 1}"].fill = HEAD_FILL
    ws[f"{c}{start2 + 1}"].font = HEAD_FONT
for i, c in enumerate(stats["cats"][:20], start2 + 2):
    ws.cell(row=i, column=1, value=c["group"])
    ws.cell(row=i, column=2, value=c["cat"])
    ws.cell(row=i, column=3, value=c["n"])

# ---- data sheets
by_group = defaultdict(list)
for r in rows:
    by_group[r["group"]].append(r)
for g in stats["groups"]:
    data = by_group.get(g, [])
    if data:
        sheet(wb, g, COLS, data)
sheet(wb, "همه مکان‌های دارای نام", COLS, rows)
sheet(wb, "ساختمان‌ها", BCOLS, buildings)
sheet(wb, "خیابان‌ها", SCOLS, streets)
sheet(wb, "عارضه‌های راه", RCOLS, road_feats)
wb.save("out/region%s_pois.xlsx" % REGION)
print("xlsx sheets:", len(wb.sheetnames))

# ---------------------------------------------------------------- map
pts = [[float(r["lat"]), float(r["lon"]), r["name"] or "(بدون نام)", r["category"],
        r["group"], r["phone"] or r["mobile"] or r["contact:phone"], 
        r["website"] or r["contact:website"], r["osm_id"]] for r in rows]
groups = list(stats["groups"])
colors = ["#e6194b", "#3cb44b", "#ffe119", "#4363d8", "#f58231", "#911eb4", "#46f0f0",
          "#f032e6", "#bcf60c", "#fabebe", "#008080", "#e6beff", "#9a6324", "#fffac8",
          "#800000", "#aaffc3", "#808000", "#ffd8b1", "#000075", "#808080"]
cmap = {g: colors[i % len(colors)] for i, g in enumerate(groups)}
boundary = json.load(open("data/boundary_%s.geojson" % REGION))

map_html = """<!DOCTYPE html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>نقشه داده‌های منطقه __RFA__ تهران</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css">
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.Default.css">
<style>
body{margin:0;font-family:Tahoma,sans-serif;background:#f5f6f8}
#head{padding:10px 16px;background:#1f4e78;color:#fff}
#head b{font-size:17px}
#bar{padding:8px 16px;background:#fff;border-bottom:1px solid #ddd;font-size:12px;max-height:132px;overflow:auto}
#bar label{display:inline-block;margin:2px 0 2px 14px;white-space:nowrap;cursor:pointer}
#map{height:calc(100vh - 180px)}
.dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin-left:5px}
.pop{font-size:12px;line-height:1.7}
.pop b{font-size:13px}
</style></head><body>
<div id="head"><b>داده‌های منطقه __RFA__ شهرداری تهران</b> &nbsp;|&nbsp; __N__ رکورد &nbsp;|&nbsp; منبع داده: OpenStreetMap &nbsp;|&nbsp; نقشه پایه: Esri</div>
<div id="bar"></div><div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js"></script>
<script>
var DATA=__DATA__, COL=__COL__, BD=__BD__;
var map=L.map('map').setView(__CENTER__,13);
L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',{maxZoom:19,attribution:'Tiles &copy; Esri &mdash; Source: Esri, HERE, Garmin, USGS, Intermap, INCREMENT P, NRCan, Esri Japan, METI, Esri China (Hong Kong), Esri Korea, Esri (Thailand), NGCC, &copy; OpenStreetMap contributors, and the GIS User Community'}).addTo(map);
var bd=L.geoJSON(BD,{style:{color:'#c0392b',weight:3,fill:false,dashArray:'6 4'}}).addTo(map);
map.fitBounds(bd.getBounds());
var cluster=L.markerClusterGroup({chunkedLoading:true,maxClusterRadius:48});
map.addLayer(cluster);
var markers={}, active={};
var bar=document.getElementById('bar');
Object.keys(COL).forEach(function(g){
  active[g]=true;
  var l=document.createElement('label');
  l.innerHTML='<input type="checkbox" checked data-g="'+g+'"><span class="dot" style="background:'+COL[g]+'"></span>'+g;
  l.querySelector('input').onchange=function(e){active[g]=e.target.checked;draw();};
  bar.appendChild(l);
});
DATA.forEach(function(d,i){
  var m=L.circleMarker([d[0],d[1]],{radius:4,color:COL[d[4]],weight:1,fillColor:COL[d[4]],fillOpacity:.85});
  m.bindPopup('<div class="pop"><b>'+(d[2]||'(بدون نام)')+'</b><br>'+d[3]+' — '+d[4]+
    (d[5]?'<br>تلفن: '+d[5]:'')+(d[6]?'<br>وبگاه: '+d[6]:'')+'<br>'+d[7]+'</div>');
  markers[i]=m; m._g=d[4];
});
function draw(){
  cluster.clearLayers();
  for(var i in markers){ if(active[markers[i]._g]) cluster.addLayer(markers[i]); }
}
draw();
</script></body></html>"""
map_html = (map_html.replace("__DATA__", json.dumps(pts, ensure_ascii=False))
            .replace("__COL__", json.dumps(cmap, ensure_ascii=False))
            .replace("__BD__", json.dumps(boundary, ensure_ascii=False))
            .replace("__RFA__", REGION_FA)
            .replace("__CENTER__", json.dumps(stats["center"]))
            .replace("__N__", format(len(pts), ",")))
open("out/region%s_map.html" % REGION, "w", encoding="utf-8").write(map_html)

# ---------------------------------------------------------------- report
def bar_css(n, mx):
    return f'<div style="background:#1f4e78;height:14px;width:{max(2, round(n / mx * 100))}%;border-radius:3px"></div>'

gmax = max(stats["groups"].values())
grows = "".join(f"<tr><td>{html.escape(g)}</td><td>{n:,}</td><td style='width:42%'>{bar_css(n, gmax)}</td></tr>"
                for g, n in stats["groups"].items())
cmax = stats["cats"][0]["n"]
crows = "".join(f"<tr><td>{html.escape(c['group'])}</td><td>{html.escape(c['cat'])}</td><td>{c['n']:,}</td>"
                f"<td style='width:32%'>{bar_css(c['n'], cmax)}</td></tr>" for c in stats["cats"][:40])
smax = stats["top_streets"][0][1] if stats["top_streets"] else 1
srows = "".join(f"<tr><td>{i}</td><td>{html.escape(n)}</td><td>{round(l/1000, 2)}</td>"
                f"<td style='width:32%'>{bar_css(l, smax)}</td></tr>"
                for i, (n, l) in enumerate(stats["top_streets"], 1))

report = f"""<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>گزارش داده‌های منطقه {REGION_FA} تهران</title>
<style>
body{{font-family:Tahoma,sans-serif;max-width:1000px;margin:0 auto;padding:24px;line-height:1.9;color:#222}}
h1{{color:#1f4e78;border-bottom:3px solid #1f4e78;padding-bottom:8px}}
h2{{color:#1f4e78;margin-top:32px}}
table{{width:100%;border-collapse:collapse;font-size:13px;margin:12px 0}}
th{{background:#1f4e78;color:#fff;padding:7px;text-align:right}}
td{{padding:6px 7px;border-bottom:1px solid #e3e3e3}}
tr:nth-child(even){{background:#f7f9fc}}
.kpi{{display:flex;flex-wrap:wrap;gap:12px;margin:18px 0}}
.kpi div{{background:#eef3f9;border-right:4px solid #1f4e78;padding:10px 14px;border-radius:4px;min-width:150px}}
.kpi b{{display:block;font-size:22px;color:#1f4e78}}
.note{{background:#fff8e1;border-right:4px solid #f0ad4e;padding:12px 16px;border-radius:4px}}
</style></head><body>
<h1>استخراج داده‌های منطقه {REGION_FA} شهرداری تهران</h1>
<p>تاریخ تهیه: {date.today().isoformat()} — منبع داده: OpenStreetMap — نقشه پایه: Esri</p>
<div class="kpi">
<div><b>{stats['total']:,}</b>مکان دارای نام</div>
<div><b>{stats['buildings']:,}</b>ساختمان</div>
<div><b>{stats['streets']:,}</b>قطعه خیابان</div>
<div><b>{stats['street_names']:,}</b>نام خیابان یکتا</div>
<div><b>{AREA_FA}</b>کیلومترمربع</div>
</div>
<h2>۱. روش کار</h2>
<p>داده‌ها از پایگاه داده آزاد OpenStreetMap (استخراج رسمی ایران، تاریخ به‌روزرسانی دسامبر ۲۰۲۶) گرفته شده است.
مرز منطقه {REGION_FA} از رابطه اداری شماره {REL_ID} استخراج شد و همه عوارض نقطه‌ای، خطی و سطحی که مرکز آن‌ها داخل این چندضلعی است انتخاب شدند.
سپس داده‌ها پاک‌سازی، یکسان‌سازی و دسته‌بندی شدند.
لایه مکان‌ها فقط عوارض دارای نام را دارد. ساختمان‌ها و عارضه‌های راه در فایل‌های جداگانه و به‌صورت خام نگه داشته شدند
تا با فهرست مکان‌ها قاطی نشوند.</p>
<h2>۲. تعداد رکورد به تفکیک گروه</h2>
<table><tr><th>گروه</th><th>تعداد</th><th>سهم</th></tr>{grows}</table>
<h2>۳. پرتکرارترین انواع</h2>
<table><tr><th>گروه</th><th>نوع</th><th>تعداد</th><th>نمودار</th></tr>{crows}</table>
<h2>۴. خیابان‌های اصلی (بر اساس مجموع طول قطعات)</h2>
<table><tr><th>#</th><th>نام خیابان</th><th>طول (کیلومتر)</th><th></th></tr>{srows}</table>
<h2>۵. کیفیت داده</h2>
<table>
<tr><th>شاخص</th><th>تعداد رکورد</th></tr>
<tr><td>دارای شماره تلفن</td><td>{stats['with_phone']:,}</td></tr>
<tr><td>دارای وبگاه</td><td>{stats['with_web']:,}</td></tr>
<tr><td>دارای ساعت کاری</td><td>{stats['with_hours']:,}</td></tr>
<tr><td>دارای آدرس</td><td>{stats['with_addr']:,}</td></tr>
</table>
<h2>۶. محدودیت‌ها</h2>
<div class="note">
<p><b>این داده از گوگل مپ نیست.</b> استخراج انبوه از Google Maps با شرایط استفاده گوگل و قوانین آن مغایر است و فقط با
Places API و هزینه پرداختی انجام می‌شود. داده بالا از OpenStreetMap است که آزاد و قابل استفاده است.</p>
<p>پوشش OpenStreetMap در تهران کامل نیست. برای نمونه فقط {stats['with_phone']:,} رکورد از {stats['total']:,} رکورد شماره تلفن دارد.
برای داده کامل تجاری، استفاده از Google Places API یا کسب‌وکارهای ایرانی لازم است.</p>
</div>
<h2>۷. فایل‌های خروجی</h2>
<table>
<tr><th>فایل</th><th>محتوا</th></tr>
<tr><td>region{REGION}_pois.xlsx</td><td>کاربرگ اکسل با شیت جداگانه برای هر گروه</td></tr>
<tr><td>region{REGION}_pois.csv</td><td>فقط مکان‌های دارای نام (UTF-8)</td></tr>
<tr><td>region{REGION}_streets.csv</td><td>لایه خام قطعات خیابان با طول و مشخصات</td></tr>
<tr><td>region{REGION}_buildings.csv</td><td>لایه خام ساختمان‌ها، شامل ساختمان‌های بی‌نام</td></tr>
<tr><td>region{REGION}_road_features.csv</td><td>لایه خام عارضه‌های راه و علائم ترافیکی</td></tr>
<tr><td>region{REGION}_pois.geojson</td><td>لایه مکانی مکان‌های دارای نام برای GIS</td></tr>
<tr><td>region{REGION}_buildings.geojson</td><td>لایه مکانی ساختمان‌ها برای GIS</td></tr>
<tr><td>region{REGION}_areas.geojson</td><td>مرز محله‌ها و نواحی داخل منطقه</td></tr>
<tr><td>region{REGION}_report.html</td><td>همین گزارش</td></tr>
<tr><td>region{REGION}_map.html</td><td>نقشه تعاملی با فیلتر گروه</td></tr>
<tr><td>region{REGION}_neighbourhoods.csv</td><td>جمعیت، تعداد خدمات و خدمات به ازای جمعیت هر محله</td></tr>
<tr><td>region{REGION}_access_points.csv</td><td>فاصله هر مکان تا نزدیک‌ترین داروخانه، مدرسه، پارک و ایستگاه</td></tr>
<tr><td>region{REGION}_access_report.html</td><td>گزارش جمعیت و دسترسی به خدمات</td></tr>
</table>
</body></html>"""
open("out/region%s_report.html" % REGION, "w", encoding="utf-8").write(report)
print("report + map written")

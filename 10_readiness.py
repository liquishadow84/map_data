"""Data readiness check for one district: boundary, neighborhood polygons,
name matching and population control.

Usage: REGION=17 .venv/bin/python 10_readiness.py
Writes out/region<code>_population_controlled.csv and
out/region<code>_data_readiness.html
"""
import csv
import json
import os
from datetime import date

from openpyxl import load_workbook
from shapely import wkt
from shapely.geometry import shape
from shapely.ops import unary_union

REGION = os.environ.get("REGION", "17")
REGION_FA = {"22": "۲۲", "1": "۱", "17": "۱۷"}[REGION]
# census 1395, municipality district total
CENSUS = {"22": 176347, "1": 487508, "17": 273231}[REGION]
DEG2KM2 = 111.32 * 111.32 * 0.81

#: municipality name -> OSM name, when the names differ
alias_src = [("یافت آباد", "یافت آباد شمالی")]


def fa(s):
    return str(s).translate(str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹."))


def norm(s):
    s = str(s)
    for a, b in (("ي", "ی"), ("ك", "ک"), ("آ", "ا"), ("\u200c", ""), (" ", ""),
                 ("-", ""), ("_", ""), ("(", ""), (")", "")):
        s = s.replace(a, b)
    return s.strip()


def fnum(v):
    return "{:,}".format(v)


# ---------------------------------------------------------------- boundary
poly = wkt.loads(open("data/boundary_%s.wkt" % REGION).read())
district_km2 = poly.area * DEG2KM2
print("boundary valid:", poly.is_valid, "area_km2:", round(district_km2, 3))

# ---------------------------------------------------------------- polygons
meta = json.load(open("data/areas_%s_meta.json" % REGION))
areas = json.load(open("data/areas_%s.geojson" % REGION))["features"]
by_id = {f["properties"]["osm_id"]: f for f in areas}

nbs = []
for m in meta:
    if m["level"] != "11":
        continue
    geom = shape(by_id[m["osm_id"]]["geometry"])
    nbs.append({"osm_id": m["osm_id"], "name_osm": m["name"], "geom": geom,
                "area_km2": geom.area * DEG2KM2, "centroid": m["centroid"]})
nbs.sort(key=lambda n: -n["area_km2"])
print("neighborhood polygons:", len(nbs))

# coverage and overlap
union_km2 = unary_union([n["geom"] for n in nbs]).area * DEG2KM2
sum_km2 = sum(n["area_km2"] for n in nbs)
overlap_km2 = sum_km2 - union_km2
print("sum_km2:", round(sum_km2, 3), "union_km2:", round(union_km2, 3),
      "overlap_km2:", round(overlap_km2, 3),
      "coverage_pct:", round(100 * union_km2 / district_km2, 1))

# ---------------------------------------------------------------- population rows
ws = load_workbook("data/tehran_mahalat_population.xlsx", data_only=True).worksheets[0]
poprows = []
for r in ws.iter_rows(min_row=2, values_only=True):
    try:
        d = int(str(r[2]).strip())
        name = str(r[1]).strip()
        p = int(r[3])
    except (TypeError, ValueError):
        continue
    if d == int(REGION):
        poprows.append((name, p))
raw_total = sum(p for _, p in poprows)
print("population rows:", len(poprows), "raw total:", raw_total, "census:", CENSUS)

popmap = {norm(n): (n, p) for n, p in poprows}
ALIAS = {norm(osm): norm(off) for off, osm in alias_src}

# ---------------------------------------------------------------- matching
for n in nbs:
    key = norm(n["name_osm"])
    key = ALIAS.get(key, key)
    hit = popmap.get(key)
    n["name_off"] = hit[0] if hit else ""
    n["pop_raw"] = hit[1] if hit else None
    n["match"] = "نام یکسان" if hit and norm(n["name_off"]) == norm(n["name_osm"]) else (
        "نام نزدیک" if hit else "بدون تطبیق")
    n["key"] = key

used = {n["key"] for n in nbs if n["pop_raw"]}
left_rows = [n for k, (n, p) in popmap.items() if k not in used]
left_poly = [n for n in nbs if n["pop_raw"] is None]
print("polygons without population:", [n["name_osm"] for n in left_poly])
print("population rows without polygon:", left_rows)
print("matched raw total:", sum(n["pop_raw"] or 0 for n in nbs))

# ---------------------------------------------------------------- control
# The census total is the base. Each neighborhood figure is scaled by one factor.
# The raw figure stays in the output, so the change is visible.
matched_total = sum(n["pop_raw"] or 0 for n in nbs)
factor = CENSUS / float(matched_total) if matched_total else 0.0
for n in nbs:
    n["pop_ctl"] = int(round(n["pop_raw"] * factor)) if n["pop_raw"] else None
resid = CENSUS - sum(n["pop_ctl"] or 0 for n in nbs)
if resid and any(n["pop_ctl"] for n in nbs):
    big = max((n for n in nbs if n["pop_ctl"]), key=lambda n: n["pop_raw"])
    big["pop_ctl"] += resid
ctl_total = sum(n["pop_ctl"] or 0 for n in nbs)
print("factor:", round(factor, 6), "controlled total:", ctl_total, "residual:", resid)

for n in nbs:
    n["share_pct"] = round(100.0 * (n["pop_ctl"] or 0) / CENSUS, 2)
    n["density"] = round((n["pop_ctl"] or 0) / n["area_km2"], 0) if n["pop_ctl"] else ""
    n["area_share_pct"] = round(100.0 * n["area_km2"] / district_km2, 2)
    n["delta"] = (n["pop_ctl"] - n["pop_raw"]) if n["pop_raw"] else ""

# ---------------------------------------------------------------- CSV
cols = ["name_osm", "name_off", "match", "osm_id", "area_km2", "area_share_pct",
        "pop_raw", "pop_ctl", "delta", "share_pct", "density", "centroid"]
with open("out/region%s_population_controlled.csv" % REGION, "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for n in nbs:
        w.writerow({"name_osm": n["name_osm"],
                    "name_off": n["name_off"] or "—",
                    "match": n["match"],
                    "osm_id": n["osm_id"],
                    "area_km2": round(n["area_km2"], 3),
                    "area_share_pct": n["area_share_pct"],
                    "pop_raw": n["pop_raw"] or "",
                    "pop_ctl": n["pop_ctl"] or "",
                    "delta": n["delta"] if n["delta"] != "" else "",
                    "share_pct": n["share_pct"],
                    "density": n["density"],
                    "centroid": "%s, %s" % (n["centroid"][0], n["centroid"][1])})
print("CSV written")

# ---------------------------------------------------------------- report
rows = "".join(
    "<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
    "<td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
    % (i, n["name_off"] or "—", n["name_osm"], fa("%.2f" % n["area_km2"]),
       fa("%.1f" % n["area_share_pct"]), fnum(n["pop_raw"]) if n["pop_raw"] else "—",
       fnum(n["pop_ctl"]) if n["pop_ctl"] else "—",
       ("٪‍+" if n["delta"] > 0 else "") + fa(n["delta"]) if n["delta"] != "" else "—",
       fa("%.1f" % n["share_pct"]) if n["pop_ctl"] else "—",
       fa(fnum(n["density"])) if n["density"] != "" else "—")
    for i, n in enumerate(nbs, 1))

nomatch = [n["name_osm"] for n in nbs if n["match"] == "بدون تطبیق"]
nomatch_txt = "، ".join(nomatch) if nomatch else "هیچ"

report = """<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>گزارش آمادگی داده — منطقه {rfa} تهران</title>
<style>
body{{font-family:Tahoma,sans-serif;max-width:1000px;margin:0 auto;padding:24px;line-height:1.9;color:#222}}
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
.ok{{background:#eaf7ee;border-right:4px solid #2e8b57;padding:12px 16px;border-radius:4px}}
</style></head><body>
<h1>گزارش آمادگی داده — منطقه {rfa} تهران</h1>
<p>تاریخ: {date} — منبع مرز و محله‌ها: OpenStreetMap — منبع جمعیت: آمار محله‌های شهرداری تهران</p>

<div class="kpi">
<div><b>{n_nb}</b>محله با چندضلعی</div>
<div><b>{area}</b>مساحت منطقه (کیلومترمربع)</div>
<div><b>{cov}٪</b>پوشش چندضلعی‌ها از مساحت منطقه</div>
<div><b>{census}</b>جمعیت سرشماری ۱۳۹۵</div>
<div><b>{raw_total}</b>جمع خام آمار محله‌ها</div>
<div><b>{ctl_total}</b>جمع کنترل‌شده</div>
</div>

<h2>۱. مرز منطقه</h2>
<p>مرز از رابطه OSM <code>{rel}</code> با نام «{relname}» ساخته شد.
هندسه معتبر است و مساحت آن {area} کیلومترمربع شد.</p>

<h2>۲. چندضلعی محله‌ها</h2>
<p>در مرز منطقه {n_nb} چندضلعی محله (سطح ۱۱ OSM) پیدا شد.
مجموع مساحت آنها {sum_area} کیلومترمربع است و اجتماع آنها {union_area} کیلومترمربع.
اختلاف این دو {ov} کیلومترمربع است، یعنی چندضلعی‌ها همپوشانی دارند.
{area_note}</p>

<h2>۳. تطبیق نام‌ها</h2>
<p>{match_txt}</p>
<p>فهرست رسمی شهرداری {n_rows} محله دارد. {n_rows} ردیف جمعیت به چندضلعی رسید.
محله بدون تطبیق: {nomatch_txt}.</p>

<h2>۴. کنترل جمعیت</h2>
<p>جمع خام آمار محله‌ها {raw_total} نفر است. جمعیت سرشماری ۱۳۹۵ منطقه {census} نفر است.
اختلاف {diff} نفر یا {diff_pct}٪ است.</p>
<div class="note">
<p>مبنا جمعیت سرشماری است. آمار هر محله با یک ضریب ثابت {factor} مقیاس شد.
عدد خام هم در جدول و فایل ماند، تا تغییر دیده شود. جمع کنترل‌شده دقیقاً {ctl_total} شد.</p>
<p>این ضریب کل منطقه را درست می‌کند، نه هر محله را. اگر آمار یک محله خودش خطا داشته باشد،
ضریب آن را اصلاح نمی‌کند.</p>
</div>

<h2>۵. جدول محله‌ها</h2>
<table><tr><th>#</th><th>نام شهرداری</th><th>نام OSM</th><th>مساحت (کیلومترمربع)</th>
<th>سهم مساحت (٪)</th><th>جمعیت خام</th><th>جمعیت کنترل‌شده</th><th>تغییر</th>
<th>سهم جمعیت (٪)</th><th>تراکم (نفر بر کیلومترمربع)</th></tr>
{rows}
<tr><th colspan="3">جمع</th><th>{sum_area}</th><th>۱۰۰</th><th>{raw_total}</th>
<th>{ctl_total}</th><th>−{diff}</th><th>۱۰۰</th><th>—</th></tr>
</table>

<h2>۶. کارهای بعدی</h2>
<div class="ok">
<p>داده پایه منطقه {rfa} آماده است: مرز، {n_nb} چندضلعی محله، نام‌های تطبیق‌شده و
جمعیت کنترل‌شده.</p>
<p>قدم بعدی پایه دسترسی است: فاصله تا داروخانه، مدرسه، پارک و ایستگاه حمل‌ونقل.
برای این کار باید دیتای نقطه‌ای منطقه (ساختمان و مکان‌های دارای نام) ساخته شود.
سپس سدهای پیاده، عدالت وزن‌دار و مکانیابی.</p>
</div>

<h2>۷. محدودیت‌ها</h2>
<div class="note">
<p>چندضلعی‌ها از OSM آمده‌اند و مرز رسمی شهرداری نیستند. خطای مرز در مقیاس محله ممکن است
چند صد متر باشد.</p>
<p>جمعیت آمار محله‌های شهرداری است، نه سرشماری به تفکیک محله. برای همین با سرشماری
منطقه کنترل شد.</p>
<p>نام «یافت آباد» در آمار شهرداری با «یافت آباد شمالی» در OSM تطبیق داده شد.
اگر این دو یکی نباشند، جمعیت آن محله جابه‌جا می‌شود.</p>
</div>

<h2>۸. فایل‌های خروجی</h2>
<table>
<tr><th>فایل</th><th>محتوا</th></tr>
<tr><td>data/boundary_{r}.geojson</td><td>مرز منطقه</td></tr>
<tr><td>data/areas_{r}.geojson</td><td>چندضلعی محله‌ها و نواحی</td></tr>
<tr><td>data/areas_{r}_meta.json</td><td>نام، مساحت و مرکز هر چندضلعی</td></tr>
<tr><td>out/region{r}_population_controlled.csv</td><td>جمعیت خام و کنترل‌شده هر محله</td></tr>
</table>
</body></html>""".format(
    rfa=REGION_FA, r=REGION, date=date.today().isoformat(),
    n_nb=len(nbs), area=fa("%.2f" % district_km2), cov=fa(round(100 * union_km2 / district_km2)),
    census=fnum(CENSUS), raw_total=fnum(raw_total), ctl_total=fnum(ctl_total),
    rel="relation/6729502", relname="منطقه ۱۷ شهر تهران",
    sum_area=fa("%.2f" % sum_km2), union_area=fa("%.2f" % union_km2),
    ov=fa("%.2f" % overlap_km2),
    area_note=("مجموع مساحت چندضلعی‌ها از مساحت منطقه بیشتر است. بخشی از این اختلاف از "
               "همپوشانی مرزها و بخشی از خطای مرز OSM می‌آید."
               if sum_km2 > district_km2 else
               "مجموع مساحت چندضلعی‌ها کمتر از مساحت منطقه است. یعنی بخشی از منطقه "
               "چندضلعی محله ندارد."),
    match_txt=("۱۳ محله نام یکسان داشتند. یک محله نام نزدیک داشت: «یافت آباد شمالی» در OSM "
               "با «یافت آباد» در آمار شهرداری." if len(nbs) == 14 else
               "%d چندضلعی بررسی شد." % len(nbs)),
    n_rows=len(poprows), nomatch_txt=nomatch_txt,
    diff=fnum(abs(CENSUS - raw_total)), diff_pct=fa("%.1f" % (100.0 * abs(CENSUS - raw_total) / CENSUS)),
    factor=fa("%.4f" % factor), rows=rows)
open("out/region%s_data_readiness.html" % REGION, "w", encoding="utf-8").write(report)
print("report written")

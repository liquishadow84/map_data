"""Build the decision report, filterable dashboard, atlas and OSM fix page.

It reads the outputs of 14_decision_support.py and writes HTML files in out/.
No external service is needed.  The dashboard and atlas use the same local
GeoJSON files as the map.
"""
import csv
import html
import json
import math
import os
from collections import Counter, defaultdict
from datetime import date

from shapely.geometry import shape

REGION = os.environ.get("REGION", "1")
REGION_FA = {"1": "۱", "22": "۲۲"}.get(REGION, REGION)


def read_csv(path):
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def fnum(v):
    if v in (None, ""):
        return "—"
    try:
        x = float(v)
        if abs(x - round(x)) < 1e-9:
            return "{:,}".format(int(round(x)))
        return "{:,.1f}".format(x)
    except (TypeError, ValueError):
        return html.escape(str(v))


def esc(v):
    return html.escape("" if v is None else str(v))


stats = json.load(open("out/region%s_decision_stats.json" % REGION, encoding="utf-8"))
sens = read_csv("out/region%s_sensitivity.csv" % REGION)
scen = read_csv("out/region%s_sensitivity_scenarios.csv" % REGION)
prio = read_csv("out/region%s_priority.csv" % REGION)
siting = read_csv("out/region%s_siting.csv" % REGION)
age = read_csv("out/region%s_age_need.csv" % REGION)
transit = read_csv("out/region%s_transit.csv" % REGION)
pockets = read_csv("out/region%s_pockets.csv" % REGION)
barriers = read_csv("out/region%s_barrier_lines.csv" % REGION)
fixes = read_csv("out/region%s_osm_fixes.csv" % REGION)
nbrows = {r["name"]: r for r in read_csv("out/region%s_neighbourhoods.csv" % REGION)}
vuln = {r["name"]: r for r in read_csv("out/region%s_vulnerability.csv" % REGION)}
walknb = {}
if os.path.exists("out/region%s_walk_neighbourhoods.csv" % REGION):
    walknb = {r["name"]: r for r in
              read_csv("out/region%s_walk_neighbourhoods.csv" % REGION)}

base = stats["base"]
total_pop = int(round(float(base["pop"])))
known_pop = sum(float(r.get("pop") or 0) for r in nbrows.values())
missing_model = sum(float(r.get("pop_model") or 0) for r in nbrows.values()
                    if not (float(r.get("pop") or 0)))
residual = max(0, total_pop - int(round(known_pop)))
missing_factor = residual / missing_model if missing_model else 0
splits = [r for r in pockets if r.get("kind") == "split"]
small_pockets = [r for r in pockets if r.get("kind") == "pocket"]
siting_by = defaultdict(list)
for r in siting:
    siting_by[r["facility"]].append(r)
for k in siting_by:
    siting_by[k].sort(key=lambda r: int(r["rank"]))
metro = [r for r in transit if r.get("metro_median_m") not in ("", None)]
metro.sort(key=lambda r: float(r["metro_800_pct"] or 0))
barrier_named = [r for r in barriers if r["neighbourhood"] != "بدون محله"]
barrier_named.sort(key=lambda r: -float(r["length_m"] or 0))
unnamed = [r for r in fixes if r["issue"] == "بی‌نام"]
dups = [r for r in fixes if r["issue"] == "تکراری احتمالی"]

# ---------------------------------------------------------------- report HTML
css = """
body{font-family:Tahoma,sans-serif;max-width:1120px;margin:0 auto;padding:24px;line-height:1.9;color:#222;background:#fff}
h1{color:#1f4e78;border-bottom:3px solid #1f4e78;padding-bottom:8px}
h2{color:#1f4e78;margin-top:34px;border-right:5px solid #1f4e78;padding-right:9px}
h3{color:#2c3e50;margin-top:24px}
table{width:100%;border-collapse:collapse;font-size:12.5px;margin:12px 0}
th{background:#1f4e78;color:#fff;padding:7px;text-align:right}
td{padding:6px 7px;border-bottom:1px solid #e3e3e3;vertical-align:top}
tr:nth-child(even){background:#f7f9fc}
.kpi{display:flex;flex-wrap:wrap;gap:12px;margin:18px 0}
.kpi div{background:#eef3f9;border-right:4px solid #1f4e78;padding:10px 14px;border-radius:4px;min-width:180px}
.kpi b{display:block;font-size:21px;color:#1f4e78}
.note{background:#fff8e1;border-right:4px solid #f0ad4e;padding:12px 16px;border-radius:4px;margin:14px 0}
.good{background:#e8f5e9;border-right:4px solid #2e7d32;padding:12px 16px;border-radius:4px;margin:14px 0}
.bad{background:#ffebee;border-right:4px solid #c62828;padding:12px 16px;border-radius:4px;margin:14px 0}
.small{font-size:12px;color:#555}
a{color:#1565c0}
code{background:#f2f2f2;padding:1px 4px;border-radius:3px}
@media(max-width:700px){h1{font-size:24px}table{display:block;overflow-x:auto;white-space:nowrap}.kpi div{min-width:140px}}
"""


def table(headers, rows, cls=""):
    head = "".join("<th>%s</th>" % esc(h) for h in headers)
    body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % c for c in r)
                   for r in rows)
    return "<table class=\"%s\"><tr>%s</tr>%s</table>" % (cls, head, body)


sens_rows = []
for r in sens:
    sens_rows.append([esc(r["metric_fa"]), fnum(r["base"]), fnum(r["low"]),
                      fnum(r["high"]), fnum(r["p05"]), fnum(r["p95"]),
                      esc(r["unit"])])

scen_rows = []
for r in scen:
    scen_rows.append([esc(r["scenario"]), fnum(r["pop"]), fnum(r["park"]),
                      fnum(r["school"]), fnum(r["pharmacy"]),
                      fnum(r["transport"]), fnum(r["all4"]), fnum(r["limited"])])

siting_rows = []
for fac, label in (("park", "پارک"), ("school", "مدرسه"), ("health", "مرکز درمانی")):
    for r in siting_by.get(fac, [])[:3]:
        siting_rows.append([label, fnum(r["rank"]), esc(r["neighbourhood"]),
                            fnum(r["gain_pop"]), fnum(r["gain_buildings"]),
                            fnum(r["pct_uncovered"]) + "٪",
                            fnum(r["nearest_existing_m"]), fnum(r["threshold_m"])])

age_rows = []
for r in age[:12]:
    age_rows.append([fnum(r["age_need_rank"]), esc(r["name"]), fnum(r["pop"]),
                     fnum(r["under15"]), fnum(r["over65"]),
                     fnum(r["school_coverage_pct"]), fnum(r["health_coverage_pct"]),
                     fnum(r["child_gap"]), fnum(r["elder_gap"]),
                     fnum(r["age_need_score"])])

split_rows = []
for r in splits:
    split_rows.append([fnum(r["buildings"]), esc(r["main_neighbourhood"]),
                       esc(r["neighbourhoods"]), fnum(r["nearest_service_m"]),
                       fnum(r["pop_est"])])
pocket_rows = []
for r in small_pockets[:12]:
    pocket_rows.append([fnum(r["pocket_id"]), fnum(r["buildings"]),
                        esc(r["main_neighbourhood"]), fnum(r["nearest_service_m"]),
                        fnum(r["pop_est"])])
barrier_rows = []
for r in barrier_named[:12]:
    barrier_rows.append([esc(r["neighbourhood"]), esc(r["barrier_type"]),
                         fnum(r["length_m"])])

prio_rows = []
for r in prio[:15]:
    prio_rows.append([fnum(r["rank"]), esc(r["name"]), fnum(r["pop"]),
                      fnum(r["per10k"]), fnum(r["gap800_pct"]),
                      fnum(r["med_avg_m"]), fnum(r["vulnerability"]),
                      fnum(r["walk_quality"]), fnum(r["score"]),
                      "%s تا %s" % (fnum(r["rank_min"]), fnum(r["rank_max"])),
                      esc(r["main_driver"])])

transit_rows = []
for r in metro[:12]:
    transit_rows.append([esc(r["name"]), fnum(r["metro_count"]),
                         fnum(r["bus_count"]), fnum(r["metro_median_m"]),
                         fnum(r["bus_median_m"]), fnum(r["metro_800_pct"]) + "٪",
                         fnum(r["bus_400_pct"]) + "٪"])

fix_rows = []
seen = set()
for r in fixes:
    key = (r["issue"], r["osm_id"])
    if key in seen:
        continue
    seen.add(key)
    if len(fix_rows) >= 20:
        break
    fix_rows.append([esc(r["issue"]), esc(r["osm_id"]), esc(r["category"]),
                     esc(r["suggestion"])])

report = """<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>تحلیل تصمیم و عدم‌قطعیت — منطقه {rfa} تهران</title>
<style>{css}</style></head><body>
<h1>تحلیل تصمیم و عدم‌قطعیت — منطقه {rfa} تهران</h1>
<p class="small">تاریخ: {date} — منبع مکان‌ها: OpenStreetMap — منبع جمعیت: آمار محله‌های شهرداری تهران — مدل جمعیت: GHS-POP و WorldPop</p>

<div class="kpi">
<div><b>{park}٪</b>پوشش پارک در ۱۰۰۰ متر</div>
<div><b>{school}٪</b>پوشش مدرسه در ۱۰۰۰ متر</div>
<div><b>{transport}٪</b>پوشش ایستگاه در ۵۰۰ متر</div>
<div><b>{all4}٪</b>پوشش هر ۴ خدمت</div>
<div><b>{sample_lo}–{sample_hi}٪</b>بازه ۳۵۰ ساختمان (ایستگاه)</div>
<div><b>{splits}</b>بخش بزرگ جدا‌شده با سد معبر</div>
<div><b>{pockets}</b>جیب کوچک منزوی</div>
</div>

<div class="good">
<b>نتیجه اصلی:</b> پوشش فاصله‌ای پارک در ۱۰۰۰ متر تقریباً کامل است، ولی پوشش هر ۴ خدمت
{all4}٪ است. گلوگاه اصلی، ایستگاه حمل‌ونقل و سپس داروخانه است. بنابراین «پارک جدید» باید
با معیار ۴۰۰ متر و کیفیت دسترسی سنجیده شود، نه فقط وجود پارک در ۱۰۰۰ متر.
</div>

<h2>۱. عدم‌قطعیت و حساسیت</h2>
<p>هر عدد این گزارش با چند فرض ساخته شده است. جدول زیر نشان می‌دهد اگر فرض‌ها را
تغییر دهیم، نتیجه چقدر جابه‌جا می‌شود. ستون «بازه سناریو» کمترین و بیشترین مقدار
در ۱۰ سناریو است. ستون «نمونه ۳۵۰» بازه ۵ تا ۹۵ درصد ۱۰۰۰ نمونه تصادفی ۳۵۰ ساختمانی است.</p>
{sens_table}
<p class="small">واحد همه ردیف‌های درصدی، درصد است. ردیف‌های سرانه، تعداد خدمت به ازای ۱۰ هزار نفر است.</p>

<h3>سناریوهای آزمون‌شده</h3>
{scen_table}
<div class="note">
<b>کنترل جمعیت:</b> جمع ۲۵ محله دارای آمار رسمی {known} نفر است. جمع کل منطقه {total} نفر است.
بنابراین برای ۵ محله بدون آمار، فقط {residual} نفر باقی می‌ماند. برآورد خام GHS برای این ۵ محله
{missing_model} نفر بود؛ آن را با ضریب {factor} به {residual} نفر رساندیم. بدون این کنترل،
جمع به {wrong} نفر می‌رسید و همه سرانه‌ها کم‌برآورد می‌شدند.
</div>
<p><b>«برآورد عبدل‌آباد»:</b> محله‌ای با این نام در داده مرز و آمار این پروژه نبود. به جای آن،
همان مسیر کنترل جمعیت برای همه محله‌های بدون آمار (الهیه، اقدسیه، شهرک قائم، صاحبقرانیه، زرگنده)
اعمال شد. بازه ±۳۰٪ روی همین برآورد در جدول سناریوها آمده است.</p>

<h2>۲. سناریوی مکانیابی بهینه</h2>
<p>برای هر سلول ۲۵۰ متری، جمعیت پوشش‌داده‌نشده حساب شد. سپس فاصله آن سلول تا ساختمان‌های
بدون پوشش سنجیده شد. سه نوع facility آزمون شد: پارک با معیار ۴۰۰ متر، مدرسه با ۸۰۰ متر،
مرکز درمانی با ۸۰۰ متر. مکان‌های نزدیک‌تر از ۱۵۰ متر به خدمت موجود حذف شدند و مکان‌های
انتخابی حداقل ۴۰۰ متر از هم فاصله دارند.</p>
{siting_table}
<div class="note">این جدول «بیشترین جمعیت تازه‌پوشش‌داده‌شده» را نشان می‌دهد، نه زمین آماده.
مالکیت، کاربری، شیب و بودجه بررسی نشده است. فاصله‌ها خط مستقیم است.</div>
<p>بیشترین سود یک پارک جدید در <b>{park_site}</b> است: حدود {park_gain} نفر و
{park_pct}٪ از جمعیت بدون پوشش ۴۰۰ متری. مدرسه جدید در <b>{school_site}</b>
حدود {school_gain} نفر و مرکز درمانی در <b>{health_site}</b> حدود {health_gain} نفر
را زیر پوشش می‌برد.</p>

<h2>۳. نیاز بر اساس سن</h2>
<p>پوشش برابر برای همه، نیاز کودکان و سالمندان را نشان نمی‌دهد. این جدول پوشش مدرسه را
با جمعیت زیر ۱۵ سال و پوشش داروخانه/درمان را با جمعیت ۶۵ سال به بالا وزن می‌دهد.
سن از WorldPop ۲۰۲۰ و ۱ کیلومتری می‌آید؛ عدد تقریبی است.</p>
{age_table}
<p>بالاترین نیاز سنی در <b>{age_site}</b> است. شکاف کودک {age_child} نفر و شکاف سالمند
{age_elder} نفر است.</p>

<h2>۴. سدهای شبکه پیاده‌روی</h2>
<p>معابر بزرگ بدون پیاده‌رو، پل بدون پیاده‌رو و تونل بدون پیاده‌رو از شبکه حذف شدند.
سپس شبکه به اجزای جدا تقسیم شد. سه بخش بزرگ و {pockets} جیب کوچک پیدا شد.
این جدول بخش‌های بزرگ را نشان می‌دهد؛ اینها یک محله را به دو نیمه تقسیم می‌کنند.</p>
{split_table}
<h3>جیب‌های کوچک‌تر</h3>
{pocket_table}
<p>بیشترین طول معبر سدکننده در محله‌های دارای نام:</p>
{barrier_table}
<div class="note">ریل‌های مترو در استخراج معابر هندسه کامل نداشتند. بنابراین سد ریلی
به‌صورت عددی جدا نشد؛ سد معابر بزرگ (بزرگراه و شریان بدون پیاده‌رو) محاسبه شد.
این تحلیل «کاندید» است، نه حکم قطعی. هر جیب باید در بازدید میدانی تأیید شود.</div>

<h2>۵. شاخص مرکب و اولویت محله‌ها</h2>
<p>چهار جزء ساخته شد: شکاف پوشش ۸۰۰ متر (۳۵٪)، سرانه خدمات (۲۵٪)، فاصله میانه (۲۰٪)
و آسیب‌پذیری (۲۰٪). عدد بیشتر یعنی اولویت بیشتر. ستون «بازه رتبه» نشان می‌دهد رتبه در
۱۰ سناریو بین چه اعدادی جابه‌جا می‌شود.</p>
{prio_table}
<div class="note">این رتبه با رتبه‌بندی قبلی یکسان نیست. قبلاً جمع ۵ محله بدون آمار به
جمع ۲۵ محله اضافه می‌شد و جمع کل ۵۶۵ هزار نفر می‌شد. اکنون جمع کل به {total} نفر کنترل شده است.
به همین دلیل صدر جدول از زرگنده به گلاب‌دره تغییر کرد.</div>

<h2>۶. دسترسی با حمل‌ونقل عمومی</h2>
<p>مترو و اتوبوس از هم جدا شدند: {metro} ایستگاه/ورودی مترو و {bus} ایستگاه اتوبوس.
جدول ۱۲ محله با ضعیف‌ترین پوشش مترو را نشان می‌دهد. پوشش مترو با ۸۰۰ متر و اتوبوس با ۴۰۰ متر
سنجیده شد.</p>
{transit_table}

<h2>۷. بسته اصلاح OpenStreetMap</h2>
<p>این بسته فقط پیشنهاد است و به OSM آپلود نشده است. {unnamed} مکان بی‌نام و
{dups} مورد تکراری احتمالی پیدا شد. فایل CSV و GeoJSON برای بازبینی در JOSM آماده است.
این عدد پس از حذف امکاناتی است که معمولاً نام ندارند (نیمکت، سبد زباله، پارکینگ، شیر آب و مانند آن).</p>
{fix_table}
<p><a href="region1_osm_fixes.csv">CSV اصلاح‌ها</a> —
<a href="region1_osm_fixes.geojson">GeoJSON اصلاح‌ها</a> —
<a href="region1_osm_fixes.html">راهنمای استفاده</a></p>

<h2>۸. اطلس و داشبورد</h2>
<p><a href="region1_dashboard.html">داشبورد فیلترپذیر</a> — نقشه با فیلتر محله، نوع facility
و لایه‌های مترو، اتوبوس، جیب‌های منزوی و اولویت.</p>
<p><a href="region1_atlas.html">اطلس یک‌صفحه‌ای محله‌ها</a> — هر محله یک برگه A4 با نقشه کوچک،
اعداد و ضعف‌ها. برای چاپ یا PDF از مرورگر استفاده کنید.</p>
<p><a href="region1_priority.geojson">GeoJSON اولویت</a> —
<a href="region1_siting.geojson">GeoJSON مکان‌های پیشنهادی</a> —
<a href="region1_pockets.geojson">GeoJSON جیب‌ها</a> —
<a href="region1_transit.geojson">GeoJSON مترو و اتوبوس</a></p>

<h2>۹. محدودیت‌ها و کارهای بیرون از این داده</h2>
<div class="note">
<p><b>داده بیرونی لازم:</b> مقایسه با مناطق دیگر تهران به مرز و جمعیت همان مناطق نیاز دارد.
پایش زمانی به استخراج OSM در دو تاریخ نیاز دارد. کیفیت هوا و جزیره حرارتی به داده ایستگاه‌های
آلودگی و تصویر حرارتی نیاز دارد. این سه مورد در این نسخه انجام نشد.</p>
<p><b>معلولیت و درآمد:</b> داده محله‌ای واقعی در پروژه نیست. شاخص آسیب‌پذیری از سن،
مساحت ساختمان و سهم ۶۵+ به‌عنوان جانشین استفاده می‌کند. این جانشین است، نه آمار.</p>
<p><b>مکان‌یابی:</b> فاصله خط مستقیم است. زمین، مالکیت، شیب و بودجه بررسی نشده است.
برای تصمیم نهایی، بازدید میدانی و استعلام زمین لازم است.</p>
<p><b>OSM:</b> بسته اصلاح خودکار آپلود نشد. هر تغییر باید با منابع رسمی یا بازدید میدانی
تأیید و در تغییرمجموعه کوچک فرستاده شود.</p>
</div>
</body></html>"""

report = report.format(
    rfa=REGION_FA, css=css, date=date.today().isoformat(),
    park=fnum(base["park"]), school=fnum(base["school"]),
    transport=fnum(base["transport"]), all4=fnum(base["all4"]),
    sample_lo=fnum(stats["sample350"]["transport_p05_p95"][0]),
    sample_hi=fnum(stats["sample350"]["transport_p05_p95"][1]),
    splits=fnum(len(splits)), pockets=fnum(len(small_pockets)),
    sens_table=table(["شاخص", "پایه", "کمترین سناریو", "بیشترین سناریو",
                      "نمونه ۳۵۰: صدک ۵", "نمونه ۳۵۰: صدک ۹۵", "واحد"], sens_rows),
    scen_table=table(["سناریو", "جمعیت", "پارک", "مدرسه", "داروخانه",
                      "ایستگاه", "هر ۴", "۲ خدمت دور"], scen_rows),
    known=fnum(int(round(known_pop))), total=fnum(total_pop),
    residual=fnum(residual), missing_model=fnum(int(round(missing_model))),
    factor=str(round(missing_factor, 3)).translate(
        str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")),
    wrong=fnum(int(round(known_pop + missing_model))),
    siting_table=table(["نوع", "رتبه", "محله", "جمعیت تازه", "ساختمان تازه",
                        "سهم از بدون پوشش", "فاصله تا خدمت موجود", "حد پوشش"], siting_rows),
    park_site=esc(siting_by["park"][0]["neighbourhood"]) if siting_by.get("park") else "—",
    park_gain=fnum(siting_by["park"][0]["gain_pop"]) if siting_by.get("park") else "—",
    park_pct=fnum(siting_by["park"][0]["pct_uncovered"]) if siting_by.get("park") else "—",
    school_site=esc(siting_by["school"][0]["neighbourhood"]) if siting_by.get("school") else "—",
    school_gain=fnum(siting_by["school"][0]["gain_pop"]) if siting_by.get("school") else "—",
    health_site=esc(siting_by["health"][0]["neighbourhood"]) if siting_by.get("health") else "—",
    health_gain=fnum(siting_by["health"][0]["gain_pop"]) if siting_by.get("health") else "—",
    age_table=table(["رتبه", "محله", "جمعیت", "زیر ۱۵", "۶۵+",
                     "پوشش مدرسه", "پوشش درمان", "شکاف کودک", "شکاف سالمند", "امتیاز"], age_rows),
    age_site=esc(age[0]["name"]) if age else "—",
    age_child=fnum(age[0]["child_gap"]) if age else "—",
    age_elder=fnum(age[0]["elder_gap"]) if age else "—",
    split_table=table(["ساختمان", "محله اصلی", "محله‌های درگیر", "میانه فاصله تا خدمت", "جمعیت برآوردی"], split_rows),
    pocket_table=table(["شناسه", "ساختمان", "محله", "میانه فاصله تا خدمت", "جمعیت برآوردی"], pocket_rows),
    barrier_table=table(["محله", "نوع سد", "طول (متر)"], barrier_rows),
    prio_table=table(["رتبه", "محله", "جمعیت", "سرانه", "شکاف ۸۰۰", "فاصله میانه",
                      "آسیب‌پذیری", "کیفیت پیاده", "امتیاز", "بازه رتبه", "محرک اصلی"], prio_rows),
    metro=fnum(stats["metro_stations"]), bus=fnum(stats["bus_stops"]),
    transit_table=table(["محله", "مترو", "اتوبوس", "میانه مترو", "میانه اتوبوس",
                         "پوشش مترو ۸۰۰", "پوشش اتوبوس ۴۰۰"], transit_rows),
    unnamed=fnum(len(unnamed)), dups=fnum(len(dups)),
    fix_table=table(["نوع", "شناسه", "دسته", "پیشنهاد"], fix_rows),
)
open("out/region%s_decision_report.html" % REGION, "w", encoding="utf-8").write(report)
print("decision report written")

# ---------------------------------------------------------------- dashboard
# Make the boundary local to out/ so the dashboard can fetch it.
boundary_src = "data/boundary_%s.geojson" % REGION
boundary_dst = "out/region%s_boundary.geojson" % REGION
if os.path.exists(boundary_src):
    data = json.load(open(boundary_src, encoding="utf-8"))
    json.dump(data, open(boundary_dst, "w", encoding="utf-8"), ensure_ascii=False)

dashboard = """<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>داشبورد تصمیم — منطقه {rfa} تهران</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>
*{{box-sizing:border-box}}
body{{margin:0;font-family:Tahoma,sans-serif;background:#f5f6f8;color:#222}}
#head{{padding:10px 16px;background:#1f4e78;color:#fff;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}}
#head b{{font-size:17px}}
#head a{{color:#fff;text-decoration:none;font-size:12px;border:1px solid rgba(255,255,255,.5);padding:4px 8px;border-radius:4px}}
#wrap{{display:flex;height:calc(100vh - 58px)}}
#side{{width:330px;min-width:300px;background:#fff;border-left:1px solid #ddd;padding:12px;overflow:auto}}
#map{{flex:1}}
.card{{background:#eef3f9;border-right:4px solid #1f4e78;padding:8px 10px;border-radius:4px;margin:6px 0;font-size:12px;line-height:1.7}}
.card b{{display:block;font-size:18px;color:#1f4e78}}
label{{display:block;font-size:12px;margin:7px 0 2px;font-weight:bold}}
select{{width:100%;padding:6px;font-family:Tahoma;font-size:12px;border:1px solid #bbb;border-radius:4px}}
.chk{{display:flex;align-items:center;gap:6px;font-size:12px;margin:5px 0;font-weight:normal}}
.chk input{{margin:0}}
#legend{{font-size:11px;line-height:1.8;margin-top:8px;color:#444}}
.dot{{display:inline-block;width:11px;height:11px;border-radius:50%;margin-left:4px;vertical-align:middle}}
.pop{{font-size:12px;line-height:1.8;direction:rtl;font-family:Tahoma}}
.small{{font-size:11px;color:#666}}
@media(max-width:800px){{#wrap{{display:flex;flex-direction:column;height:auto}}#map{{order:-1;height:55vh;flex:0 0 55vh;min-height:360px}}#side{{width:100%;border-left:0}}#cards{{display:grid;grid-template-columns:1fr 1fr;gap:6px}}.card{{margin:0}}}}
</style></head><body>
<div id="head"><b>داشبورد تصمیم — منطقه {rfa} تهران</b> <span style="font-size:11px;opacity:.9;margin-right:10px">نقشه پایه: Esri</span>
<div><a href="region1_decision_report.html">گزارش تحلیل</a> <a href="region1_atlas.html">اطلس محله‌ها</a> <a href="region1_map.html">نقشه اصلی</a></div></div>
<div id="wrap">
<div id="side">
<label for="nb">محله</label>
<select id="nb"><option value="">همه محله‌ها</option></select>
<label for="fac">نوع facility پیشنهادی</label>
<select id="fac"><option value="">همه</option><option value="park">پارک</option><option value="school">مدرسه</option><option value="health">مرکز درمانی</option></select>
<label class="chk"><input type="checkbox" id="l-prio" checked> اولویت محله‌ها</label>
<label class="chk"><input type="checkbox" id="l-site" checked> مکان‌های پیشنهادی</label>
<label class="chk"><input type="checkbox" id="l-pocket" checked> بخش‌های جدا و جیب‌ها</label>
<label class="chk"><input type="checkbox" id="l-metro" checked> مترو</label>
<label class="chk"><input type="checkbox" id="l-bus" checked> اتوبوس</label>
<div id="cards"></div>
<div id="legend">
<b>راهنما</b><br>
<span class="dot" style="background:#7f0000"></span>اولویت بسیار بالا
<span class="dot" style="background:#d73027"></span>بالا
<span class="dot" style="background:#fc8d59"></span>متوسط
<span class="dot" style="background:#fee08b"></span>کم
<span class="dot" style="background:#91cf60"></span>خیلی کم<br>
<span class="dot" style="background:#2e7d32"></span>پارک پیشنهادی
<span class="dot" style="background:#1565c0"></span>مدرسه پیشنهادی
<span class="dot" style="background:#6a1b9a"></span>مرکز درمانی پیشنهادی<br>
<span class="dot" style="background:#c62828"></span>جیب/بخش جدا
<span class="dot" style="background:#00838f"></span>مترو
<span class="dot" style="background:#ef6c00"></span>اتوبوس
</div>
</div>
<div id="map"></div>
</div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
var map=L.map('map').setView([35.8027,51.46225],13);
L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{{z}}/{{y}}/{{x}}',{{maxZoom:19,attribution:'Tiles &copy; Esri &mdash; Source: Esri, HERE, Garmin, USGS, Intermap, INCREMENT P, NRCan, Esri Japan, METI, Esri China (Hong Kong), Esri Korea, Esri (Thailand), NGCC, &copy; OpenStreetMap contributors, and the GIS User Community'}}).addTo(map);
var layers={{prio:null,site:null,pocket:null,metro:null,bus:null}};
var prioData=null, nbFeatures={{}};
var sel=document.getElementById('nb'), fac=document.getElementById('fac');
var cards=document.getElementById('cards');
function col(v){{return v>=80?'#7f0000':v>=60?'#d73027':v>=40?'#fc8d59':v>=20?'#fee08b':'#91cf60';}}
function card(t,v){{return '<div class="card"><b>'+v+'</b>'+t+'</div>';}}
function setCards(p){{
  if(!p){{cards.innerHTML=card('محله','همه')+card('جمعیت',(prioData?prioData.total:0).toLocaleString());return;}}
  cards.innerHTML=card('محله',p.name)+card('رتبه اولویت',p.priority_rank)+
    card('امتیاز اولویت',p.priority_score)+card('جمعیت',Number(p.pop||0).toLocaleString())+
    card('شکاف ۸۰۰ متر',(p.gap800_pct||'—')+'%')+card('سرانه ۴ خدمت',p.per10k||'—')+
    card('آسیب‌پذیری',p.vuln_index||'—')+card('کیفیت پیاده',p.walk_quality||'—')+
    card('بازه رتبه',(p.rank_min||'—')+' تا '+(p.rank_max||'—'));
}}
fetch('region1_priority.geojson').then(r=>r.json()).then(g=>{{
  prioData=g;
  prioData.total={total};
  layers.prio=L.geoJSON(g,{{
    style:f=>({{color:'#555',weight:1,fillColor:col(Number(f.properties.priority_score||0)),fillOpacity:.45}}),
    onEachFeature:(f,l)=>{{
      var p=f.properties; nbFeatures[p.name]=f;
      l.bindPopup('<div class="pop"><b>'+p.name+'</b><br>رتبه: '+p.priority_rank+
        '<br>امتیاز: '+p.priority_score+'<br>جمعیت: '+Number(p.pop||0).toLocaleString()+
        '<br>شکاف ۸۰۰ متر: '+(p.gap800_pct||'—')+'%<br>سرانه: '+(p.per10k||'—')+
        '<br>فاصله میانه: '+(p.med_avg_m||'—')+' م<br>آسیب‌پذیری: '+(p.vuln_index||'—')+
        '<br>کیفیت پیاده: '+(p.walk_quality||'—')+'<br>بازه رتبه: '+(p.rank_min||'—')+' تا '+(p.rank_max||'—')+'</div>');
      l.on('click',()=>{{sel.value=p.name; apply();}});
    }}
  }}).addTo(map);
  var names=g.features.map(f=>f.properties.name).sort();
  names.forEach(n=>{{var o=document.createElement('option');o.value=n;o.textContent=n;sel.appendChild(o);}});
  setCards(null);
}});
function siteColor(f){{return f==='park'?'#2e7d32':f==='school'?'#1565c0':'#6a1b9a';}}
fetch('region1_siting.geojson').then(r=>r.json()).then(g=>{{
  layers.site=L.geoJSON(g,{{
    pointToLayer:(f,latlng)=>L.circleMarker(latlng,{{radius:7,color:'#fff',weight:1,fillColor:siteColor(f.properties.facility),fillOpacity:.9}}),
    onEachFeature:(f,l)=>{{var p=f.properties;
      l.bindPopup('<div class="pop"><b>'+p.facility_fa+' پیشنهادی</b><br>محله: '+p.neighbourhood+
        '<br>جمعیت تازه: '+Number(p.gain_pop||0).toLocaleString()+'<br>ساختمان تازه: '+p.gain_buildings+
        '<br>سهم از بدون پوشش: '+p.pct_uncovered+'%<br>حد پوشش: '+p.threshold_m+' م'+
        '<br>فاصله تا خدمت موجود: '+p.nearest_existing_m+' م</div>');}}
  }}).addTo(map);
}});
function pocketColor(k){{return k==='split'?'#8e0000':'#c62828';}}
fetch('region1_pockets.geojson').then(r=>r.json()).then(g=>{{
  layers.pocket=L.geoJSON(g,{{
    pointToLayer:(f,latlng)=>L.circleMarker(latlng,{{radius:Math.max(5,Math.min(18,Math.sqrt(Number(f.properties.buildings||1)))),color:'#fff',weight:1,fillColor:pocketColor(f.properties.kind),fillOpacity:.8}}),
    onEachFeature:(f,l)=>{{var p=f.properties;
      l.bindPopup('<div class="pop"><b>'+(p.kind==='split'?'بخش جدا‌شده':'جیب منزوی')+'</b><br>ساختمان: '+p.buildings+
        '<br>محله: '+p.neighbourhoods+'<br>میانه فاصله تا خدمت: '+(p.nearest_service_m||'—')+' م'+
        '<br>جمعیت برآوردی: '+Number(p.pop_est||0).toLocaleString()+'</div>');}}
  }}).addTo(map);
}});
fetch('region1_transit.geojson').then(r=>r.json()).then(g=>{{
  var metro=g.features.filter(f=>f.properties.kind==='metro');
  var bus=g.features.filter(f=>f.properties.kind==='bus');
  layers.metro=L.geoJSON({{type:'FeatureCollection',features:metro}},{{
    pointToLayer:(f,latlng)=>L.circleMarker(latlng,{{radius:6,color:'#fff',weight:1,fillColor:'#00838f',fillOpacity:.95}}),
    onEachFeature:(f,l)=>l.bindPopup('<div class="pop"><b>مترو</b><br>'+(f.properties.name||'بدون نام')+'</div>')
  }}).addTo(map);
  layers.bus=L.geoJSON({{type:'FeatureCollection',features:bus}},{{
    pointToLayer:(f,latlng)=>L.circleMarker(latlng,{{radius:3,color:'#fff',weight:0.5,fillColor:'#ef6c00',fillOpacity:.8}}),
    onEachFeature:(f,l)=>l.bindPopup('<div class="pop"><b>اتوبوس</b><br>'+(f.properties.name||'بدون نام')+'</div>')
  }}).addTo(map);
}});
fetch('region1_boundary.geojson').then(r=>r.json()).then(g=>{{
  var bd=L.geoJSON(g,{{style:{{color:'#c0392b',weight:3,fill:false,dashArray:'6 4'}}}}).addTo(map);
  map.fitBounds(bd.getBounds());
  setTimeout(function(){{map.invalidateSize(); map.fitBounds(bd.getBounds());}},350);
}});
function apply(){{
  var n=sel.value, f=fac.value;
  if(layers.prio) layers.prio.eachLayer(l=>{{
    var p=l.feature.properties;
    if(!n || p.name===n){{l.setStyle({{opacity:1,fillOpacity:.45}});}} else {{l.setStyle({{opacity:.15,fillOpacity:.06}});}}
  }});
  if(layers.site) layers.site.eachLayer(l=>{{
    var p=l.feature.properties;
    var ok=(!n || p.neighbourhood===n) && (!f || p.facility===f);
    l.setStyle({{opacity:ok?1:.1,fillOpacity:ok?.9:.05}});
  }});
  if(layers.pocket) layers.pocket.eachLayer(l=>{{
    var p=l.feature.properties; var ok=!n || (p.neighbourhoods||'').indexOf(n)>=0;
    l.setStyle({{opacity:ok?1:.1,fillOpacity:ok?.8:.05}});
  }});
  if(n && nbFeatures[n]){{
    map.fitBounds(L.geoJSON(nbFeatures[n]).getBounds(),{{padding:[20,20]}});
    setCards(nbFeatures[n].properties);
  }} else {{
    map.setView([35.8027,51.46225],13); setCards(null);
  }}
}}
sel.onchange=apply; fac.onchange=apply;
document.getElementById('l-prio').onchange=e=>{{if(layers.prio){{e.target.checked?layers.prio.addTo(map):map.removeLayer(layers.prio);}}}};
document.getElementById('l-site').onchange=e=>{{if(layers.site){{e.target.checked?layers.site.addTo(map):map.removeLayer(layers.site);}}}};
document.getElementById('l-pocket').onchange=e=>{{if(layers.pocket){{e.target.checked?layers.pocket.addTo(map):map.removeLayer(layers.pocket);}}}};
document.getElementById('l-metro').onchange=e=>{{if(layers.metro){{e.target.checked?layers.metro.addTo(map):map.removeLayer(layers.metro);}}}};
document.getElementById('l-bus').onchange=e=>{{if(layers.bus){{e.target.checked?layers.bus.addTo(map):map.removeLayer(layers.bus);}}}};
setTimeout(function(){{map.invalidateSize();}},300);
</script></body></html>"""
dashboard = dashboard.format(rfa=REGION_FA, total=total_pop)
open("out/region%s_dashboard.html" % REGION, "w", encoding="utf-8").write(dashboard)
print("dashboard written")

# ---------------------------------------------------------------- OSM fix page
fix_page = """<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>بسته اصلاح OpenStreetMap — منطقه {rfa}</title>
<style>body{{font-family:Tahoma,sans-serif;max-width:950px;margin:0 auto;padding:24px;line-height:1.9}}
h1{{color:#1f4e78}}h2{{color:#1f4e78;margin-top:28px}}table{{width:100%;border-collapse:collapse;font-size:12px}}
th{{background:#1f4e78;color:#fff;padding:6px;text-align:right}}td{{padding:6px;border-bottom:1px solid #ddd}}
tr:nth-child(even){{background:#f7f9fc}}.note{{background:#fff8e1;border-right:4px solid #f0ad4e;padding:12px}}
code{{background:#eee;padding:1px 4px}}</style></head><body>
<h1>بسته اصلاح OpenStreetMap — منطقه {rfa}</h1>
<p>این بسته خودکار ساخته شد و <b>به OSM آپلود نشد</b>. {n} ردیف دارد:
{u} مکان بی‌نام و {d} مورد تکراری احتمالی.</p>
<div class="note"><b>روش استفاده:</b>
<ol><li>فایل <a href="region1_osm_fixes.geojson">GeoJSON</a> را در JOSM باز کنید.</li>
<li>هر مورد را با منبع رسمی یا بازدید میدانی بررسی کنید.</li>
<li>نام‌های تأییدشده را اضافه کنید و تکراری‌ها را با دقت ادغام کنید.</li>
<li>در تغییرمجموعه‌های کوچک و با توضیح فارسی/انگلیسی آپلود کنید.</li>
<li>مکان‌های بی‌نام را دسته‌ای نام‌گذاری نکنید؛ فقط نام واقعی را وارد کنید.</li></ol></div>
<h2>نمونه ردیف‌ها</h2>
{table}
<p><a href="region1_osm_fixes.csv">CSV کامل</a> — <a href="region1_osm_fixes.geojson">GeoJSON کامل</a> —
<a href="region1_decision_report.html">بازگشت به گزارش</a></p>
</body></html>"""
fix_page = fix_page.format(rfa=REGION_FA, n=fnum(len(fixes)), u=fnum(len(unnamed)),
                           d=fnum(len(dups)),
                           table=table(["نوع", "شناسه", "دسته", "پیشنهاد"], fix_rows))
open("out/region%s_osm_fixes.html" % REGION, "w", encoding="utf-8").write(fix_page)
print("osm fix page written")

# ---------------------------------------------------------------- atlas
nbgeo = json.load(open("out/region%s_priority.geojson" % REGION, encoding="utf-8"))
features = {f["properties"]["name"]: f for f in nbgeo["features"]}
pois = read_csv("out/region%s_pois.csv" % REGION)
poi_nb = {r["osm_id"]: r["neighbourhood"] for r in
          read_csv("out/region%s_access_points.csv" % REGION)}
for p in pois:
    p["neighbourhood"] = poi_nb.get(p.get("osm_id", ""), "")
buildings = read_csv("out/region%s_access_buildings.csv" % REGION)
by_nb_bld = defaultdict(list)
for b in buildings:
    by_nb_bld[b["neighbourhood"]].append(b)
by_nb_pois = defaultdict(list)
for p in pois:
    by_nb_pois[p["neighbourhood"]].append(p)
prio_by = {r["name"]: r for r in prio}
age_by = {r["name"]: r for r in age}
transit_by = {r["name"]: r for r in transit}


def geom_path(geom, bbox, w=330, h=230, pad=14):
    minx, miny, maxx, maxy = bbox
    dx = max(maxx - minx, 1e-9)
    dy = max(maxy - miny, 1e-9)

    def px(lon):
        return pad + (lon - minx) / dx * (w - 2 * pad)

    def py(lat):
        return h - pad - (lat - miny) / dy * (h - 2 * pad)

    def ring(coords):
        return "M " + " L ".join("%.1f %.1f" % (px(x), py(y)) for x, y in coords) + " Z"

    if geom.geom_type == "Polygon":
        return ring(list(geom.exterior.coords))
    if geom.geom_type == "MultiPolygon":
        return " ".join(ring(list(g.exterior.coords)) for g in geom.geoms)
    return ""


def geom_bounds(geom):
    minx, miny, maxx, maxy = geom.bounds
    dx, dy = maxx - minx, maxy - miny
    return (minx - dx * .05, miny - dy * .05, maxx + dx * .05, maxy + dy * .05)


COL = {"park": "#2e7d32", "school": "#1565c0", "pharmacy": "#6a1b9a",
       "transport": "#ef6c00"}


def poi_kind(p):
    c = p.get("category_raw", "")
    if c in ("park", "garden"):
        return "park"
    if c == "school":
        return "school"
    if c == "pharmacy":
        return "pharmacy"
    if c in ("platform", "station", "bus_stop", "subway_entrance", "bus_station"):
        return "transport"
    return None


pages = []
for name, feat in features.items():
    p = feat["properties"]
    geom = shape(feat["geometry"])
    bbox = geom_bounds(geom)
    path = geom_path(geom, bbox)
    bl = by_nb_bld.get(name, [])
    step = max(1, len(bl) // 120)
    bl = bl[::step][:120]
    dots = "".join('<circle cx="%.1f" cy="%.1f" r="1.2" fill="#888" opacity=".55"/>'
                   % (14 + (float(b["lon"]) - bbox[0]) / (bbox[2] - bbox[0]) * 302,
                      230 - 14 - (float(b["lat"]) - bbox[1]) / (bbox[3] - bbox[1]) * 202)
                   for b in bl)
    svc = ""
    for q in by_nb_pois.get(name, []):
        k = poi_kind(q)
        if not k:
            continue
        x = 14 + (float(q["lon"]) - bbox[0]) / (bbox[2] - bbox[0]) * 302
        y = 230 - 14 - (float(q["lat"]) - bbox[1]) / (bbox[3] - bbox[1]) * 202
        svc += '<circle cx="%.1f" cy="%.1f" r="3.2" fill="%s" stroke="#fff" stroke-width=".7"/>' % (x, y, COL[k])
    pk = [q for q in pockets if q["main_neighbourhood"] == name]
    pkt = "".join('<circle cx="%.1f" cy="%.1f" r="5" fill="none" stroke="#c62828" stroke-width="2"/>'
                  % (14 + (float(q["lon"]) - bbox[0]) / (bbox[2] - bbox[0]) * 302,
                     230 - 14 - (float(q["lat"]) - bbox[1]) / (bbox[3] - bbox[1]) * 202)
                  for q in pk)
    a = age_by.get(name, {})
    t = transit_by.get(name, {})
    w = walknb.get(name, {})
    top_sites = [q for q in siting if q["neighbourhood"] == name][:2]
    site_txt = "، ".join("%s (+%s نفر)" % (q["facility_fa"], fnum(q["gain_pop"])) for q in top_sites) or "—"
    pages.append("""
<section class="page">
<div class="head"><h2>{name}</h2><span>رتبه اولویت: {rank} از {nrank} — امتیاز {score}</span></div>
<div class="kpis">
<div><b>{pop}</b>جمعیت</div><div><b>{per10k}</b>خدمت به ازای ۱۰ هزار نفر</div>
<div><b>{gap}٪</b>شکاف پوشش ۸۰۰ متر</div><div><b>{dist}</b>میانه فاصله (متر)</div>
<div><b>{vuln}</b>آسیب‌پذیری</div><div><b>{walk}</b>کیفیت پیاده</div>
</div>
<div class="mapbox"><svg viewBox="0 0 330 230" width="100%" height="230">
<path d="{path}" fill="#e8f0f8" stroke="#1f4e78" stroke-width="1.5"/>
{dots}{pkt}{svc}
</svg>
<div class="legend"><span class="dot" style="background:#2e7d32"></span>پارک
<span class="dot" style="background:#1565c0"></span>مدرسه
<span class="dot" style="background:#6a1b9a"></span>داروخانه
<span class="dot" style="background:#ef6c00"></span>حمل‌ونقل
<span class="dot" style="background:#c62828"></span>جیب منزوی</div></div>
<table>
<tr><th>شاخص</th><th>مقدار</th><th>شاخص</th><th>مقدار</th></tr>
<tr><td>جمعیت زیر ۱۵</td><td>{u15} ({u15p}٪)</td><td>جمعیت ۶۵+</td><td>{o65} ({o65p}٪)</td></tr>
<tr><td>پوشش مدرسه</td><td>{school}٪</td><td>پوشش درمان</td><td>{health}٪</td></tr>
<tr><td>شکاف کودک</td><td>{cg} نفر</td><td>شکاف سالمند</td><td>{eg} نفر</td></tr>
<tr><td>میانه مترو</td><td>{metro} م</td><td>میانه اتوبوس</td><td>{bus} م</td></tr>
<tr><td>بازه رتبه در سناریوها</td><td>{rmin} تا {rmax}</td><td>محرک اصلی</td><td>{driver}</td></tr>
</table>
<p class="small"><b>پیشنهاد مکانی در این محله:</b> {site}</p>
<p class="small"><b>جیب‌های منزوی:</b> {npk} مورد — <b>شیب ۸٪+:</b> {steep}٪ —
<b>گره مانع:</b> {barrier}</p>
</section>""".format(
        name=esc(name), rank=fnum(p.get("priority_rank")), nrank=len(features),
        score=fnum(p.get("priority_score")), pop=fnum(p.get("pop")),
        per10k=fnum(p.get("per10k")), gap=fnum(p.get("gap800_pct")),
        dist=fnum(p.get("med_avg_m")), vuln=fnum(p.get("vuln_index")),
        walk=fnum(p.get("walk_quality")), path=path, dots=dots, pkt=pkt, svc=svc,
        u15=fnum(a.get("under15")), u15p=fnum(a.get("under15_share")),
        o65=fnum(a.get("over65")), o65p=fnum(a.get("over65_share")),
        school=fnum(a.get("school_coverage_pct")), health=fnum(a.get("health_coverage_pct")),
        cg=fnum(a.get("child_gap")), eg=fnum(a.get("elder_gap")),
        metro=fnum(t.get("metro_median_m")), bus=fnum(t.get("bus_median_m")),
        rmin=fnum(p.get("rank_min")), rmax=fnum(p.get("rank_max")),
        driver=esc(p.get("priority_driver")), site=esc(site_txt), npk=fnum(len(pk)),
        steep=fnum(w.get("steep_share")), barrier=fnum(w.get("barrier_nodes"))))

atlas = """<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>اطلس محله‌های منطقه {rfa} تهران</title>
<style>
@page{{size:A4;margin:10mm}}
body{{font-family:Tahoma,sans-serif;margin:0;color:#222}}
.page{{page-break-after:always;padding:6mm 4mm;min-height:265mm;box-sizing:border-box}}
.page:last-child{{page-break-after:auto}}
.head{{display:flex;justify-content:space-between;align-items:baseline;border-bottom:3px solid #1f4e78;padding-bottom:5px}}
.head h2{{color:#1f4e78;margin:0;font-size:22px}}
.head span{{font-size:12px;color:#555}}
.kpis{{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}}
.kpis div{{background:#eef3f9;border-right:3px solid #1f4e78;padding:5px 8px;font-size:10px;min-width:88px}}
.kpis b{{display:block;font-size:15px;color:#1f4e78}}
.mapbox{{border:1px solid #ddd;border-radius:4px;padding:4px;margin:6px 0}}
.legend{{font-size:9px;color:#444;margin-top:2px}}
.dot{{display:inline-block;width:8px;height:8px;border-radius:50%;margin-left:4px}}
table{{width:100%;border-collapse:collapse;font-size:10.5px;margin:6px 0}}
th{{background:#1f4e78;color:#fff;padding:4px;text-align:right}}
td{{padding:4px;border-bottom:1px solid #e5e5e5}}
.small{{font-size:10px;line-height:1.7;margin:4px 0}}
.cover{{display:flex;flex-direction:column;justify-content:center;min-height:250mm;text-align:center}}
.cover h1{{font-size:34px;color:#1f4e78;margin-bottom:8px}}
.cover p{{font-size:14px;line-height:2;max-width:620px;margin:6px auto}}
</style></head><body>
<section class="page cover">
<h1>اطلس محله‌های منطقه {rfa} تهران</h1>
<p>یک برگه A4 برای هر محله: جمعیت، خدمات، شکاف پوشش، آسیب‌پذیری، کیفیت پیاده،
حمل‌ونقل عمومی و پیشنهاد مکانی.</p>
<p>منبع مکان‌ها: OpenStreetMap — جمعیت: آمار محله‌های شهرداری تهران — مدل جمعیت: GHS-POP و WorldPop</p>
<p class="small">این اطلس از خروجی تحلیل تصمیم ساخته شده است. برای PDF از چاپ مرورگر
(Print → Save as PDF) با اندازه A4 استفاده کنید.</p>
</section>
{pages}
</body></html>"""
open("out/region%s_atlas.html" % REGION, "w", encoding="utf-8").write(
    atlas.format(rfa=REGION_FA, pages="".join(pages)))
print("atlas written:", len(pages), "pages")

# ---------------------------------------------------------------- integration
DECISION_MARK = "decision-support-link"
BLOCK = """<!-- decision-support-link -->
<h2>۱۲. تحلیل تصمیم، عدم‌قطعیت و اولویت</h2>
<p>این بخش جمع‌بندی تصمیم است: بازه عدم‌قطعیت، مکان‌های بهینه برای یک پارک/مدرسه/مرکز درمانی،
نیاز بر اساس سن، سدهای شبکه پیاده، اولویت مرکب محله‌ها و دسترسی مترو/اتوبوس.</p>
<p><a href="region1_decision_report.html"><b>گزارش تحلیل تصمیم</b></a> —
<a href="region1_dashboard.html">داشبورد فیلترپذیر</a> —
<a href="region1_atlas.html">اطلس یک‌صفحه‌ای محله‌ها</a></p>
"""
for path in ("out/region%s_access_report.html" % REGION,
             "out/region%s_network_report.html" % REGION,
             "out/region%s_report.html" % REGION):
    if not os.path.exists(path):
        continue
    h = open(path, encoding="utf-8").read()
    if DECISION_MARK in h:
        continue
    if "</body>" in h:
        h = h.replace("</body>", BLOCK + "</body>")
        open(path, "w", encoding="utf-8").write(h)
        print("decision link added to", path)

for MAIN in ("out/region%s_map.html" % REGION,
             "out/region%s_access_map.html" % REGION):
    if not os.path.exists(MAIN):
        continue
    h = open(MAIN, encoding="utf-8").read()
    if "dashboard-btn" not in h:
        btn = """<a id="dashboard-btn" href="region1_dashboard.html"
style="position:fixed;top:10px;left:10px;z-index:9999;background:#1f4e78;color:#fff;
padding:7px 11px;border-radius:4px;text-decoration:none;font-family:Tahoma;font-size:12px;
box-shadow:0 1px 4px rgba(0,0,0,.3)">داشبورد فیلترپذیر</a>"""
        h = h.replace("</body>", btn + "</body>")
        open(MAIN, "w", encoding="utf-8").write(h)
        print("dashboard button added to", MAIN)
print("report, dashboard, atlas and integration written")

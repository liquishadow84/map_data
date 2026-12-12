"""Build neighborhood (admin_level 11) and zone (admin_level 10) polygons."""
import json
import os
import pickle
import osmium
from shapely import wkt
from shapely.geometry import LineString, mapping
from shapely.ops import polygonize, unary_union

REGION = os.environ.get("REGION", "22")
district = wkt.loads(open("data/boundary_%s.wkt" % REGION).read())
coords = pickle.load(open("data/node_coords_big.pkl", "rb"))

rels = {}
class RH(osmium.SimpleHandler):
    def relation(self, r):
        t = dict(r.tags)
        ok = (t.get("boundary") == "administrative" and t.get("admin_level") in ("9", "10", "11")) \
             or (t.get("place") in ("neighbourhood", "quarter", "suburb", "city_district")
                 and any(m.type == "w" for m in r.members))
        if not ok:
            return
        rels[r.id] = {"tags": t,
                      "outer": [m.ref for m in r.members if m.type == "w" and m.role != "inner"],
                      "inner": [m.ref for m in r.members if m.type == "w" and m.role == "inner"]}

RH().apply_file("data/iran.osm.pbf", locations=False)
print("relations:", len(rels))

need = {w for v in rels.values() for w in v["outer"] + v["inner"]}
ways = {}
class WH(osmium.SimpleHandler):
    def way(self, w):
        if w.id in need:
            ways[w.id] = [n.ref for n in w.nodes]

WH().apply_file("data/iran.osm.pbf", locations=False)


def rings(ids):
    lines = []
    for w in ids:
        pts = [coords[n] for n in ways.get(w, []) if n in coords]
        if len(pts) >= 3:
            lines.append(LineString(pts))
    if not lines:
        return []
    polys = list(polygonize(unary_union(lines)))
    if not polys:  # open ring: close it
        pts = [p for w in ids for p in [coords[n] for n in ways.get(w, []) if n in coords]]
        if len(pts) >= 3:
            try:
                polys = [unary_union(LineString(pts)).convex_hull]
            except Exception:
                polys = []
    return polys


feats, meta = [], []
for rid, v in rels.items():
    outs = rings(v["outer"])
    if not outs:
        continue
    inn = rings(v["inner"])
    geom = unary_union(outs)
    if inn:
        geom = geom.difference(unary_union(inn))
    if geom.is_empty:
        continue
    if not geom.intersects(district):
        continue
    inter = geom.intersection(district)
    if inter.is_empty or inter.area < 1e-6:
        continue
    t = v["tags"]
    name = t.get("name") or t.get("name:en") or ("relation/%d" % rid)
    lvl = t.get("admin_level") or ("place-" + (t.get("place") or ""))
    meta.append({"osm_id": "relation/%d" % rid, "name": name, "level": lvl,
                 "place": t.get("place", ""), "ref": t.get("ref", ""),
                 "share_km2": round(inter.area * 111.32 * 111.32 * 0.81, 3),
                 "centroid": [round(inter.centroid.x, 5), round(inter.centroid.y, 5)]})
    feats.append({"type": "Feature",
                  "properties": {"osm_id": "relation/%d" % rid, "name": name, "level": lvl,
                                 "place": t.get("place", "")},
                  "geometry": mapping(inter)})

meta.sort(key=lambda m: (m["level"], -m["share_km2"]))
for m in meta:
    print(m["level"], "|", m["name"], "|", m["share_km2"], "km2")
json.dump({"type": "FeatureCollection", "features": feats},
          open("data/areas_%s.geojson" % REGION, "w"), ensure_ascii=False)
json.dump(meta, open("data/areas_%s_meta.json" % REGION, "w"), ensure_ascii=False, indent=1)
print("areas:", len(feats))

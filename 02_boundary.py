"""Build the boundary polygon of one Tehran district from its OSM relation.

Usage: REGION=1 .venv/bin/python 02_boundary.py
Writes data/boundary_<code>.wkt, data/boundary_<code>.geojson and data/bbox.json.
"""
import json
import math
import os

import osmium
from shapely.geometry import LineString, mapping
from shapely.ops import polygonize, unary_union

PBF = "data/iran.osm.pbf"
REGION = os.environ.get("REGION", "22")
RELATIONS = {"22": 6729506, "1": 6728830, "17": 6729502}
REL_ID = RELATIONS[REGION]
R_EARTH = 6371008.8


def find_relation(pbf, rel_id):
    found = {}

    class H(osmium.SimpleHandler):
        def relation(self, r):
            if r.id == rel_id:
                found["tags"] = dict(r.tags)
                found["outer"] = [m.ref for m in r.members if m.type == "w" and m.role != "inner"]
                found["inner"] = [m.ref for m in r.members if m.type == "w" and m.role == "inner"]

    H().apply_file(pbf, locations=False)
    if not found:
        raise SystemExit("relation %d not found" % rel_id)
    return found


def way_nodes(pbf, way_ids):
    out = {}

    class H(osmium.SimpleHandler):
        def way(self, w):
            if w.id in way_ids:
                out[w.id] = [n.ref for n in w.nodes]

    H().apply_file(pbf, locations=False)
    return out


def node_coords(pbf, node_ids):
    out = {}

    class H(osmium.SimpleHandler):
        def node(self, n):
            if n.id in node_ids:
                out[n.id] = (n.location.lon, n.location.lat)

    H().apply_file(pbf, locations=False)
    return out


def ring(way_ids, ways, coords):
    lines = []
    for wid in way_ids:
        pts = [coords[n] for n in ways.get(wid, []) if n in coords]
        if len(pts) >= 2:
            lines.append(LineString(pts))
    if not lines:
        return None
    polys = list(polygonize(unary_union(lines)))
    if not polys:
        return None
    return unary_union(polys)


def spherical_area_m2(poly):
    """Approximate geodesic area of a lon/lat polygon."""
    def ring_area(coords):
        total = 0.0
        n = len(coords)
        for i in range(n):
            lon1, lat1 = coords[i]
            lon2, lat2 = coords[(i + 1) % n]
            total += math.radians(lon2 - lon1) * (
                2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2)))
        return abs(total * R_EARTH * R_EARTH / 2.0)

    area = ring_area(list(poly.exterior.coords))
    for hole in poly.interiors:
        area -= ring_area(list(hole.coords))
    return abs(area)


def main():
    rel = find_relation(PBF, REL_ID)
    ways = way_nodes(PBF, set(rel["outer"]) | set(rel["inner"]))
    ids = {n for ws in ways.values() for n in ws}
    coords = node_coords(PBF, ids)
    print("relation", REL_ID, rel["tags"].get("name"), "ways:", len(ways), "nodes:", len(coords))

    outer = ring(rel["outer"], ways, coords)
    if outer is None:
        raise SystemExit("could not assemble outer ring")
    poly = outer
    inner = ring(rel["inner"], ways, coords)
    if inner is not None:
        poly = poly.difference(inner)
    if poly.geom_type == "MultiPolygon":
        poly = max(poly.geoms, key=lambda g: g.area)
    print("valid:", poly.is_valid, "verts:", len(poly.exterior.coords),
          "area_km2:", round(spherical_area_m2(poly) / 1e6, 3))

    open("data/boundary_%s.wkt" % REGION, "w").write(poly.wkt)
    json.dump({"type": "FeatureCollection",
               "features": [{"type": "Feature", "properties": {
                   "osm_id": "relation/%d" % REL_ID,
                   "name": rel["tags"].get("name", ""),
                   "name:en": rel["tags"].get("name:en", "")},
                   "geometry": mapping(poly)}]},
              open("data/boundary_%s.geojson" % REGION, "w"), ensure_ascii=False)
    minx, miny, maxx, maxy = poly.bounds
    json.dump({"minlon": minx, "minlat": miny, "maxlon": maxx, "maxlat": maxy},
              open("data/bbox.json", "w"))
    print("bbox", poly.bounds)


if __name__ == "__main__":
    main()

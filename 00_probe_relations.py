"""Find Tehran municipal district (منطقه) boundary relations in the OSM extract."""
import osmium

PBF = "data/iran.osm.pbf"


class H(osmium.SimpleHandler):
    def relation(self, r):
        t = r.tags
        name = t.get("name") or ""
        name_en = t.get("name:en") or ""
        interesting = (
            ("منطقه" in name or "منطقه" in (t.get("official_name") or "") or "district" in name_en.lower()
             or "region" in name_en.lower())
            and ("تهران" in name or "Tehran" in name_en or "شهرداری" in (t.get("operator") or ""))
        )
        if not interesting:
            return
        print(r.id, "|", t.get("boundary"), "|", t.get("admin_level"), "|", t.get("place"), "|",
              name, "|", name_en, "|", t.get("ref"), "| members:", len(r.members))


H().apply_file(PBF, locations=False)

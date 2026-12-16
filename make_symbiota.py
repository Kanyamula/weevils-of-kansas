"""
Make Symbiota-ready upload files from the Salsbury (2000) extraction, for the
Kansas Symbiota portal (ks.symbiota.org) "Weevils of Kansas" checklist.

1. symbiota_checklist_batch.csv
   Checklist batch upload (Checklist > Edit > batch upload).
   Columns: sciname (no authorship, required), family, habitat, abundance, notes.
   notes = adult dates + hosts + page reference.

2. symbiota_occurrences_salsbury2000.csv
   One literature record per species x county, as Darwin Core fields, for a
   "Full Text File Upload" into a collection such as
   "Salsbury (2000) literature records".  Each record is georeferenced to the
   county centroid with an uncertainty radius covering the whole county, so
   the records appear on the portal's species maps.

Usage
    pip install geopandas
    python make_symbiota.py out cb_2016_us_county_500k.shp
"""

import csv
import sys
from pathlib import Path

import geopandas as gpd

SOURCE = "Salsbury, G. A. (2000). The Weevils of Kansas. Self-published."
SPELLING = {"Erirrhininae": "Erirhininae", "Rhyncophorinae": "Rhynchophorinae"}
SUBFAMILY_TO_FAMILY = {"Pterocolinae": "Attelabidae"}   # all other -inae: Curculionidae


def family_of(group):
    group = SPELLING.get(group, group)
    if group.endswith("idae"):
        return group, ""
    return SUBFAMILY_TO_FAMILY.get(group, "Curculionidae"), group


def county_centroids(shp):
    ks = gpd.read_file(shp)
    if ks.crs is None:
        ks = ks.set_crs("EPSG:4269")
    ks = ks[ks.STATEFP == "20"].to_crs("EPSG:26914")      # metres
    out = {}
    for _, r in ks.iterrows():
        c = r.geometry.centroid
        # uncertainty = farthest point of the county from its centroid
        radius = max(((x - c.x) ** 2 + (y - c.y) ** 2) ** 0.5
                     for x, y in r.geometry.convex_hull.exterior.coords)
        ll = gpd.GeoSeries([c], crs="EPSG:26914").to_crs("EPSG:4326")[0]
        out[r.GEOID] = (round(ll.y, 5), round(ll.x, 5), int(round(radius, -2)))
    return out


def main(folder, shp):
    folder = Path(folder)
    facts = list(csv.DictReader(open(folder / "weevil_factsheets.csv", encoding="utf-8")))
    recs = list(csv.DictReader(open(folder / "species_county_long.csv", encoding="utf-8")))
    page_of = {r["pdf_page"]: r["book_page"] for r in facts}
    name_of = {r["pdf_page"]: r for r in facts}      # cleaned names and authors
    cent = county_centroids(shp)

    # 1. checklist batch file
    rows = []
    for r in facts:
        if r["species"] in ("sp.", "spp.", "prob."):
            continue
        fam, _ = family_of(r["subfamily"])
        sciname = " ".join(x for x in (r["binomial"], r.get("subspecies", "")) if x)
        notes = " | ".join(x for x in (
            f"Adults: {r['dates_text']}" if r.get("dates_text") else "",
            f"Hosts: {r['hosts_text'].replace('/', 'l')}" if r.get("hosts_text") else "",
            f"Salsbury 2000, p. {r['book_page'] or '?'}") if x)
        rows.append({"sciname": sciname, "family": fam,
                     "habitat": "", "abundance": "", "notes": notes})
    with open(folder / "symbiota_checklist_batch.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["sciname", "family", "habitat", "abundance", "notes"])
        w.writeheader()
        w.writerows(rows)

    # 2. literature occurrence records (Darwin Core)
    cols = ["occurrenceID", "basisOfRecord", "sciname", "scientificNameAuthorship",
            "family", "country", "stateProvince", "county", "locality",
            "decimalLatitude", "decimalLongitude", "coordinateUncertaintyInMeters",
            "geodeticDatum", "georeferenceRemarks", "associatedReferences",
            "occurrenceRemarks", "identifiedBy", "dateIdentified"]
    occ = []
    for c in recs:
        fam, sub = family_of(c["subfamily"])
        n = name_of.get(c["pdf_page"], {})
        sciname = " ".join(x for x in (n.get("binomial", c["binomial"]), n.get("subspecies", "")) if x)
        author = n.get("author_full") or n.get("author", c["author"])
        lat, lon, unc = cent[c["fips"]]
        pg = page_of.get(c["pdf_page"]) or "?"
        occ.append({
            "occurrenceID": f"salsbury2000:p{int(c['pdf_page']):03d}:{c['fips']}",
            "basisOfRecord": "MaterialCitation",
            "sciname": sciname, "scientificNameAuthorship": author,
            "family": fam, "country": "United States", "stateProvince": "Kansas",
            "county": c["county"],
            "locality": f"{c['county']} County (county-level record)",
            "decimalLatitude": lat, "decimalLongitude": lon,
            "coordinateUncertaintyInMeters": unc, "geodeticDatum": "WGS84",
            "georeferenceRemarks": "County centroid; uncertainty radius covers the county",
            "associatedReferences": f"{SOURCE} p. {pg}",
            "occurrenceRemarks": "County shaded on the distribution map in Salsbury (2000); "
                                 "extracted by image analysis, see QC image",
            "identifiedBy": "G. A. Salsbury", "dateIdentified": "2000"})
    with open(folder / "symbiota_occurrences_salsbury2000.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(occ)
    print(f"checklist: {len(rows)} taxa;  occurrences: {len(occ)} county records")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])

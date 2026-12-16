"""
Build a Darwin Core Archive (checklist) from the Salsbury (2000) extraction,
ready to load into a GBIF IPT (Integrated Publishing Toolkit).

Structure (GBIF "checklist" dataset):
    taxon.txt         core: one row per species (name, authorship, higher taxa)
    distribution.txt  GBIF Species Distribution extension: one row per
                      species x Kansas county (occurrenceStatus = present)
    description.txt   GBIF Taxon Description extension: size/shape/colour,
                      diagnosis, adult dates, hosts
    meta.xml          tells GBIF which column is which Darwin Core term
    eml.xml           minimal dataset metadata - complete it in the IPT

Usage
    python make_dwca.py out
Writes out/dwca_salsbury2000/  and  out/dwca_salsbury2000.zip

Before publishing: use verified names (names_verified.csv) and agree on
licence, authorship and citation with the data owner.
"""

import csv
import sys
import zipfile
from pathlib import Path

SOURCE = "Salsbury, G. A. (2000). The Weevils of Kansas. Self-published."
DWC = "http://rs.tdwg.org/dwc/terms/"
DC = "http://purl.org/dc/terms/"

TAXON_COLS = ["taxonID", "scientificName", "scientificNameAuthorship", "kingdom",
              "phylum", "class", "order", "superfamily", "family", "subfamily",
              "genus", "specificEpithet", "infraspecificEpithet", "identificationQualifier",
              "taxonRank", "nameAccordingTo",
              "bibliographicCitation"]
DIST_COLS = ["taxonID", "locationID", "locality", "countryCode", "occurrenceStatus",
             "source"]
DESC_COLS = ["taxonID", "description", "type", "language", "source"]


def write_tsv(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def meta_xml(files):
    def block(tag, rowtype, fname, cols, ns_map):
        fields = "\n".join(
            f'    <field index="{i}" term="{ns_map[c]}{c}"/>'
            for i, c in enumerate(cols) if i > 0)
        idtag = "id" if tag == "core" else "coreid"
        return (f'  <{tag} encoding="UTF-8" fieldsTerminatedBy="\\t" linesTerminatedBy="\\n"'
                f' fieldsEnclosedBy="" ignoreHeaderLines="1" rowType="{rowtype}">\n'
                f'    <files><location>{fname}</location></files>\n'
                f'    <{idtag} index="0"/>\n{fields}\n  </{tag}>')
    tax_ns = {c: DWC for c in TAXON_COLS}
    dist_ns = {c: DWC for c in DIST_COLS} | {"source": DC}
    desc_ns = {c: DC for c in DESC_COLS}
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<archive xmlns="http://rs.tdwg.org/dwc/text/" metadata="eml.xml">\n'
            + block("core", DWC + "Taxon", "taxon.txt", TAXON_COLS, tax_ns) + "\n"
            + block("extension", "http://rs.gbif.org/terms/1.0/Distribution",
                    "distribution.txt", DIST_COLS, dist_ns) + "\n"
            + block("extension", "http://rs.gbif.org/terms/1.0/Description",
                    "description.txt", DESC_COLS, desc_ns) + "\n"
            + "</archive>\n")


EML = """<?xml version="1.0" encoding="UTF-8"?>
<eml:eml xmlns:eml="eml://ecoinformatics.org/eml-2.1.1" packageId="salsbury2000-weevils-kansas"
         system="http://gbif.org" xml:lang="en">
  <dataset>
    <title>The Weevils of Kansas (Salsbury 2000): species checklist and county records</title>
    <creator><individualName><surName>Salsbury</surName></individualName></creator>
    <abstract><para>Species names, county-level distribution records, adult dates and
    host records extracted from Salsbury (2000) using OCR, rule-based text extraction
    and image analysis of the county maps. DRAFT - complete metadata in the IPT.</para></abstract>
    <coverage><geographicCoverage><geographicDescription>Kansas, USA</geographicDescription>
      <boundingCoordinates><westBoundingCoordinate>-102.05</westBoundingCoordinate>
      <eastBoundingCoordinate>-94.59</eastBoundingCoordinate>
      <northBoundingCoordinate>40.00</northBoundingCoordinate>
      <southBoundingCoordinate>36.99</southBoundingCoordinate></boundingCoordinates>
    </geographicCoverage></coverage>
  </dataset>
</eml:eml>
"""


def main(folder):
    folder = Path(folder)
    facts = list(csv.DictReader(open(folder / "weevil_factsheets.csv", encoding="utf-8")))
    counties = list(csv.DictReader(open(folder / "species_county_long.csv", encoding="utf-8")))
    page_of = {r["pdf_page"]: r["book_page"] for r in facts}

    taxa, desc = [], []
    for r in facts:
        tid = f"salsbury2000:p{int(r['pdf_page']):03d}"
        group = r["subfamily"]
        page = f"{SOURCE} p. {r['book_page'] or '?'}"
        taxa.append({
            "taxonID": tid,
            "scientificName": " ".join(x for x in (r["binomial"], r.get("subspecies", ""),
                                                    r.get("author_full") or r["author"]) if x),
            "scientificNameAuthorship": r.get("author_full") or r["author"],
            "kingdom": "Animalia", "phylum": "Arthropoda", "class": "Insecta",
            "order": "Coleoptera", "superfamily": "Curculionoidea",
            "family": group if group.endswith("idae") else "",
            "subfamily": group if group.endswith("inae") else "",
            "genus": r["genus"], "specificEpithet": r["species"],
            "infraspecificEpithet": r.get("subspecies", ""),
            "identificationQualifier": r.get("identification_qualifier", ""),
            "taxonRank": "subspecies" if r.get("subspecies") else "species", "nameAccordingTo": SOURCE,
            "bibliographicCitation": page})
        morph = "; ".join(x for x in (
            f"Size {r.get('size_text', '')}" if r.get("size_text") else "",
            r.get("shape", ""), r.get("colour", "")) if x)
        for text, kind in ((morph, "morphology"),
                           (r.get("description", ""), "diagnostic"),
                           (f"Adult dates: {r['dates_text']}" if r.get("dates_text") else "", "biology"),
                           (f"Hosts: {r['hosts_text']}" if r.get("hosts_text") else "", "biology")):
            if text:
                desc.append({"taxonID": tid, "description": text, "type": kind,
                             "language": "en", "source": page})

    dist = [{"taxonID": f"salsbury2000:p{int(c['pdf_page']):03d}",
             "locationID": f"FIPS:{c['fips']}",
             "locality": f"{c['county']} County, Kansas",
             "countryCode": "US", "occurrenceStatus": "present",
             "source": f"{SOURCE} p. {page_of.get(c['pdf_page']) or '?'} (county map)"}
            for c in counties]

    out = folder / "dwca_salsbury2000"
    out.mkdir(exist_ok=True)
    write_tsv(out / "taxon.txt", TAXON_COLS, taxa)
    write_tsv(out / "distribution.txt", DIST_COLS, dist)
    write_tsv(out / "description.txt", DESC_COLS, desc)
    (out / "meta.xml").write_text(meta_xml(None), encoding="utf-8")
    (out / "eml.xml").write_text(EML, encoding="utf-8")
    with zipfile.ZipFile(folder / "dwca_salsbury2000.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in ("meta.xml", "eml.xml", "taxon.txt", "distribution.txt", "description.txt"):
            z.write(out / f, f)
    print(f"{len(taxa)} taxa, {len(dist)} distribution rows, {len(desc)} descriptions")
    print(f"Archive: {folder / 'dwca_salsbury2000.zip'}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])

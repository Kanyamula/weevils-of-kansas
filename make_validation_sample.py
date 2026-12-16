"""
Draw a random sample of species pages for manual validation.

    python make_validation_sample.py out 50

Writes out/validation_sample.csv. For each sampled species, open the PDF page
and the QC image (qc/...png, detected counties tinted green) and fill in:
  name_ok            Y/N  genus, species, author match the page
  missed_counties    hatched counties NOT tinted green (names)
  extra_counties     tinted counties that are NOT hatched (names)
  dates_ok, hosts_ok Y/N
Then compute: name accuracy, county precision/recall
(precision = 1 - extra/detected, recall = detected-correct / truly hatched).
"""
import csv, random, sys
from pathlib import Path

folder, n = Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 50
facts = list(csv.DictReader(open(folder / "weevil_factsheets.csv", encoding="utf-8")))
summ = {r["pdf_page"]: r for r in csv.DictReader(open(folder / "species_county_summary.csv", encoding="utf-8"))}
maps = {r["pdf_page"]: r["map_file"] for r in csv.DictReader(open(folder / "weevil_species.csv", encoding="utf-8"))}
random.seed(2000)
rows = []
for r in sorted(random.sample(facts, min(n, len(facts))), key=lambda r: int(r["pdf_page"])):
    s = summ.get(r["pdf_page"], {})
    rows.append({"pdf_page": r["pdf_page"], "book_page": r["book_page"],
                 "binomial": r["binomial"], "author": r["author"],
                 "qc_image": maps.get(r["pdf_page"], "").replace("maps/", "qc/"),
                 "detected_counties": s.get("counties", ""),
                 "n_detected": s.get("n_counties", ""),
                 "dates_text": r.get("dates_text", ""), "hosts_text": r.get("hosts_text", ""),
                 "name_ok": "", "missed_counties": "", "extra_counties": "",
                 "dates_ok": "", "hosts_ok": "", "notes": ""})
with open(folder / "validation_sample.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader(); w.writerows(rows)
print(f"{len(rows)} species written to {folder / 'validation_sample.csv'}")

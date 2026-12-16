"""
Check weevil names and host names against taxonomic databases with the
Global Names Verifier (https://verifier.globalnames.org), with fuzzy matching
so OCR slips such as 'Comus drummondii' -> 'Cornus drummondii' are caught.
Optional second check against the GBIF Backbone (--gbif).

Needs internet access.  Run on your own computer:

    pip install requests
    python verify_names.py out            # Global Names only
    python verify_names.py out --gbif     # also GBIF species match

Reads   out/weevil_factsheets.csv
Writes  out/names_verified.csv   one row per distinct name, with
        role (weevil / host), match type, matched name, current (accepted)
        name, data source, the book's author vs the database author
        (author_check = match / MISMATCH), and a 'check' flag for anything
        that is not an exact match or whose author differs.
Uses out/weevil_species_clean.csv (from clean_authors.py) when present.
"""

import csv
import re
import sys
import time
from pathlib import Path

import requests

GN_URL = "https://verifier.globalnames.org/api/v1/verifications"
GBIF_URL = "https://api.gbif.org/v1/species/match"
# Global Names data sources: 1 = Catalogue of Life, 11 = GBIF Backbone
DATA_SOURCES = [1, 11]


def global_names(names):
    out = {}
    for i in range(0, len(names), 500):                    # batches of 500
        batch = names[i:i + 500]
        r = requests.post(GN_URL, json={"nameStrings": batch,
                                        "dataSources": DATA_SOURCES,
                                        "withAllMatches": False}, timeout=120)
        r.raise_for_status()
        for rec in r.json().get("names", []):
            best = rec.get("bestResult") or {}
            out[rec.get("name")] = {
                "gn_match_type": rec.get("matchType", ""),
                "gn_matched_name": best.get("matchedName", ""),
                "gn_current_name": best.get("currentName", ""),
                "gn_taxonomic_status": best.get("taxonomicStatus", ""),
                "gn_edit_distance": best.get("editDistance", ""),
                "gn_data_source": best.get("dataSourceTitleShort", ""),
                "gn_classification": best.get("classificationPath", ""),
            }
        time.sleep(1)
    return out


def gbif(name):
    r = requests.get(GBIF_URL, params={"name": name, "verbose": "false"}, timeout=60)
    r.raise_for_status()
    j = r.json()
    return {"gbif_match_type": j.get("matchType", ""),
            "gbif_confidence": j.get("confidence", ""),
            "gbif_scientific_name": j.get("scientificName", ""),
            "gbif_status": j.get("status", ""),
            "gbif_usage_key": j.get("usageKey", ""),
            "gbif_kingdom": j.get("kingdom", ""),
            "gbif_family": j.get("family", "")}


def surnames(text):
    """Capitalised surnames in an author string: '(LeConte, 1876)' -> {'leconte'}."""
    import unicodedata
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return {w.lower().strip(".") for w in re.findall(r"[A-Z][A-Za-z'\-]+\.?", t)}


def author_check(book, matched, current):
    """Compare the book's author with the database name's authorship.
    'match' / 'MISMATCH' / '' (nothing to compare)."""
    db = (matched or current or "").split()
    db_auth = " ".join(db[2:]) if len(db) > 2 else ""     # drop 'Genus species'
    b, d = surnames(book), surnames(db_auth)
    if not b or not d:
        return ""
    # abbreviations: 'Lec' matches 'LeConte'
    ok = any(x == y or y.startswith(x) or x.startswith(y) for x in b for y in d)
    return "match" if ok else "MISMATCH"


def main(folder, use_gbif=False):
    folder = Path(folder)
    rows = list(csv.DictReader(open(folder / "weevil_factsheets.csv", encoding="utf-8")))
    # cleaned names and authors from clean_authors.py, if it has been run
    clean_path = folder / "weevil_species_clean.csv"
    clean = {}
    if clean_path.exists():
        clean = {r["pdf_page"]: r for r in csv.DictReader(open(clean_path, encoding="utf-8"))}
        for r in rows:
            c = clean.get(r["pdf_page"])
            if c:
                r["binomial"], r["species"] = c["binomial"], c["species"]
    book_author = {}                              # name -> author as printed (full surnames)
    for r in rows:
        c = clean.get(r["pdf_page"], {})
        book_author[r["binomial"]] = c.get("author_full", r.get("author", ""))

    names = {}                                   # name -> (role, pages)
    for r in rows:
        if r["species"] not in ("sp.", "spp.", "prob."):
            names.setdefault(r["binomial"], ["weevil", set()])[1].add(r["pdf_page"])
        for h in filter(None, r.get("host_taxa_candidates", "").split("; ")):
            names.setdefault(h, ["host", set()])[1].add(r["pdf_page"])

    name_list = sorted(names)
    print(f"Verifying {len(name_list)} names with Global Names ...")
    gn = global_names(name_list)

    out = []
    for n in name_list:
        role, pages = names[n]
        rec = {"name": n, "role": role, "pdf_pages": ";".join(sorted(pages, key=int)),
               **gn.get(n, {})}
        if use_gbif:
            try:
                rec.update(gbif(n))
            except requests.RequestException as e:
                rec["gbif_match_type"] = f"error: {e}"
            time.sleep(0.2)
        mt = rec.get("gn_match_type", "")
        if role == "weevil":
            rec["book_author"] = book_author.get(n, "")
            rec["author_check"] = author_check(rec["book_author"],
                                               rec.get("gn_matched_name", ""),
                                               rec.get("gn_current_name", ""))
        problems = mt != "Exact" or rec.get("author_check") == "MISMATCH"
        rec["check"] = "CHECK" if problems else ""
        out.append(rec)

    keys = list(dict.fromkeys(k for r in out for k in r))
    with open(folder / "names_verified.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(out)

    from collections import Counter
    print(Counter(r.get("gn_match_type", "") for r in out))
    print(f"Written {folder / 'names_verified.csv'}  -  rows marked CHECK need a look")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1], "--gbif" in sys.argv)

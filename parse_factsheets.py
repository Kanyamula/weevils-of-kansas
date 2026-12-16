"""
Rule-based extraction of the fact-sheet fields from Salsbury (2000)
"The Weevils of Kansas":  size, shape, colour, description, dates (phenology)
and hosts.  Adds them to the species list made by extract_weevils.py.

Every species page has the same layout (from the OCR text layer):

    Genus
    species Author
    Size: 1.8-2.1 mm
    <shape>                     e.g. Elongate
    <colour>                    e.g. Piceous
    <book page number>
    <Subfamily>
    <description paragraph ...>
    Date(s): 30 April-8 June.
    Host(s): Beaten from Crataegus and ...
    Fig. 1 Male. Fig. 2 Female.      (optional)

Usage
    pip install pymupdf
    python parse_factsheets.py "Salsbury_2000_-_Weevils_Of_Kansas.pdf" out
Writes  out/weevil_factsheets.csv
"""

import csv
import re
import sys
from pathlib import Path

import fitz  # PyMuPDF

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
MONTH_RE = re.compile(r"\b(" + "|".join(m[:3] for m in MONTHS) + r")[a-z]*\.?", re.I)

# capitalised words that start host sentences but are not plant genera
NOT_GENERA = {"Beaten", "Beating", "Swept", "Sweeping", "Probably", "Possibly",
              "Found", "Taken", "Collected", "Reared", "Unknown", "On", "In",
              "From", "At", "Larvae", "Adults", "Adult", "Larva", "Stored",
              "Various", "Many", "Several", "Common", "Usually", "Often",
              "Light", "Black", "Under", "Kansas", "Fig", "The", "A", "Host",
              "Hosts", "Also", "Mostly", "Most", "Mainly", "Especially",
              "Occurs", "Reported", "Commonly", "Species", "Specimens", "Specimen",
              "Known", "Recorded", "Feeds", "Feeding", "Associated", "Attracted",
              "Berlesed", "Nests", "Bark", "Dead", "Rotting", "Grass", "Grasses",
              "Weeds", "Trees", "Tree", "Prairie", "Pasture", "Woodland", "Dr", "Mr",
              "Aquatic", "This", "These", "Numerous", "Two", "One", "Only", "Several",
              "Some", "Little", "Nothing", "Larval", "Hosts", "Host", "Its", "Their"}
NOT_GENERA |= set(MONTHS)
# Kansas county names (localities in the host text, not hosts)
NOT_GENERA |= set("""Allen Anderson Atchison Barber Barton Bourbon Brown Butler Chase
Chautauqua Cherokee Cheyenne Clark Clay Cloud Coffey Comanche Cowley Crawford
Decatur Dickinson Doniphan Douglas Edwards Elk Ellis Ellsworth Finney Ford
Franklin Geary Gove Graham Grant Gray Greeley Greenwood Hamilton Harper Harvey
Haskell Hodgeman Jackson Jefferson Jewell Johnson Kearny Kingman Kiowa Labette
Lane Leavenworth Lincoln Linn Logan Lyon Marion Marshall McPherson Meade Miami
Mitchell Montgomery Morris Morton Nemaha Neosho Ness Norton Osage Osborne Ottawa
Pawnee Phillips Pottawatomie Pratt Rawlins Reno Republic Rice Riley Rooks Rush
Russell Saline Scott Sedgwick Seward Shawnee Sheridan Sherman Smith Stafford
Stanton Stevens Sumner Thomas Trego Wabaunsee Wallace Washington Wichita Wilson
Woodson Wyandotte County Co Kansas""".split())


def page_text(page):
    """OCR text with stray binder marks ('I' lines) removed and
    end-of-line hyphenation joined."""
    lines = [l.strip() for l in page.get_text().splitlines()]
    lines = [l for l in lines if l and l not in ("I", "l", "|", "1")]
    return lines


def join(lines):
    txt = " ".join(lines)
    txt = re.sub(r"(\w)- (\w)", r"\1\2", txt)        # hyphenated line breaks
    return re.sub(r"\s+", " ", txt).strip()


def field(lines, start, stops):
    """Text after a label like 'Date(s):' up to the next label."""
    out, on = [], False
    for l in lines:
        if not on and re.match(start, l, re.I):
            on = True
            l = re.sub(start, "", l, flags=re.I).strip()
        elif on and any(re.match(s, l, re.I) for s in stops):
            break
        if on and l:
            out.append(l)
    return join(out)


def parse_size(text):
    """'Size: 1.8-2.1 mm' -> (1.8, 2.1).  Fixes OCR '7 .2' -> '7.2'."""
    t = re.sub(r"(\d)\s*\.\s*(\d)", r"\1.\2", text)
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", t)]
    if not nums:
        return "", ""
    return min(nums), max(nums)


def months_active(date_text):
    """Turn the date text into the set of months (1-12) with records.
    '30 April-8 June' -> 4,5,6 ; 'May' -> 5 ; 'throughout the year' -> 1..12"""
    if re.search(r"throughout the year|all year|year[- ]round", date_text, re.I):
        return list(range(1, 13))
    seasons = {"spring": [3, 4, 5], "summer": [6, 7, 8],
               "fall": [9, 10, 11], "autumn": [9, 10, 11], "winter": [12, 1, 2]}
    season_months = {m for k, v in seasons.items()
                     if re.search(rf"\b{k}\b", date_text, re.I) for m in v}
    found = [MONTHS.index(next(m for m in MONTHS if m[:3].lower() == g.lower()[:3])) + 1
             for g in MONTH_RE.findall(date_text)]
    if not found:
        return sorted(season_months)
    months = set(found) | season_months
    # a dash between two months means a continuous range
    for a, b in re.findall(r"([A-Za-z]{3,})\.?\s*[-–]\s*\d*\s*([A-Za-z]{3,})", date_text):
        try:
            ma = [m[:3].lower() for m in MONTHS].index(a[:3].lower()) + 1
            mb = [m[:3].lower() for m in MONTHS].index(b[:3].lower()) + 1
        except ValueError:
            continue
        rng = range(ma, mb + 1) if ma <= mb else list(range(ma, 13)) + list(range(1, mb + 1))
        months.update(rng)
    return sorted(months)


LATIN_END = r"(us|a|um|is|ii|i|ae|e|er|es|ens|ix|ex|on)$"


def host_taxa(host_text):
    """Candidate plant/animal names in the host text, e.g. 'Quercus macrocarpa',
    'Q. alba' (expanded to 'Quercus alba'), 'Solanum spp.', 'Crataegus'.
    Author names after a binomial ('L.', 'Michx.', 'Wood') are skipped.
    These are CANDIDATES - check them with Global Names (verify_names.py)."""
    text = host_text.replace("/", "l")                   # OCR: Ce/tis -> Celtis
    text = re.sub(r"\bLand\b", "L. and", text)            # OCR: 'L. and'
    text = re.sub(r"\b[iI]( [iI])+\b|\bii\b", " ", text)  # binder marks
    toks = re.findall(r"[A-Za-z]+\.?|[(),;]", text)
    cands, last_genus, after_name = [], "", False
    sentence_start = True
    i = 0
    while i < len(toks):
        t, nxt = toks[i], toks[i + 1] if i + 1 < len(toks) else ""
        g = t.rstrip(".")
        epithet = re.fullmatch(r"[a-z]{3,}\.?", nxt) and re.search(LATIN_END, nxt.rstrip("."))
        is_spp = nxt in ("spp.", "sp.", "spp", "sp")
        # abbreviated genus: 'Q. alba'
        if re.fullmatch(r"[A-Z]\.", t) and epithet and last_genus.startswith(t[0]):
            name = f"{last_genus} {nxt.rstrip('.')}"
            cands.append(name) if name not in cands else None
            after_name, sentence_start, i = True, False, i + 2
            continue
        alone = t.endswith(".") and (not nxt or nxt[:1].isupper())   # 'Haplopappus.'
        if re.fullmatch(r"[A-Z][a-z]{2,}", g) and g not in NOT_GENERA and \
                (epithet or is_spp or (not after_name and (alone or not sentence_start))):
            name = f"{g} {nxt.rstrip('.')}" if epithet else g
            cands.append(name) if name not in cands else None
            last_genus, after_name, sentence_start = g, True, t.endswith(".")
            i += 2 if (epithet or is_spp) else 1
            continue
        if t in (",", ";") or re.fullmatch(r"[a-z]+\.?", t):
            after_name = False
        sentence_start = t.endswith(".") and len(g) > 3   # 'Pers.' is not a sentence end
        i += 1
    return cands


def parse_page(page):
    lines = page_text(page)
    size_i = next((i for i, l in enumerate(lines) if l.startswith("Size")), None)
    if size_i is None:
        return None
    size_line = lines[size_i]
    # shape and colour = the lines after Size, up to the page-number line
    block = []
    for l in lines[size_i + 1:]:
        if l.isdigit():
            break
        block.append(l)
    page_no = next((l for l in lines[size_i + 1:size_i + 6] if l.isdigit()), "")
    shape = block[0] if len(block) > 0 else ""
    colour = block[1] if len(block) > 1 else ""

    # description = from after the subfamily header to 'Date(s):'
    try:
        num_i = next(i for i in range(size_i, len(lines)) if lines[i].isdigit())
        date_i = next(i for i, l in enumerate(lines) if re.match(r"Dates?\s*\(?s?\)?\s*:", l, re.I))
        description = join(lines[num_i + 2:date_i])
    except StopIteration:
        description = ""

    dates = field(lines, r"Dates?\s*\(?s?\)?\s*:", [r"Hosts?\s*\(?s?\)?\s*:", r"Fig\."])
    hosts = field(lines, r"Hosts?\s*\(?s?\)?\s*:", [r"Fig\.", r"Dates?\s*\(?s?\)?\s*:"])
    smin, smax = parse_size(size_line)
    months = months_active(dates)

    return {
        "book_page_text": page_no,
        "size_text": size_line.replace("Size:", "").strip(),
        "size_min_mm": smin, "size_max_mm": smax,
        "shape": shape, "colour": colour,
        "description": description,
        "dates_text": dates,
        "months_active": ";".join(map(str, months)),
        "first_month": MONTHS[months[0] - 1] if months else "",
        "last_month": MONTHS[months[-1] - 1] if months else "",
        "hosts_text": hosts,
        "host_taxa_candidates": "; ".join(host_taxa(hosts)),
    }


def main(pdf, out_dir):
    out_dir = Path(out_dir)
    src = out_dir / "weevil_species_clean.csv"          # from clean_authors.py
    if not src.exists():
        src = out_dir / "weevil_species.csv"
    species = list(csv.DictReader(open(src, encoding="utf-8")))
    doc = fitz.open(pdf)
    rows = []
    for sp in species:
        rec = parse_page(doc[int(sp["pdf_page"]) - 1]) or {}
        if not sp["book_page"]:
            sp["book_page"] = rec.get("book_page_text", "")
        keep = ("pdf_page", "book_page", "subfamily", "genus", "species", "subspecies",
                "identification_qualifier", "author", "author_full", "binomial", "full_name")
        rows.append({k: sp.get(k, "") for k in keep} | rec)
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(out_dir / "weevil_factsheets.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)

    def filled(k):
        return sum(1 for r in rows if r.get(k))
    print(f"{len(rows)} species")
    for k in ("size_min_mm", "shape", "colour", "description", "dates_text",
              "months_active", "hosts_text", "host_taxa_candidates"):
        print(f"  {k:22s} filled for {filled(k)}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])

"""
Clean the species names and AUTHOR names extracted from Salsbury (2000).

Why: OCR misreads some authors ('Lee' for 'Lec.', '(Bah.)' for '(Boh.)',
'Cheyr.' for 'Chevr.') and sometimes splits or glues words
('Barile psis' for 'Barilepsis', 'pallid us' for 'pallidus').
Authors repeat across the book, so every author string is matched to a
reference list of weevil authors; close misspellings are corrected and
anything unknown is flagged for checking.

What it does, for each species page (from the raw OCR lines):
  1. re-reads genus / species / author / subspecies from the two name lines,
     joining words that OCR split in two
  2. tidies brackets and spacing in the author: '( F.)' -> '(F.)'
  3. matches the author to the reference list (exact, then fuzzy) and gives
     a standard abbreviation and the full surname
  4. records every change and a flag:
        ok       author known, nothing changed
        fixed    an OCR slip was corrected (see 'changes')
        fuzzy    corrected by close spelling - please confirm
        unknown  author not in the reference list - check the page

It cannot tell whether the BOOK is right (e.g. 'Conotrachelus naso Wang',
printed so in the book, is usually attributed to LeConte). That needs the
database check (verify_names.py) and an expert.

Usage
    python clean_authors.py out
Writes out/weevil_species_clean.csv and out/author_changes.csv
"""

import csv
import difflib
import re
import sys
from pathlib import Path

# standard abbreviation -> (full name, other spellings seen in print or OCR)
AUTHORS = {
    "Lec.":      ("LeConte",      ["Lec", "Lee.", "Lee", "LeConte", "Leconte", "Le Conte", "lec."]),
    "Say":       ("Say",          []),
    "Casey":     ("Casey",        []),
    "Horn":      ("Horn",         []),
    "Dietz":     ("Dietz",        []),
    "Boh.":      ("Boheman",      ["Boh", "Bah.", "Bah", "Boheman"]),
    "Smith":     ("Smith",        []),
    "Gyll.":     ("Gyllenhal",    ["Gyll", "Gyllenhal"]),
    "Chitt.":    ("Chittenden",   ["Chitt", "Chittenden"]),
    "Fall":      ("Fall",         []),
    "Fab.":      ("Fabricius",    ["Fab", "F.", "Fabricius"]),
    "Hbst.":     ("Herbst",       ["Hbst", "Herbst"]),
    "Wibmer":    ("Wibmer",       []),
    "Buch.":     ("Buchanan",     ["Buch", "Buchanan"]),
    "Kiss.":     ("Kissinger",    ["Kiss", "Kissinger"]),
    "Fahr.":     ("Fåhraeus",     ["Fah.", "Fahr", "Fahraeus", "Fåhraeus"]),
    "Blatch.":   ("Blatchley",    ["Blatch", "Blatchley"]),
    "O'Brien":   ("O'Brien",      ["OBrien", "O’Brien"]),
    "Walsh":     ("Walsh",        []),
    "Schoof":    ("Schoof",       []),
    "Henderson": ("Henderson",    []),
    "Sharp":     ("Sharp",        []),
    "Champ.":    ("Champion",     ["Champion"]),
    "Tanner":    ("Tanner",       []),
    "L.":        ("Linnaeus",     ["Linnaeus", "Linn."]),
    "Oliv.":     ("Olivier",      ["Oliv", "Olivier", "Oliver"]),
    "Gates":     ("Gates",        []),
    "Sanborn":   ("Sanborn",      []),
    "Salsbury":  ("Salsbury",     []),
    "Gerst.":    ("Gerstaecker",  ["Gerstaecker"]),
    "Illig.":    ("Illiger",      ["Illiger", "llliger", "Iliger"]),
    "Riley":     ("Riley",        []),
    "Barber":    ("Barber",       []),
    "Woodruff":  ("Woodruff",     []),
    "Payk.":     ("Paykull",      ["Paykull"]),
    "Colonnelli": ("Colonnelli",  []),
    "Panzer":    ("Panzer",       []),
    "Chevr.":    ("Chevrolat",    ["Chevrolat", "Cheyr.", "Chevr"]),
    "Mann.":     ("Mannerheim",   ["Mannerheim"]),
    "Scopoli":   ("Scopoli",      []),
    "Suffrian":  ("Suffrian",     []),
    "Duval":     ("Duval",        []),
    "Wollaston": ("Wollaston",    []),
    "Froelich":  ("Froelich",     []),
    "Sleeper":   ("Sleeper",      []),
    "Bedel":     ("Bedel",        []),
    "Germ.":     ("Germar",       ["Germar"]),
    "Wang":      ("Wang",         []),
    "Papp":      ("Papp",         []),
    "Hamilton":  ("Hamilton",     []),
    "Blanchard": ("Blanchard",    []),
    "Roelofs":   ("Roelofs",      []),
    "Kuschel":   ("Kuschel",      []),
    "Burke":     ("Burke",        []),
    "Goeze":     ("Goeze",        []),
    "Hopk.":     ("Hopkins",      ["Hopkins"]),
    "Motsch.":   ("Motschulsky",  ["Motschulsky", "Motshulsky"]),
    "Hart":      ("Hart",         []),
    "Kirby":     ("Kirby",        []),
    "Schoenh.":  ("Schoenherr",   ["Schoenherr", "Schönherr"]),
    "Pierce":    ("Pierce",       []),
    "Marshall":  ("Marshall",     []),
    "Anderson":  ("Anderson",     []),
}

# every spelling -> standard abbreviation
VARIANTS = {}
for std, (full, others) in AUTHORS.items():
    for v in [std, full, *others]:
        VARIANTS[v] = std


def match_author(name):
    """One author name (no brackets) -> (standard, how)."""
    if not name:
        return "", "none"
    if name in VARIANTS:
        return VARIANTS[name], ("exact" if name == VARIANTS[name] else "variant")
    best = difflib.get_close_matches(name, VARIANTS.keys(), n=1, cutoff=0.75)
    if best:
        return VARIANTS[best[0]], "fuzzy"
    return name, "unknown"


def clean_author(raw):
    """'( F.)' -> '(Fab.)', 'Cheyr.' -> 'Chevr.', '(Bah)' -> '(Boh.)', 'Lec. & Horn' ok."""
    s = re.sub(r"\s+", " ", raw).strip()
    s = re.sub(r"\(\s+", "(", s)
    s = re.sub(r"\s+\)", ")", s)
    bracket = s.startswith("(") and s.endswith(")")
    inner = s[1:-1].strip() if bracket else s
    # several authors joined with '&', 'and' or ','
    pieces = [p.strip() for p in re.split(r"\s*(?:&|\band\b|,)\s*", inner) if p.strip()]
    std, full, hows = [], [], []
    for p in pieces:
        a, how = match_author(p)
        std.append(a)
        full.append(AUTHORS[a][0] if a in AUTHORS else a)
        hows.append(how)
    join = " & ".join
    std_s, full_s = join(std), join(full)
    if bracket:
        std_s, full_s = f"({std_s})", f"({full_s})"
    if "unknown" in hows:
        how = "unknown"
    elif "fuzzy" in hows:
        how = "fuzzy"
    elif "variant" in hows or std_s != s:
        how = "fixed"
    else:
        how = "ok"
    return std_s, full_s, how


def reparse(line1, line2):
    """Genus, species, subspecies, author from the two raw OCR name lines,
    joining words OCR split ('Barile psis', 'pallid us', 'Ceutorh ynchus')."""
    fix = lambda t: t.replace("/", "l").replace("|", "l")
    w1 = fix(line1).split()
    line2 = fix(line2)
    line2 = re.sub(r"([a-z])(lec\.|Lec\.|lee\.|Lee\.)", r"\1 Lec.", line2)   # 'asperlec.'
    line2 = re.sub(r"^[a-z]+I+[a-z]*", lambda m: m.group(0).replace("I", "l"), line2)  # 'falIi'
    line2 = re.sub(r"^([a-z]+)([A-Z(])", r"\1 \2", line2)                   # 'nasoWang'
    w2 = line2.split()
    w2 = [w for w in w2 if w not in ("1", "I", "l", "|")]       # binder marks
    notes = []

    # line 1: a genus split in two ('Barile psis') when line 2 starts lower-case
    if len(w1) > 1 and w2 and w2[0][:1].islower() and all(w.isalpha() for w in w1):
        genus = "".join(w1)
        notes.append(f"genus joined: '{' '.join(w1)}' -> '{genus}'")
        rest = w2
    else:
        genus = w1[0] if w1 else ""
        rest = w1[1:] + w2                       # genus and species on one line

    if rest and rest[0] in ("sp.", "spp."):
        # unnamed species, e.g. 'sp. (subg. Cnemocyllus)': no author
        notes.append(f"unnamed species; note '{' '.join(rest[1:])}'")
        return genus, rest[0], " ".join(rest[1:]), "", notes, ""
    qualifier = ""
    if rest and rest[0] == "prob.":
        # uncertain identification, e.g. 'prob. elongata Casey'
        qualifier = rest.pop(0)
        notes.append("identification qualifier 'prob.' (probably)")

    # species epithet = leading lower-case words; a short fragment
    # (<= 3 letters, e.g. 'us') is the end of a split word
    lower = []
    while rest and re.fullmatch(r"[a-zJI][a-zA-Z\-]*", rest[0]) and not rest[0][:1].isupper() \
            or (rest and re.fullmatch(r"J[a-z]+", rest[0]) and not lower):
        lower.append(rest.pop(0))
    if not lower:
        return genus, "", "", " ".join(rest), notes, qualifier
    words = [lower[0]]
    for w in lower[1:]:
        if len(w) <= 3:
            notes.append(f"epithet joined: '{words[-1]} {w}' -> '{words[-1] + w}'")
            words[-1] += w
        else:
            words.append(w)
    species = words[0]
    if re.fullmatch(r"J[a-z]+", species):
        notes.append(f"OCR 'J'->'l': '{species}' -> 'l{species[1:]}'")
        species = "l" + species[1:]
    if "I" in species:
        notes.append(f"OCR 'I'->'l': '{species}'")
        species = species.replace("I", "l")
    subspecies = " ".join(words[1:])
    if subspecies:
        notes.append(f"subspecies/second epithet: '{subspecies}'")
    author = " ".join(rest)
    author = re.sub(r"\bLee\.?(?=\)|$|\s)", "Lec.", author)
    return genus, species, subspecies, author, notes, qualifier


def main(folder):
    folder = Path(folder)
    rows = list(csv.DictReader(open(folder / "weevil_species.csv", encoding="utf-8")))
    out, log = [], []
    for r in rows:
        genus, species, subsp, author_raw, notes, qualifier = reparse(r["name_line1"], r["name_line2"])
        std, full, how = clean_author(author_raw)
        if author_raw and std != author_raw:
            notes.append(f"author: '{author_raw}' -> '{std}'")
        if notes and how == "ok":
            how = "fixed"
        name = " ".join(x for x in (genus, species, subsp) if x)
        rec = {**r, "genus": genus, "species": species, "subspecies": subsp,
               "identification_qualifier": qualifier,
               "binomial": f"{genus} {species}".strip(),
               "full_name": " ".join(x for x in (genus, qualifier, species, subsp) if x),
               "author": std, "author_full": full, "author_raw_ocr": r["author"],
               "author_flag": how, "changes": "; ".join(notes)}
        out.append(rec)
        if notes or how in ("fuzzy", "unknown"):
            log.append({"pdf_page": r["pdf_page"], "ocr_line1": r["name_line1"],
                        "ocr_line2": r["name_line2"], "before": f"{r['binomial']} {r['author']}",
                        "after": f"{name} {std}", "flag": how, "changes": "; ".join(notes)})

    keys = list(dict.fromkeys(k for x in out for k in x))
    with open(folder / "weevil_species_clean.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(out)
    with open(folder / "author_changes.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(log[0]))
        w.writeheader()
        w.writerows(log)

    from collections import Counter
    print(Counter(x["author_flag"] for x in out))
    print(f"{len(log)} species changed or flagged -> author_changes.csv")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])

"""
Extract species names and Kansas county distribution maps from
Salsbury (2000) "The Weevils of Kansas" (scanned, OCR-ed PDF).

For every species page (a page whose text contains "Size:") it:
  1. reads the name block at the top-left of the page:
        line 1 = Genus
        line 2 = species + author abbreviation (e.g. "decipiens Lec.")
        (an optional 3rd line, e.g. a subspecies, is kept too)
  2. finds the Kansas county map at the top-right of the page and
     saves it as a PNG cropped to the map's outline
  3. writes everything to a CSV

Usage:
    pip install pymupdf opencv-python-headless numpy
    python extract_weevils.py "Salsbury_2000_-_Weevils_Of_Kansas.pdf" output_folder
"""

import csv
import re
import sys
from pathlib import Path

import cv2
import fitz  # PyMuPDF
import numpy as np

DPI = 200              # render resolution for map images
NAME_MAX_X = 260       # name block sits in the left half of the page (points)
HEADER_MIN_Y = 95      # skip page number + subfamily header above this (points)
MAP_REGION = (240, 85, 612, 290)   # x0, y0, x1, y1 search area for the map (points)


def page_lines(page):
    """Return text lines on a page as (x0, y0, x1, y1, text), top to bottom."""
    lines = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = " ".join(s["text"] for s in line["spans"])
            text = re.sub(r"\s+", " ", text).strip()
            if text:
                lines.append((*line["bbox"], text))
    return sorted(lines, key=lambda l: (round(l[1]), l[0]))


def clean_ocr(text):
    """Fix common OCR slips in names (e.g. 'corvu/us' -> 'corvulus')."""
    text = text.replace("/", "l").replace("|", "l")
    text = re.sub(r"\s+", " ", text)
    return text.strip(" .,;:-") if text.endswith((",", ";", ":", "-")) else text.strip()


def fix_epithet(word):
    """OCR fixes inside a lower-case species epithet."""
    if re.fullmatch(r"J[a-z]+", word):          # 'Jongipes' -> 'longipes'
        word = "l" + word[1:]
    if word[:1].islower():
        word = word.replace("I", "l")             # 'faIli' -> 'falli'
    return word


def split_species_author(text):
    """'decipiens Lec.' -> ('decipiens', 'Lec.', '').
    Also splits OCR-glued names such as 'asperLec.' or 'nasoWang'."""
    text = re.sub(r"\bLee\.", "Lec.", text)          # OCR: Lee. -> Lec.
    text = re.sub(r"([a-z])(lec\.|Lec\.)", r"\1 Lec.", text)
    text = re.sub(r"^[a-z]+I+[a-z]*", lambda m: m.group(0).replace("I", "l"),
                  text)                                # 'falIi' -> 'falli'
    text = re.sub(r"^([a-z]+)([A-Z(])", r"\1 \2", text)  # 'nasoWang'
    parts = text.split()
    if not parts:
        return "", "", ""
    if parts[0] in ("sp.", "spp.", "prob."):
        # e.g. 'sp. (subg. Cnemocyllus)' or 'prob. elongata Casey'
        return parts[0], "", " ".join(parts[1:])
    species = fix_epithet(parts[0])
    # author = rest of the text, up to anything that is clearly not a name
    author = " ".join(p for p in parts[1:] if p not in ("1", "I"))
    return species, author, ""


def parse_name_block(lines):
    """Genus, species, author, subfamily from the top of a species page."""
    size_y = next((l[1] for l in lines if l[4].startswith("Size")), None)
    if size_y is None:
        return None

    # subfamily header: centred line near the top, above the name block
    header = [l[4] for l in lines
              if l[1] < HEADER_MIN_Y and not l[4].isdigit() and len(l[4]) > 2
              and re.fullmatch(r"[A-Za-z]+(inae|idae)", l[4].strip())]
    subfamily = header[-1].strip() if header else ""

    name_lines = [l[4] for l in lines
                  if HEADER_MIN_Y <= l[1] < size_y and l[0] < NAME_MAX_X
                  and len(l[4]) > 1]
    if len(name_lines) < 2:
        return None
    # species pages start with a single capitalised genus word;
    # identification-key pages (couplets with "....") are skipped
    if "...." in name_lines[0] + name_lines[1] or not re.fullmatch(
            r"[A-Z][a-z]+", clean_ocr(name_lines[0]).split()[0]):
        return None

    # a stray subfamily header can sit inside the name block - drop it
    name_lines = [t for t in name_lines
                  if not re.fullmatch(r"[A-Za-z]+(inae|idae)", t.strip())]
    if len(name_lines) < 1:
        return None

    first = clean_ocr(name_lines[0]).split()
    genus = first[0]
    if len(first) > 1:
        # genus and species printed on the same line
        rest = " ".join(first[1:] + [clean_ocr(t) for t in name_lines[1:]])
    else:
        rest = " ".join(clean_ocr(t) for t in name_lines[1:])
    species, author, extra = split_species_author(rest)
    return {
        "subfamily": subfamily,
        "genus": genus,
        "species": species,
        "author": author,
        "extra_name_text": extra,
        "binomial": f"{genus} {species}",
        "name_line1": name_lines[0],
        "name_line2": name_lines[1] if len(name_lines) > 1 else "",
    }


def extract_map(page, out_png):
    """Crop the Kansas county map from the top-right of the page."""
    zoom = DPI / 72
    x0, y0, x1, y1 = MAP_REGION
    clip = fitz.Rect(x0, y0, min(x1, page.rect.x1), y1)
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip,
                          colorspace=fitz.csGRAY)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w)

    # dark lines -> white on black, then join the county grid into one blob
    _, bw = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    bw = cv2.dilate(bw, np.ones((5, 5), np.uint8), iterations=2)
    contours, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return False

    x, y, w, h = cv2.boundingRect(max(contours, key=cv2.contourArea))
    # Kansas is ~2:1 wide; reject anything that clearly isn't the map
    if w < 0.25 * img.shape[1] or not (1.4 < w / max(h, 1) < 3.5):
        return False

    pad = 6
    crop = img[max(y - pad, 0): y + h + pad, max(x - pad, 0): x + w + pad]
    cv2.imwrite(str(out_png), crop)
    return True


def safe_name(text):
    return re.sub(r"[^A-Za-z0-9_]+", "_", text).strip("_")


def main(pdf_path, out_dir):
    out_dir = Path(out_dir)
    map_dir = out_dir / "maps"
    map_dir.mkdir(parents=True, exist_ok=True)

    doc = fitz.open(pdf_path)
    rows = []
    for i, page in enumerate(doc):
        lines = page_lines(page)
        rec = parse_name_block(lines)
        if rec is None:
            continue

        book_page = next((l[4] for l in lines if l[4].isdigit() and l[1] < 60), "")
        png = map_dir / f"p{i + 1:03d}_{safe_name(rec['binomial'])}.png"
        has_map = extract_map(page, png)

        if not rec["subfamily"] and rows:
            rec["subfamily"] = rows[-1]["subfamily"]
        rows.append({"pdf_page": i + 1, "book_page": book_page, **rec,
                     "map_file": str(png.relative_to(out_dir)) if has_map else ""})

    csv_path = out_dir / "weevil_species.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    n_maps = sum(1 for r in rows if r["map_file"])
    print(f"{len(rows)} species pages found, {n_maps} maps saved")
    print(f"Table: {csv_path}")
    print(f"Maps:  {map_dir}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])

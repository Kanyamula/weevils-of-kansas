"""
Detect the shaded (hatched) Kansas counties on each species map from
Salsbury (2000) "The Weevils of Kansas", and build a species x county table.

Run AFTER extract_weevils.py (which writes weevil_species.csv and maps/).

Method
  1. A blank map from the book is used as a template. Its county cells are
     found as the white areas between the printed county lines, and each
     cell is named by overlap with the US Census county shapefile
     (cb_2016_us_county_500k, Kansas = STATEFP 20).
  2. Each species map is aligned to the template (bounding box + ECC fine
     alignment).
  3. Horizontal / vertical county lines are removed; the diagonal hatching
     is left. A county is "recorded" when hatching covers more than
     THRESHOLD of its (slightly shrunk) area.

Usage
    pip install pymupdf opencv-python-headless numpy geopandas matplotlib
    python detect_counties.py extract_folder county_shapefile.shp

Outputs (in extract_folder)
    species_county_long.csv   one row per species x recorded county
    species_county_summary.csv one row per species: n counties + list
    species_county_matrix.csv  species (rows) x 105 counties (0/1)
    qc/                        map with detected counties tinted green
    county_species_richness.png  number of species recorded per county
"""

import csv
import sys
from pathlib import Path

import cv2
import geopandas as gpd
import numpy as np

TEMPLATE = "p584_Sphenophorus_striatipennis.png"   # a map with no shading
DARK = 180          # grey level below which a pixel counts as ink
THRESHOLD = 0.07    # fraction of a county covered by hatching -> recorded
ERODE = 7           # shrink county masks (px) to ignore boundary lines


# ---------------------------------------------------------------- alignment
def frame(img):
    """Map extent: ink extent, ignoring sparse stray marks at the edges."""
    d = img < 128
    cols = np.nonzero(d.sum(0) > 0.05 * d.shape[0])[0]
    rows = np.nonzero(d.sum(1) > 0.05 * d.shape[1])[0]
    return cols.min(), cols.max(), rows.min(), rows.max()


class Aligner:
    def __init__(self, tpl):
        self.tpl = tpl
        self.tb = frame(tpl)
        self.tpl_f = cv2.GaussianBlur((tpl < 128).astype(np.float32), (0, 0), 2)

    def __call__(self, img):
        x0, x1, y0, y1 = frame(img)
        X0, X1, Y0, Y1 = self.tb
        sx, sy = (X1 - X0) / (x1 - x0), (Y1 - Y0) / (y1 - y0)
        M = np.float32([[sx, 0, X0 - x0 * sx], [0, sy, Y0 - y0 * sy]])
        h, w = self.tpl.shape
        out = cv2.warpAffine(img, M, (w, h), borderValue=255)
        # fine alignment
        src = cv2.GaussianBlur((out < 128).astype(np.float32), (0, 0), 2)
        E = np.eye(2, 3, dtype=np.float32)
        try:
            _, E = cv2.findTransformECC(
                self.tpl_f, src, E, cv2.MOTION_AFFINE,
                (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 100, 1e-5), None, 5)
            out = cv2.warpAffine(out, E, (w, h),
                                 flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP,
                                 borderValue=255)
        except cv2.error:
            pass
        return out


# --------------------------------------------------------- county masks
def county_masks(tpl, shp):
    ks = gpd.read_file(shp)
    if ks.crs is None:
        ks = ks.set_crs("EPSG:4269")           # Census cartographic files
    ks = ks[ks.STATEFP == "20"].to_crs("EPSG:3857").reset_index(drop=True)

    # rasterise county polygons onto the template's frame
    bx0, bx1, by0, by1 = frame(tpl)
    minx, miny, maxx, maxy = ks.total_bounds
    sx, sy = (bx1 - bx0) / (maxx - minx), (by1 - by0) / (maxy - miny)
    lab = np.zeros(tpl.shape, np.int32)
    for i, geom in enumerate(ks.geometry):
        for p in ([geom] if geom.geom_type == "Polygon" else geom.geoms):
            c = np.array(p.exterior.coords)
            px = np.c_[bx0 + (c[:, 0] - minx) * sx, by0 + (maxy - c[:, 1]) * sy]
            cv2.fillPoly(lab, [np.round(px).astype(np.int32)], i + 1)

    # white cells between the printed county lines
    ink = cv2.dilate((tpl < 128).astype(np.uint8), np.ones((3, 3), np.uint8))
    n, cc = cv2.connectedComponents((1 - ink).astype(np.uint8), connectivity=4)
    masks = {}
    for k in range(1, n):
        m = cc == k
        if m.sum() < 60 or m[0].any() or m[-1].any() or m[:, 0].any() or m[:, -1].any():
            continue                                  # noise or outside the state
        ids, cnt = np.unique(lab[m], return_counts=True)
        for i, c in zip(ids, cnt):                    # split merged cells
            if i > 0 and c / m.sum() > 0.25:
                masks[i] = masks.get(i, 0) | (m & (lab == i)).astype(np.uint8)
    k = np.ones((ERODE, ERODE), np.uint8)
    masks = {i: cv2.erode(m, k) > 0 for i, m in masks.items()}
    if len(masks) != len(ks):
        print(f"WARNING: {len(masks)} county cells found, expected {len(ks)}")
    return masks, ks


# ------------------------------------------------------------- detection
def hatching(img):
    """Ink that is not a horizontal/vertical county line (= diagonal hatching)."""
    d = (img < DARK).astype(np.uint8)
    h = cv2.morphologyEx(d, cv2.MORPH_OPEN, np.ones((1, 13), np.uint8))
    v = cv2.morphologyEx(d, cv2.MORPH_OPEN, np.ones((13, 1), np.uint8))
    lines = cv2.dilate(h | v, np.ones((5, 5), np.uint8))
    return (d & (1 - lines)).astype(bool)


def main(folder, shp):
    folder = Path(folder)
    tpl = cv2.imread(str(folder / "maps" / TEMPLATE), 0)
    align = Aligner(tpl)
    masks, ks = county_masks(tpl, shp)
    qc_dir = folder / "qc"
    qc_dir.mkdir(exist_ok=True)

    species = list(csv.DictReader(open(folder / "weevil_species.csv", encoding="utf-8")))
    counties = sorted(masks, key=lambda i: ks.NAME[i - 1])
    long_rows, summary_rows, matrix_rows = [], [], []

    for sp in species:
        if not sp["map_file"]:
            continue
        img = align(cv2.imread(str(folder / sp["map_file"]), 0))
        hat = hatching(img)
        cover = {i: float(hat[m].mean()) for i, m in masks.items()}
        present = [i for i in counties if cover[i] > THRESHOLD]

        base = {k: sp[k] for k in ("pdf_page", "book_page", "subfamily",
                                   "genus", "species", "author", "binomial")}
        for i in present:
            long_rows.append({**base, "county": ks.NAME[i - 1],
                              "fips": ks.GEOID[i - 1],
                              "hatch_cover": round(cover[i], 3)})
        summary_rows.append({**base, "n_counties": len(present),
                             "counties": "; ".join(ks.NAME[i - 1] for i in present)})
        matrix_rows.append({"binomial": sp["binomial"], "pdf_page": sp["pdf_page"],
                            **{ks.NAME[i - 1]: int(i in present) for i in counties}})

        # QC image: detected counties tinted green
        col = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        for i in present:
            m = masks[i]
            col[m] = (col[m] * 0.4 + np.array([0, 200, 0]) * 0.6).astype(np.uint8)
        cv2.imwrite(str(qc_dir / Path(sp["map_file"]).name), col)

    def write(name, rows):
        with open(folder / name, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    write("species_county_long.csv", long_rows)
    write("species_county_summary.csv", summary_rows)
    write("species_county_matrix.csv", matrix_rows)

    # species richness per county
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rich = {r: sum(1 for x in long_rows if x["fips"] == r) for r in ks.GEOID}
    ks["n_species"] = ks.GEOID.map(rich)
    ax = ks.to_crs("EPSG:26914").plot(column="n_species", cmap="viridis",
                                      edgecolor="white", linewidth=0.4,
                                      legend=True, figsize=(11, 5),
                                      legend_kwds={"label": "Weevil species recorded",
                                                   "shrink": 0.6})
    ax.set_axis_off()
    ax.set_title("Weevil species recorded per Kansas county (Salsbury 2000 maps)")
    plt.savefig(folder / "county_species_richness.png", dpi=200, bbox_inches="tight")

    print(f"{len(summary_rows)} species, {len(long_rows)} species-county records")
    print(f"{sum(r['n_counties'] == 0 for r in summary_rows)} maps with no shaded county")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])

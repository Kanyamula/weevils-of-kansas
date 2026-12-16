"""
Weevils of Kansas: a web app for the Salsbury (2000) extraction pipeline.

Runs the eight scripts in order, shows what each one produced, and lets you
check pages, maps and names by eye before exporting to GBIF or Symbiota.

Put this file in the same folder as the scripts, then:
    pip install -r requirements.txt
    streamlit run app.py
"""

import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pandas as pd
import streamlit as st

HERE = Path(__file__).resolve().parent
TEMPLATE = "p584_Sphenophorus_striatipennis.png"     # blank map used by detect_counties.py
# US Census Bureau cartographic boundary file (counties, 1:500,000, 2016), public domain
CENSUS_COUNTIES_URL = "https://www2.census.gov/geo/tiger/GENZ2016/shp/cb_2016_us_county_500k.zip"
SHP_PARTS = (".shp", ".shx", ".dbf", ".prj", ".cpg")
REVIEW_COLS = ["decision", "final_name", "review_notes"]          # editable on the Verify tab
DECISIONS = ["", "accept", "use database name", "corrected by hand", "reject"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

st.set_page_config(page_title="Weevils of Kansas: data extraction", page_icon="🪲", layout="wide")


# ----------------------------------------------------------------- helpers
def out_file(name):
    return Path(st.session_state.out) / name


def mtime(p):
    p = Path(p)
    return p.stat().st_mtime if p.exists() else 0


@st.cache_data(show_spinner=False)
def _read(path, _mt):
    try:
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError:          # a step that stopped half-way leaves an empty file
        return None


def table(name):
    p = out_file(name)
    return _read(str(p), mtime(p)) if p.exists() else None


@st.cache_data(show_spinner=False)
def _page_png(pdf, pno, _mt, zoom=1.5):
    import fitz
    with fitz.open(pdf) as doc:
        return doc[int(pno) - 1].get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes("png")


def page_png(pno):
    pdf = st.session_state.get("pdf", "")
    if not pdf or not Path(pdf).exists() or not str(pno).isdigit():
        return None
    return _page_png(pdf, int(pno), mtime(pdf))


def run_script(script, *args):
    """Run one pipeline script as its own process and show what it printed."""
    cmd = [sys.executable, str(HERE / script), *map(str, args)]
    with st.status(f"Running {script} …", expanded=False) as box:
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=HERE)
        log = "\n".join(x for x in (p.stdout.strip(), p.stderr.strip()) if x)
        st.code(log or "(no output)", language=None)
        ok = p.returncode == 0
        box.update(label=f"{script}: {'done' if ok else 'failed, see the log'}",
                   state="complete" if ok else "error", expanded=not ok)
    st.cache_data.clear()
    return ok


def need(*names):
    """Stop the tab with a message if an earlier step has not been run."""
    missing = [n for n in names if not out_file(n).exists()]
    if missing:
        st.info("Run the earlier steps first. Missing: " + ", ".join(missing))
        return False
    return True


def species_label(r):
    return f"p{int(r['pdf_page']):03d} · {r['binomial']}"


def show_page(pno, caption=True):
    img = page_png(pno)
    if img is None:
        st.caption("Add the PDF in the sidebar to see the book page.")
    else:
        st.image(img, caption=f"PDF page {pno}" if caption else None)


def split_names(text):
    return [x.strip() for x in re.split(r"[;,]", text or "") if x.strip()]


def unzip_shapefile(zf, dest):
    """Keep only the shapefile parts of a zip, flat in dest; return the .shp path or None."""
    dest.mkdir(parents=True, exist_ok=True)
    for m in zf.namelist():
        if Path(m).suffix.lower() in SHP_PARTS and not m.endswith("/"):
            (dest / Path(m).name).write_bytes(zf.read(m))
    found = sorted(dest.glob("*.shp"))
    return found[0] if found else None


def download_census_counties(dest):
    """Download the Census county file once into dest; reuse it if already there."""
    have = dest / "cb_2016_us_county_500k.shp"
    if have.exists():
        return have
    import io
    import requests
    r = requests.get(CENSUS_COUNTIES_URL, timeout=180)
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        return unzip_shapefile(z, dest)


# ----------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("Inputs")
    st.session_state.out = st.text_input(
        "Output folder", value=st.session_state.get("out", os.environ.get("WEEVIL_OUT", str(HERE / "out"))),
        help="All scripts read and write here.")
    Path(st.session_state.out).mkdir(parents=True, exist_ok=True)

    st.subheader("Book PDF")
    up = st.file_uploader("Upload Salsbury (2000)", type=["pdf"])
    if up is not None:
        dest = out_file("salsbury2000.pdf")
        if not dest.exists() or dest.stat().st_size != up.size:
            dest.write_bytes(up.getbuffer())
        st.session_state.pdf = str(dest)
    path = st.text_input("…or path to the PDF on this computer", value=st.session_state.get("pdf", ""))
    if path:
        st.session_state.pdf = path
    pdf_ok = bool(st.session_state.get("pdf")) and Path(st.session_state.pdf).exists()
    st.caption("PDF found ✓" if pdf_ok else "No PDF yet")

    st.subheader("Kansas county shapefile")
    st.caption("cb_2016_us_county_500k (US Census). Download it from the Census Bureau, "
               "upload the .zip, or give the .shp path.")
    cached = out_file("shapefile") / "cb_2016_us_county_500k.shp"
    if not st.session_state.get("shp") and cached.exists():   # downloaded in an earlier session
        st.session_state.shp = str(cached)
    if st.button("Download from US Census", help=CENSUS_COUNTIES_URL):
        try:
            with st.spinner("Downloading county boundaries from census.gov …"):
                got = download_census_counties(out_file("shapefile"))
            if got:
                st.session_state.shp = str(got)
                st.success("County shapefile downloaded")
            else:
                st.error("The download had no .shp file in it.")
        except Exception as e:                          # no internet, server down, etc.
            st.error(f"Download failed ({e}). Upload the .zip instead.")
    shp_zip = st.file_uploader("…or upload shapefile .zip", type=["zip"])
    if shp_zip is not None:
        with zipfile.ZipFile(shp_zip) as z:
            found = unzip_shapefile(z, out_file("shapefile"))
        if found:
            st.session_state.shp = str(found)
    shp = st.text_input("…or path to the .shp", value=st.session_state.get("shp", ""))
    if shp:
        st.session_state.shp = shp
    shp_ok = bool(st.session_state.get("shp")) and Path(st.session_state.shp).exists()
    st.caption("Shapefile found ✓" if shp_ok else "No shapefile yet")

    st.divider()
    st.subheader("Progress")
    for label, f in (("1 Names and maps", "weevil_species.csv"), ("2 Clean names", "weevil_species_clean.csv"),
                     ("3 Fact sheets", "weevil_factsheets.csv"), ("4 County records", "species_county_long.csv"),
                     ("5 Verified names", "names_verified.csv"), ("5 Names reviewed", "names_reviewed.csv"),
("6 Validation sample", "validation_sample.csv"),
                     ("7 GBIF archive", "dwca_salsbury2000.zip"),
                     ("7 Symbiota files", "symbiota_checklist_batch.csv")):
        st.write(("✅ " if out_file(f).exists() else "⬜ ") + label)


# ----------------------------------------------------------------- pages
st.title("Weevils of Kansas: data extraction from Salsbury (2000)")
tabs = st.tabs(["Overview", "1 · Extract", "2 · Names", "3 · Fact sheets", "4 · Counties",
                "5 · Verify", "6 · Validate", "7 · Export"])

# Overview -------------------------------------------------------------------
with tabs[0]:
    sp, fa, cl = table("weevil_species.csv"), table("weevil_factsheets.csv"), table("species_county_long.csv")
    nv = table("names_verified.csv")
    c = st.columns(4)
    c[0].metric("Species pages", len(sp) if sp is not None else "–")
    c[1].metric("Maps saved", int((sp.map_file != "").sum()) if sp is not None else "–")
    c[2].metric("Species × county records", len(cl) if cl is not None else "–")
    c[3].metric("Names to check", int((nv.check == "CHECK").sum()) if nv is not None and "check" in nv else "–")
    st.markdown(
        "**Pipeline.** 1 read names and crop maps from the scanned book → 2 clean names and authors → "
        "3 read size, shape, colour, description, adult dates and hosts → 4 detect the shaded counties on "
        "each map → 5 check names against Catalogue of Life / GBIF → 6 check a random sample by hand → "
        "7 export a GBIF checklist archive and Symbiota upload files.")
    rich = out_file("county_species_richness.png")
    if rich.exists():
        st.image(str(rich), caption="Weevil species recorded per Kansas county")

# 1 Extract --------------------------------------------------------------------
with tabs[1]:
    st.subheader("Read species names and crop the county maps")
    if st.button("Run step 1", type="primary", disabled=not pdf_ok, key="run1"):
        run_script("extract_weevils.py", st.session_state.pdf, st.session_state.out)
    if not pdf_ok:
        st.info("Add the book PDF in the sidebar.")
    sp = table("weevil_species.csv")
    if sp is not None:
        st.dataframe(sp, hide_index=True)
        no_map = sp[sp.map_file == ""]
        if len(no_map):
            st.warning(f"{len(no_map)} species pages without a map: "
                       + ", ".join(species_label(r) for _, r in no_map.head(15).iterrows())
                       + (" …" if len(no_map) > 15 else ""))
        with_map = sp[sp.map_file != ""]
        if len(with_map):
            pick = st.selectbox("Look at a map", with_map.index,
                                format_func=lambda i: species_label(with_map.loc[i]), key="map1")
            a, b = st.columns(2)
            with a:
                st.image(str(out_file(with_map.loc[pick, "map_file"])), caption="Cropped map")
            with b:
                show_page(with_map.loc[pick, "pdf_page"])

# 2 Names ---------------------------------------------------------------------
with tabs[2]:
    st.subheader("Clean genus, species and author names")
    if need("weevil_species.csv") and st.button("Run step 2", type="primary", key="run2"):
        run_script("clean_authors.py", st.session_state.out)
    sc, ch = table("weevil_species_clean.csv"), table("author_changes.csv")
    if sc is not None:
        counts = sc.author_flag.value_counts()
        c = st.columns(4)
        for col, flag, note in zip(c, ("ok", "fixed", "fuzzy", "unknown"),
                                   ("nothing changed", "OCR slip corrected", "please confirm", "check the page")):
            col.metric(flag, int(counts.get(flag, 0)), help=note)
    if ch is not None and len(ch):
        flags = st.multiselect("Show changes flagged as", ["fixed", "fuzzy", "unknown"],
                               default=["fuzzy", "unknown"])
        view = ch[ch.flag.isin(flags)] if flags else ch
        st.dataframe(view, hide_index=True)
        if len(view):
            pick = st.selectbox("Check one against the book", view.index,
                                format_func=lambda i: f"p{int(view.loc[i, 'pdf_page']):03d} · {view.loc[i, 'after']}",
                                key="name2")
            a, b = st.columns([1, 2])
            with a:
                r = view.loc[pick]
                st.markdown(f"**OCR:** `{r.ocr_line1}` / `{r.ocr_line2}`  \n**Before:** {r.before}  \n"
                            f"**After:** {r.after}  \n**Flag:** {r.flag}  \n**Changes:** {r.changes or '–'}")
            with b:
                show_page(view.loc[pick, "pdf_page"])

# 3 Fact sheets ---------------------------------------------------------------
with tabs[3]:
    st.subheader("Size, shape, colour, description, adult dates and hosts")
    if need("weevil_species.csv"):
        if not out_file("weevil_species_clean.csv").exists():
            st.caption("Tip: run step 2 first, so the fact sheets use the cleaned names.")
        if st.button("Run step 3", type="primary", disabled=not pdf_ok, key="run3"):
            run_script("parse_factsheets.py", st.session_state.pdf, st.session_state.out)
    fa = table("weevil_factsheets.csv")
    if fa is not None:
        fields = ["size_min_mm", "shape", "colour", "description", "dates_text", "months_active",
                  "hosts_text", "host_taxa_candidates"]
        fill = pd.DataFrame({"field": fields,
                             "filled": [int((fa[f] != "").sum()) if f in fa else 0 for f in fields]})
        fill["share"] = fill.filled / max(len(fa), 1)
        a, b = st.columns(2)
        with a:
            st.markdown("**How complete is each field?**")
            st.dataframe(fill, hide_index=True, column_config={
                "share": st.column_config.ProgressColumn("share of species", min_value=0, max_value=1,
                                                         format="percent")})
        with b:
            st.markdown("**Adult activity: species recorded in each month**")
            months = [int(m) for v in fa.get("months_active", []) for m in str(v).split(";") if m.isdigit()]
            st.bar_chart(pd.Series(months).value_counts().reindex(range(1, 13), fill_value=0)
                         .rename(index=dict(enumerate(MONTHS, 1))), x_label="Month", y_label="Species")
        pick = st.selectbox("Compare one species with its page", fa.index,
                            format_func=lambda i: species_label(fa.loc[i]), key="fact3")
        r = fa.loc[pick]
        a, b = st.columns([1, 1])
        with a:
            st.markdown(f"### *{r.binomial}* {r.get('author', '')}")
            st.markdown(
                f"**Subfamily:** {r.get('subfamily', '')}  \n**Size:** {r.get('size_text', '')} "
                f"({r.get('size_min_mm', '')}–{r.get('size_max_mm', '')} mm)  \n"
                f"**Shape:** {r.get('shape', '')}  \n**Colour:** {r.get('colour', '')}  \n"
                f"**Adults:** {r.get('dates_text', '')}  \n**Months:** {r.get('first_month', '')} – "
                f"{r.get('last_month', '')}  \n**Hosts:** {r.get('hosts_text', '')}  \n"
                f"**Host names found:** {r.get('host_taxa_candidates', '') or '–'}")
            with st.expander("Description"):
                st.write(r.get("description", ""))
        with b:
            show_page(r.pdf_page)

# 4 Counties ------------------------------------------------------------------
with tabs[4]:
    st.subheader("Detect the shaded counties on each map")
    if need("weevil_species.csv"):
        tpl_ok = out_file(Path("maps") / TEMPLATE).exists()
        if not tpl_ok:
            st.warning(f"The blank template map maps/{TEMPLATE} is missing; step 1 should have made it.")
        if not shp_ok:
            st.info("Add the county shapefile in the sidebar.")
        if st.button("Run step 4", type="primary", disabled=not (shp_ok and tpl_ok), key="run4"):
            run_script("detect_counties.py", st.session_state.out, st.session_state.shp)
    sm = table("species_county_summary.csv")
    if sm is not None:
        sm["n"] = pd.to_numeric(sm.n_counties, errors="coerce")
        c = st.columns(3)
        c[0].metric("Maps read", len(sm))
        c[1].metric("Median counties per species", int(sm.n.median()))
        c[2].metric("Maps with no county detected", int((sm.n == 0).sum()))
        rich = out_file("county_species_richness.png")
        if rich.exists():
            st.image(str(rich))
        pick = st.selectbox("Check one map", sm.index,
                            format_func=lambda i: f"{species_label(sm.loc[i])} ({sm.loc[i, 'n_counties']} counties)",
                            key="cty4")
        sp = table("weevil_species.csv")
        mf = sp.set_index("pdf_page").map_file.get(sm.loc[pick, "pdf_page"], "") if sp is not None else ""
        a, b = st.columns(2)
        with a:
            if mf:
                st.image(str(out_file(mf)), caption="Map in the book")
        with b:
            qc = out_file(mf.replace("maps/", "qc/")) if mf else None
            if qc and qc.exists():
                st.image(str(qc), caption="Detected counties tinted green")
        st.write("**Detected:** " + (sm.loc[pick, "counties"] or "none"))

# 5 Verify --------------------------------------------------------------------
with tabs[5]:
    st.subheader("Check weevil and host names against Catalogue of Life and GBIF")
    st.caption("Needs an internet connection. Uses the Global Names Verifier; the GBIF check is optional and slower.")
    if need("weevil_factsheets.csv"):
        gb = st.checkbox("Also check each name in the GBIF Backbone")
        if st.button("Run step 5", type="primary", key="run5"):
            run_script("verify_names.py", st.session_state.out, *(["--gbif"] if gb else []))
    nv = table("names_verified.csv")
    if nv is not None:
        c = st.columns(len(nv.gn_match_type.unique()) or 1)
        for col, (k, v) in zip(c, nv.gn_match_type.replace("", "no answer").value_counts().items()):
            col.metric(k, int(v))
        # bring back decisions saved in an earlier session (the cloud app forgets files when it restarts)
        with st.expander("Restore my decisions from a saved names_reviewed.csv"):
            up_rv = st.file_uploader("names_reviewed.csv", type=["csv"], key="restore5")
            if up_rv is not None and st.session_state.get("restored5") != up_rv.file_id:
                st.session_state.restored5 = up_rv.file_id         # apply each upload once only
                try:
                    new = pd.read_csv(up_rv, dtype=str, keep_default_na=False)
                except Exception as e:
                    new = None
                    st.error(f"Could not read that file ({e}).")
                if new is not None:
                    missing = [c for c in ["name", *REVIEW_COLS] if c not in new]
                    if missing:
                        st.error("That is not a names_reviewed.csv: missing column(s) " + ", ".join(missing))
                    else:
                        old = table("names_reviewed.csv")
                        merged = {r["name"]: r for _, r in old.iterrows()} if old is not None else {}
                        if "role" not in new:
                            new["role"] = new["name"].map(dict(zip(nv["name"], nv.role))).fillna("")
                        for _, r in new.iterrows():               # the uploaded file wins for the same name
                            merged[r["name"]] = r
                        out_rv = pd.DataFrame(merged.values())[["name", "role", *REVIEW_COLS]]
                        out_rv.sort_values(["role", "name"]).to_csv(out_file("names_reviewed.csv"), index=False)
                        st.cache_data.clear()
                        unknown = int((~new["name"].isin(nv["name"])).sum())
                        st.success(f"Restored {len(new)} decisions."
                                   + (f" {unknown} of them are for names not in this names_verified.csv; "
                                      "they are kept and will match if those names come back." if unknown else ""))

        # your decisions are kept in their own file, so re-running step 5 never erases them
        rv = table("names_reviewed.csv")
        saved = {r["name"]: r for _, r in rv.iterrows()} if rv is not None else {}
        nv = nv.copy()
        for col in REVIEW_COLS:
            nv[col] = nv["name"].map(lambda n, c=col: saved.get(n, {}).get(c, ""))
        to_check = nv[nv.check == "CHECK"]
        done = int((to_check.decision != "").sum())
        st.markdown(f"#### Review the names ({done} of {len(to_check)} CHECK names decided)")
        st.caption("Fill in **decision**, **final_name** and **review_notes**, then press **Save decisions**. "
                   "Save before changing the filters. 'accept' and 'use database name' fill final_name "
                   "for you when it is empty.")

        role = st.radio("Names", ["weevil", "host", "both"], horizontal=True)
        only = st.checkbox("Only rows marked CHECK", value=True)
        undecided = st.checkbox("Only names without a decision", value=False)
        v = nv if role == "both" else nv[nv.role == role]
        if only:
            v = v[v.check == "CHECK"]
        if undecided:
            v = v[v.decision == ""]
        front = ["name", "role", *REVIEW_COLS, "check", "gn_match_type", "gn_matched_name",
                 "gn_current_name", "book_author", "author_check"]
        v = v[[c for c in front if c in v] + [c for c in v if c not in front]]
        edited = st.data_editor(
            v, hide_index=True, key=f"edit5_{role}_{only}_{undecided}",
            disabled=[c for c in v.columns if c not in REVIEW_COLS],
            column_config={
                "decision": st.column_config.SelectboxColumn(
                    "decision", options=DECISIONS,
                    help="accept = the name is right as extracted; use database name = take the "
                         "database's current name; corrected by hand = type it in final_name; "
                         "reject = not a real taxon name (OCR junk, a place, a person)"),
                "final_name": st.column_config.TextColumn("final_name", help="The name to use in the exports"),
                "review_notes": st.column_config.TextColumn("review_notes")})

        if st.button("Save decisions", type="primary", key="save5"):
            for _, r in edited.iterrows():
                rec = {c: str(r[c] or "").strip() for c in REVIEW_COLS}
                if rec["decision"] == "accept" and not rec["final_name"]:
                    rec["final_name"] = r["name"]
                if rec["decision"] == "use database name" and not rec["final_name"]:
                    rec["final_name"] = r.get("gn_current_name") or r.get("gn_matched_name") or ""
                if rec["decision"] == "reject":
                    rec["final_name"] = ""
                if any(rec.values()):
                    saved[r["name"]] = {"name": r["name"], "role": r["role"], **rec}
                else:
                    saved.pop(r["name"], None)               # cleared by hand
            pd.DataFrame(saved.values(), columns=["name", "role", *REVIEW_COLS]) \
              .sort_values(["role", "name"]).to_csv(out_file("names_reviewed.csv"), index=False)
            st.cache_data.clear()
            st.success(f"Saved {len(saved)} decisions to names_reviewed.csv")
            st.rerun()

        a, b = st.columns(2)
        a.download_button("Download names_verified.csv", out_file("names_verified.csv").read_bytes(),
                          "names_verified.csv", "text/csv")
        if out_file("names_reviewed.csv").exists():
            b.download_button("Download names_reviewed.csv (your decisions)",
                              out_file("names_reviewed.csv").read_bytes(), "names_reviewed.csv", "text/csv")

# 6 Validate ------------------------------------------------------------------
with tabs[6]:
    st.subheader("Check a random sample by hand")
    st.caption("For each sampled species, compare the book page and the green-tinted map with what was "
               "extracted, fill in the columns, and save. The scores below update as you go.")
    vpath = out_file("validation_sample.csv")
    if need("weevil_factsheets.csv", "species_county_summary.csv"):
        n = st.number_input("Sample size", 10, 300, 50, step=10)
        vs_old = table("validation_sample.csv")
        started = vs_old is not None and (vs_old[["name_ok", "dates_ok", "hosts_ok"]] != "").any().any()
        sure = True
        if started:
            sure = st.checkbox("A sample with answers already exists. Replace it (answers will be lost)?")
        if st.button("Draw sample", type="primary", disabled=not sure, key="run6"):
            run_script("make_validation_sample.py", st.session_state.out, n)
    vs = table("validation_sample.csv")
    if vs is not None:
        yn = st.column_config.SelectboxColumn(options=["", "Y", "N"])
        editable = ["name_ok", "missed_counties", "extra_counties", "dates_ok", "hosts_ok", "notes"]
        edited = st.data_editor(
            vs, hide_index=True, key="edit6",
            disabled=[c for c in vs.columns if c not in editable],
            column_config={"name_ok": yn, "dates_ok": yn, "hosts_ok": yn,
                           "missed_counties": st.column_config.TextColumn(help="Hatched counties NOT tinted green, separated by ;"),
                           "extra_counties": st.column_config.TextColumn(help="Tinted counties that are NOT hatched, separated by ;")})
        if st.button("Save answers", key="save6"):
            edited.to_csv(vpath, index=False)
            st.cache_data.clear()
            st.success(f"Saved {vpath.name}")

        pick = st.selectbox("Look at one sampled species", edited.index,
                            format_func=lambda i: species_label(edited.loc[i]), key="val6")
        r = edited.loc[pick]
        a, b = st.columns(2)
        with a:
            show_page(r.pdf_page)
        with b:
            qc = out_file(r.qc_image) if r.qc_image else None
            if qc and qc.exists():
                st.image(str(qc), caption="Detected counties tinted green")
            st.write("**Detected:** " + (r.detected_counties or "none"))
            st.write(f"**Dates:** {r.dates_text}  \n**Hosts:** {r.hosts_text}")

        # scores over the rows that have been reviewed
        done = edited[edited.name_ok != ""]
        st.markdown(f"#### Scores ({len(done)} of {len(edited)} species reviewed)")
        if len(done):
            det = pd.to_numeric(done.n_detected, errors="coerce").fillna(0)
            extra = done.extra_counties.map(lambda s: len(split_names(s)))
            missed = done.missed_counties.map(lambda s: len(split_names(s)))
            tp = (det - extra).clip(lower=0)
            prec = tp.sum() / det.sum() if det.sum() else float("nan")
            rec = tp.sum() / (tp.sum() + missed.sum()) if (tp.sum() + missed.sum()) else float("nan")
            share = lambda col: (done[col] == "Y").sum() / max((done[col] != "").sum(), 1)
            c = st.columns(5)
            c[0].metric("Names correct", f"{share('name_ok'):.0%}")
            c[1].metric("County precision", f"{prec:.0%}", help="Detected counties that are truly hatched")
            c[2].metric("County recall", f"{rec:.0%}", help="Hatched counties that were detected")
            c[3].metric("Dates correct", f"{share('dates_ok'):.0%}")
            c[4].metric("Hosts correct", f"{share('hosts_ok'):.0%}")

# 7 Export --------------------------------------------------------------------
with tabs[7]:
    st.subheader("Export for GBIF and the Kansas Symbiota portal")
    st.info("Before publishing: use the verified names (step 5), and agree on licence, authorship and "
            "citation with the data owner.")
    a, b = st.columns(2)
    with a:
        st.markdown("**GBIF checklist archive (Darwin Core Archive)**  \nTaxa, county distribution "
                    "and descriptions, ready to load into a GBIF IPT.")
        if need("weevil_factsheets.csv", "species_county_long.csv") and st.button("Build archive", key="run7a"):
            run_script("make_dwca.py", st.session_state.out)
        z = out_file("dwca_salsbury2000.zip")
        if z.exists():
            st.download_button("Download dwca_salsbury2000.zip", z.read_bytes(), z.name, "application/zip")
            tx = out_file("dwca_salsbury2000/taxon.txt")
            if tx.exists():
                st.dataframe(pd.read_csv(tx, sep="\t", dtype=str).head(20), hide_index=True)
    with b:
        st.markdown("**Symbiota upload files**  \nA checklist batch file, and one literature record per "
                    "species × county georeferenced to the county centroid.")
        ok = out_file("weevil_factsheets.csv").exists() and out_file("species_county_long.csv").exists()
        if not shp_ok:
            st.caption("Needs the county shapefile (sidebar).")
        if st.button("Build Symbiota files", disabled=not (ok and shp_ok), key="run7b"):
            run_script("make_symbiota.py", st.session_state.out, st.session_state.shp)
        for f in ("symbiota_checklist_batch.csv", "symbiota_occurrences_salsbury2000.csv"):
            p = out_file(f)
            if p.exists():
                st.download_button(f"Download {f}", p.read_bytes(), f, "text/csv", key="dl_" + f)

    st.divider()
    csvs = sorted(Path(st.session_state.out).glob("*.csv"))
    if csvs:
        import io
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in csvs:
                zf.write(p, p.name)
        st.download_button(f"Download all {len(csvs)} tables as one .zip", buf.getvalue(),
                           "weevils_of_kansas_tables.zip", "application/zip")

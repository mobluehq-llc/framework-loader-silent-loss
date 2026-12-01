#!/usr/bin/env python3
"""CH PLAN stage 0 (file-level prevalence), OHR-Bench subset. PYTHONPATH must include the pinned loader packages (~/bm-dl/ch_pkgs).
Usage: ch_stage0.py --data DIR(ohrbench: OHR-Bench_v2.parquet + pdfs/) --out DIR [--workers 6] [--limit N] | --selftest DIR
For every PDF and loader (AG's naive idioms: pypdf, pypdf2, pdfminer_pages, pdfminer_high, pdfplumber, pypdfium2; pymupdf NOT used: AGPL) the per-page text is compared with OHR-Bench's
human-verified gt_text for that page. Page loss = word recall < 0.8, or numeric-token recall < 0.9 on pages with >= 5 numeric tokens, or loader page count != gt page count.
File loses content under a loader if any page loses content. P1: >= 5% of files lose content under one or more loaders, Clopper-Pearson lower limit > 2%."""
import argparse, collections, json, os, re, signal, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from multiprocessing import Pool
LOADERS = ["pypdf", "pypdf2", "pdfminer_pages", "pdfminer_high", "pdfplumber", "pypdfium2"]
WORD = re.compile(r"[a-z]{3,}"); NUM = re.compile(r"\d+(?:[.,]\d+)*")
def clean_gt(s):
    s = s[:200000]; s = re.sub(r"\\[a-zA-Z]+", " ", s); return re.sub(r"[\$\{\}\^_&\\|#*]", " ", s)
def toks(s): s = s.lower(); return collections.Counter(WORD.findall(s)), collections.Counter(x.replace(",", "") for x in NUM.findall(s))
def recall(gt, out):
    n = sum(gt.values()); return None if n == 0 else sum(min(c, out.get(t, 0)) for t, c in gt.items()) / n
def load(lid, p):
    if lid == "pypdf": import pypdf; return [pg.extract_text() or "" for pg in pypdf.PdfReader(p).pages]
    if lid == "pypdf2": import PyPDF2; return [pg.extract_text() or "" for pg in PyPDF2.PdfReader(p).pages]
    if lid == "pdfminer_pages":
        from pdfminer.high_level import extract_pages; from pdfminer.layout import LTTextContainer
        return ["\n".join(e.get_text() for e in pg if isinstance(e, LTTextContainer)) for pg in extract_pages(p)]
    if lid == "pdfminer_high":
        from pdfminer.high_level import extract_text; parts = extract_text(p).split("\f")
        return parts[:-1] if parts and parts[-1] == "" else parts
    if lid == "pdfplumber":
        import pdfplumber
        with pdfplumber.open(p) as pdf: return [(pg.extract_text() or "") for pg in pdf.pages]
    if lid == "pypdfium2":
        import pypdfium2 as pdfium; d = pdfium.PdfDocument(p); r = [d[i].get_textpage().get_text_range() for i in range(len(d))]; d.close(); return r
    raise KeyError(lid)
class TO(Exception): pass
def _alarm(*a): raise TO()
def work(job):
    doc, pdf, gts = job; res = []; signal.signal(signal.SIGALRM, _alarm)
    gtk = {pi: (toks(clean_gt(t))) for pi, t in gts}
    for lid in LOADERS:
        signal.alarm(180)
        try: pages = load(lid, pdf); err = None
        except TO: pages = None; err = "timeout"
        except Exception as e: pages = None; err = type(e).__name__
        finally: signal.alarm(0)
        pages_lost = 0; detail = []
        for pi, _ in gts:
            gw, gn = gtk[pi]
            if pages is None or pi >= len(pages): lost, wr, nr = True, None, None
            else:
                ow, on = toks(pages[pi]); wr = recall(gw, ow); nr = recall(gn, on) if sum(gn.values()) >= 5 else None
                lost = (wr is not None and wr < 0.8) or (nr is not None and nr < 0.9)
                if sum(gw.values()) < 5 and sum(gn.values()) < 5: lost = False      # nothing measurable on the page
            pages_lost += int(lost); detail.append((pi, lost, wr, nr))
        res.append({"doc": doc, "loader": lid, "error": err, "n_pages_gt": len(gts), "n_pages_out": None if pages is None else len(pages),
                    "page_count_mismatch": pages is not None and len(pages) != len(gts), "pages_lost": pages_lost, "file_loses": bool(pages_lost > 0 or pages is None), "pages": detail})
    return res
def cp(k, n, a=0.05):
    from math import comb
    # Clopper-Pearson by bisection on the binomial tail (no scipy needed)
    def tail_ge(p): return sum(comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1))
    def tail_le(p): return sum(comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(0, k + 1))
    lo = 0.0
    if k > 0:
        a_, b_ = 0.0, 1.0
        for _ in range(60):
            m = (a_ + b_) / 2
            if tail_ge(m) < a / 2: a_ = m
            else: b_ = m
        lo = (a_ + b_) / 2
    hi = 1.0
    if k < n:
        a_, b_ = 0.0, 1.0
        for _ in range(60):
            m = (a_ + b_) / 2
            if tail_le(m) > a / 2: a_ = m
            else: b_ = m
        hi = (a_ + b_) / 2
    return lo, hi
def summarize(rows):
    by = collections.defaultdict(dict); wrm = collections.defaultdict(dict)
    for r in rows:
        by[r["doc"]][r["loader"]] = r["file_loses"]; w = [p[2] for p in r["pages"] if p[2] is not None]; wrm[r["doc"]][r["loader"]] = (sum(w) / len(w)) if w else 0.0
    image_only = {d for d in by if max(wrm[d].values()) < 0.05}          # no text layer for ANY loader: scanned/handwritten; reported apart, excluded from P1
    out = {"files_all": len(by), "files_image_only_excluded": len(image_only), "files_text_layer": len(by) - len(image_only), "per_loader": {}, "per_loader_all_files": {}, "per_domain_any_loader_text_layer": {}}
    tl = {d: v for d, v in by.items() if d not in image_only}
    for lid in LOADERS:
        for key, pool in (("per_loader", tl), ("per_loader_all_files", by)):
            k = sum(1 for d in pool.values() if d.get(lid)); n = len(pool); lo, hi = cp(k, n) if n else (None, None); out[key][lid] = {"files_losing": k, "n": n, "share": (k / n if n else None), "cp95": [lo, hi]}
    anyl = {d: any(v.values()) for d, v in tl.items()}; alll = {d: all(v.values()) for d, v in tl.items()}
    k = sum(anyl.values()); n = len(tl); out["any_loader_text_layer"] = {"files_losing": k, "n": n, "share": (k / n if n else None), "cp95": list(cp(k, n)) if n else None}
    out["all_loaders_text_layer"] = {"files_losing": sum(alll.values()), "n": n}
    dom = collections.defaultdict(lambda: [0, 0])
    for d, v in anyl.items(): dom[d.split("/")[0]][0] += int(v); dom[d.split("/")[0]][1] += 1
    out["per_domain_any_loader_text_layer"] = {k: {"losing": a, "n": b} for k, (a, b) in dom.items()}
    out["P1"] = bool(n and any(v["share"] >= 0.05 and v["cp95"][0] > 0.02 for v in out["per_loader"].values()))
    out["verdict"] = "P1 MET on text-layer files (>=5% lose content under one or more default loaders; lower 95% limit > 2%)" if out["P1"] else "P1 NOT MET on text-layer files"
    out["note"] = "OHR-Bench subset only (CC-BY-4.0); FinanceBench (CC-BY-NC) and the 2,000 filings PDFs are NOT in this run. Page loss is defined against OHR gt_text, not against benchmark questions (QA file not available). Image-only files (every loader recalls <5% of words) are reported apart."
    return out
def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--workers", type=int, default=6); ap.add_argument("--limit", type=int, default=0); ap.add_argument("--selftest"); a = ap.parse_args()
    if a.selftest:   # harness controls with synthetic gt/outputs: a known-dropped page must be flagged, a perfect page must not
        os.makedirs(a.selftest, exist_ok=True); gt = "Revenue was 1,234 in 2020 and 5,678 in 2021 for the northern region of the company " * 3
        gw, gn = toks(clean_gt(gt)); r_ok = recall(gw, toks(gt)[0]); r_drop = recall(gw, toks("")[0]); r_num = recall(gn, toks(gt.replace("1,234", "").replace("5,678", ""))[1])
        ok = r_ok == 1.0 and r_drop == 0.0 and r_num < 0.9 and cp(0, 100)[1] < 0.05 and 0.04 < cp(5, 100)[0] + 0.04 < 0.2
        print("SELFTEST", "PASS" if ok else "FAIL", r_ok, r_drop, r_num, cp(5, 100)); sys.exit(0 if ok else 1)
    import pyarrow.parquet as pq
    t = pq.read_table(os.path.join(a.data, "OHR-Bench_v2.parquet"), columns=["doc_name", "page_idx", "gt_text"]).to_pylist(); docs = collections.defaultdict(list)
    for r in t: docs[r["doc_name"]].append((int(r["page_idx"]), r["gt_text"]))
    jobs = [(d, os.path.join(a.data, "pdfs", d + ".pdf"), sorted(v)) for d, v in sorted(docs.items()) if os.path.exists(os.path.join(a.data, "pdfs", d + ".pdf"))]
    if a.limit: jobs = jobs[:: max(1, len(jobs) // a.limit)][: a.limit]
    os.makedirs(a.out, exist_ok=True); rows = []; t0 = time.time()
    with Pool(a.workers) as p, open(os.path.join(a.out, "ch0_rows.jsonl"), "w") as f:
        for res in p.imap_unordered(work, jobs):
            for r in res: f.write(json.dumps(r) + "\n"); rows.append(r)
    s = summarize(rows); s["secs"] = time.time() - t0; json.dump(s, open(os.path.join(a.out, "ch0_summary.json"), "w"), indent=1); print(json.dumps(s, indent=1))
if __name__ == "__main__": main()

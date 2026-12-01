#!/usr/bin/env python3
"""CH0t: table BINDING loss. Stage 0b's rule is a bag of tokens over the whole document; it cannot see a table whose cells all survive but whose rows no longer
read as rows (column-major linearisation, cells scattered). This measures, for OHR-Bench table questions whose evidence SURVIVES the bag-of-tokens rule, whether each
evidence row's label and numbers still sit together in the loader's ordered token stream.  Pre-registered in PLAN_CH0T.md. INTERNAL. CPU only.
Frozen: ch_stage0.py (6b688e22...), ch_stage0b.py (b16c9b5a...) imported for the loaders, tokeniser and the bag rule.
Row rule: evidence_context rows are the elements of a list literal, or the string itself; a row is split on '&'; label = word tokens of cells without a digit; numbers = numeric
tokens of cells with a digit; a row is BINDABLE iff it has >= 1 label word and >= 1 number. A row is INTACT in a token stream iff one window of at most 2*m+10 consecutive
tokens (m = distinct tokens of the row, at most 25) contains at least ceil(0.8*m) of them. Question: ELIGIBLE iff scorable, source table, evidence has '&', text-layer file, the bag
rule keeps it under that loader (re-derived here), >= 1 bindable row, and every bindable row is intact in gt_text's own token stream (else binding-unscorable, counted apart). BINDING LOST iff eligible and some bindable row is not intact.
Usage: ch0t.py --data DIR --qa QAS --rows CH0_ROWS --out DIR [--workers 2] [--limit N] | --selftest [--tmp DIR]      PYTHONPATH must include ~/bm-dl/ch_pkgs"""
import argparse, ast, collections, hashlib, io, json, os, re, signal, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
FROZEN = {"ch_stage0.py": "6b688e2240418fad3c0629dc94a248eba2cb44cf0aede59e2dc9be120c6a8f60", "ch_stage0b.py": "b16c9b5a7fbedf30e685013f5bcb3421bf06142c306ed234fb56317b3d779130"}
for _f, _h in FROZEN.items():
    if hashlib.sha256(open(os.path.join(HERE, _f), "rb").read()).hexdigest() != _h:
        print("VERDICT=HARNESS\nREASON=frozen module %s has the wrong sha256" % _f); sys.exit(2)
import ch_stage0 as S0, ch_stage0b as S0B
from multiprocessing import Pool
LOADERS = S0.LOADERS; ARMS = ["gt_as_loader"] + LOADERS
SEQ = re.compile(r"[a-z]{3,}|\d+(?:[.,]\d+)*")
H0T_MAX = 0.10          # at most 10% of questions with bindable rows may fail the row rule on gt_text itself (they are then counted apart as binding-unscorable); more means the row rule is broken
MIN_FILES = 40


def stream(text): return [t.replace(",", "") for t in SEQ.findall(text.lower())]

def rows_of(ev):
    """evidence_context -> list of row strings (only row-structured evidence, i.e. containing '&')."""
    if isinstance(ev, list): rs = [str(x) for x in ev]
    else:
        s = str(ev)
        if s.lstrip().startswith("["):
            try:
                v = ast.literal_eval(s); rs = [str(x) for x in v] if isinstance(v, (list, tuple)) else [s]
            except Exception: rs = [s]
        else: rs = [s]
    out = []
    for r in rs:
        for part in re.split(r"\n|\\+(?=\s|$)|\\hline", r):      # row separators: newline, LaTeX backslash runs before whitespace, hline
            if "&" in part: out.append(part)
    return out

def unjson(s):
    """qas_v2.json holds LaTeX with single backslashes that JSON read as escapes ('\\text' -> TAB+'ext', '\\beta' -> BACKSPACE+'eta', '\\frac' -> FORMFEED+'rac'). Put the backslash back so clean_gt removes the command as it does in gt_text."""
    return s.replace("\t", "\\t").replace("\x08", "\\b").replace("\f", "\\f").replace("\r", "\\r").replace("\x0b", "\\v")

def row_tokens(row):
    lab, num = [], []
    for cell in row.split("&"):
        c = S0.clean_gt(unjson(cell)).lower()
        if re.search(r"\d", c): num += [t.replace(",", "") for t in re.findall(r"\d+(?:[.,]\d+)*", c)]
        else: lab += re.findall(r"[a-z]{3,}", c)
    return lab, num

LATEX_WORDS = {"tabular", "begin", "end", "hline", "tabularx", "multicolumn", "multirow", "textbf", "cline", "arraybackslash", "centering"}
MAX_ROW_TOKENS = 25      # rows with more distinct tokens are prose cells, not row-structured: not bindable (counted apart)

def bindable_rows(ev):
    out = []
    for r in rows_of(ev):
        lab, num = row_tokens(r); lab = [w for w in lab if w not in LATEX_WORDS]
        t = sorted(set(lab + num))
        if lab and num and len(t) <= MAX_ROW_TOKENS: out.append(t)
    return out

def intact(row_set, pos):
    """pos: token -> sorted positions in the stream. True iff some window of at most 2m+10 consecutive tokens holds at least ceil(0.8*m) of the m distinct row tokens
    (0.8 is stage 0b's own word-recall tolerance; it stops one missing word from turning an intact row into a lost one)."""
    m = len(row_set); span = 2 * m + 10; need = -(-8 * m // 10)
    occ = sorted((p, i) for i, t in enumerate(row_set) for p in pos.get(t, ()))
    if len({i for _, i in occ}) < need: return False
    cnt = collections.Counter(); have = 0; l = 0
    for r_ in range(len(occ)):
        cnt[occ[r_][1]] += 1
        if cnt[occ[r_][1]] == 1: have += 1
        while occ[r_][0] - occ[l][0] + 1 > span:
            cnt[occ[l][1]] -= 1
            if cnt[occ[l][1]] == 0: have -= 1
            l += 1
        if have >= need: return True
    return False


def positions(seq):
    d = collections.defaultdict(list)
    for i, t in enumerate(seq): d[t].append(i)
    return d


def lean_pdfplumber(p, B=40):
    """Same calls as the frozen pdfplumber loader, 40 pages per open (the frozen form holds about 2.5 MB per page; this host has about 3 GB free). Output asserted equal to S0.load('pdfplumber')."""
    import pdfplumber
    from pdfminer.pdfpage import PDFPage
    with open(p, "rb") as fh: n = sum(1 for _ in PDFPage.get_pages(fh))
    out = []
    for s0 in range(0, n, B):
        with pdfplumber.open(p, pages=list(range(s0 + 1, min(n, s0 + B) + 1))) as pdf:
            for pg in pdf.pages: out.append(pg.extract_text() or "")
    return out

def load_any(lid, pdf): return lean_pdfplumber(pdf) if lid == "pdfplumber" else S0.load(lid, pdf)

def lean_equals_frozen(pdf): return lean_pdfplumber(pdf) == S0.load("pdfplumber", pdf)


class TO(Exception): pass
def _alarm(*a): raise TO()

def work(job):
    doc, pdf, gt_text, qs = job; signal.signal(signal.SIGALRM, _alarm)
    gtc = S0.clean_gt(gt_text); gt_bag = S0.toks(gtc); streams = {"gt_as_loader": stream(gtc)}; bagsd = {"gt_as_loader": gt_bag}
    for lid in LOADERS:
        signal.alarm(180)
        try: txt = "\n".join(load_any(lid, pdf)); streams[lid] = stream(txt); bagsd[lid] = S0.toks(txt)
        except BaseException: streams[lid] = None; bagsd[lid] = None
        finally: signal.alarm(0)
    posd = {l: (positions(s) if s is not None else None) for l, s in streams.items()}; rows = []
    for q in qs:
        if str(S0B.field(q, "evidence_source")).lower() != "table": continue
        evr = S0B.field(q, "evidence_context", "evidence"); br = bindable_rows(evr)
        ev = S0.toks(S0.clean_gt(str(evr)))
        if S0B.passes(ev, gt_bag) is not True: continue            # unscorable (as stage 0b)
        gt_ok = len(br) > 0 and all(intact(x, posd["gt_as_loader"]) for x in br)        # binding-scorable: the row rule must hold on gt_text itself (else counted apart, as stage 0b does for the bag rule)
        r = {"doc": doc, "id": S0B.field(q, "ID", "id"), "n_bindable_rows": len(br), "gt_binding_ok": gt_ok, "bag_kept": {}, "binding_lost": {}}
        for lid in ARMS:
            if bagsd[lid] is None: r["bag_kept"][lid] = None; r["binding_lost"][lid] = None; continue
            kept = S0B.passes(ev, bagsd[lid]) is True; r["bag_kept"][lid] = kept
            r["binding_lost"][lid] = (kept and gt_ok and not all(intact(x, posd[lid]) for x in br))
        rows.append(r)
    return rows


def summarize(rows, image_only):
    prim = [r for r in rows if r["doc"] not in image_only]; out = {"table_scorable_questions_text_layer": len(prim), "per_loader": {}}
    for lid in ARMS:
        el = [r for r in prim if r["bag_kept"][lid] and r["gt_binding_ok"]]; unm = sum(1 for r in prim if r["bag_kept"][lid] is None)
        fl = {}
        for r in el: fl[r["doc"]] = fl.get(r["doc"], False) or bool(r["binding_lost"][lid])
        k, n = sum(fl.values()), len(fl); lo, hi = S0B.cp(k, n) if n else (None, None)
        kq = sum(1 for r in el if r["binding_lost"][lid]); bag_lost = sum(1 for r in prim if r["bag_kept"][lid] is False)
        out["per_loader"][lid] = {"eligible_questions": len(el), "binding_lost_questions": kq, "share_questions": (kq / len(el) if el else None), "files_eligible": n, "files_binding_lost": k,
                                  "share_files": (k / n if n else None), "cp95_files": [lo, hi], "bag_lost_questions_for_context": bag_lost, "unmeasured_questions": unm,
                                  "added_loss_points_of_table_questions": (100.0 * kq / len(prim) if prim else None)}
    withrows = [r for r in prim if r["n_bindable_rows"] > 0]; unscor = sum(1 for r in withrows if not r["gt_binding_ok"])
    out["questions_with_bindable_rows"] = len(withrows); out["questions_binding_unscorable_on_gt"] = unscor; out["share_binding_unscorable"] = (unscor / len(withrows) if withrows else None)
    out["H0t"] = bool(withrows and unscor / len(withrows) <= H0T_MAX)
    nf = min((v["files_eligible"] for l, v in out["per_loader"].items() if l != "gt_as_loader"), default=0)
    meets = [l for l in LOADERS if out["per_loader"][l]["share_files"] is not None and out["per_loader"][l]["share_files"] >= 0.05 and out["per_loader"][l]["cp95_files"][0] > 0.02]
    if not out["H0t"]: v, why = "HARNESS", "H0t failed: more than 10% of questions with bindable rows fail the row rule on gt_text itself (row rule broken)"
    elif nf < MIN_FILES: v, why = "HARNESS", "fewer than %d eligible files for some loader" % MIN_FILES
    elif meets: v, why = "MET", "binding loss on bag-surviving table evidence in >= 5% of files (lower limit > 2%) for: " + ",".join(meets)
    else: v, why = "NOT MET", "no loader reaches the bar; the bag-of-tokens table figure is not materially under-counted by row binding"
    out.update({"verdict": v, "reason": why, "loaders_meeting_bar": meets}); return out


# ------------------------------------------------------------------ planted controls
def make_pdf(path, items):
    """items: list of (x, y, text) drawn in the given order (stream order = list order)."""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"]
    c = "".join("BT /F1 9 Tf %d %d Td (%s) Tj ET\n" % (x, y, t) for x, y, t in items); objs.append(b"<< /Length %d >>\nstream\n" % len(c) + c.encode() + b"\nendstream"); objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = io.BytesIO(); out.write(b"%PDF-1.4\n"); offs = []
    for i, o in enumerate(objs, 1): offs.append(out.tell()); out.write(b"%d 0 obj\n" % i + o + b"\nendobj\n")
    x = out.tell(); out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for o in offs: out.write(b"%010d 00000 n \n" % o)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)); open(path, "wb").write(out.getvalue())

WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet", "kilo", "lima", "mike", "november", "oscar", "papa"]

def planted_table(nrows=14, ncols=5):
    labels = ["%s revenue" % WORDS[i] for i in range(nrows)]; nums = [[str(1000 + 37 * i + 11 * j) + ".5" for j in range(ncols)] for i in range(nrows)]
    ev_rows = [labels[i] + " & " + " & ".join(nums[i]) for i in range(nrows)]
    return labels, nums, ev_rows

def selftest(tmp):
    os.makedirs(tmp, exist_ok=True); ok = True
    labels, nums, ev_rows = planted_table(); ev = str(ev_rows)
    br = bindable_rows(ev); ok &= len(br) == len(ev_rows)
    row_major = " ".join(labels[i] + " " + " ".join(nums[i]) for i in range(len(labels)))
    col_major = " ".join(labels) + " " + " ".join(" ".join(nums[i][j] for i in range(len(labels))) for j in range(len(nums[0])))
    bag_ok = S0B.passes(S0.toks(S0.clean_gt(ev)), S0.toks(row_major)) is True and S0B.passes(S0.toks(S0.clean_gt(ev)), S0.toks(col_major)) is True      # BOTH pass the bag rule: this is the blind spot
    rm = positions(stream(row_major)); cm = positions(stream(col_major))
    yes = all(intact(x, rm) for x in br); no = not any(intact(x, cm) for x in br)
    # a row whose label is 60 tokens away from its numbers is not intact; a row in a stream with a missing number is not intact
    far = " ".join(["filler"] * 0) ; far_stream = stream(labels[0] + " " + " ".join(["tokenx"] * 0) + " " + " ".join("zzz" for _ in range(60)) + " " + " ".join(nums[0]))
    farok = not intact(br[0], positions(far_stream)) and not intact(br[0], positions(stream(labels[0] + " " + " ".join(nums[0][:-3]))))
    ok = bool(ok and bag_ok and yes and no and farok)
    msg = ["synthetic: bag rule passes both linearisations %s; row-major rows intact %s; column-major rows not intact %s; far rows and rows missing 3 of 7 tokens not intact %s" % (bag_ok, yes, no, farok)]
    # planted PDF: all labels emitted first (stream order), then the number columns, drawn at their true row positions; a stream-order loader loses binding, every loader keeps the bag
    items = [(40, 700 - 18 * i, labels[i]) for i in range(len(labels))] + [(200 + 70 * j, 700 - 18 * i, nums[i][j]) for j in range(len(nums[0])) for i in range(len(labels))]
    pdf = os.path.join(tmp, "planted_table.pdf"); make_pdf(pdf, items)
    gt_text = "\n".join(ev_rows); q = {"doc_name": "planted", "ID": "p1", "evidence_source": "table", "evidence_context": ev, "answers": "1000.5"}
    r = work(("planted", pdf, gt_text, [q]))[0]
    msg.append("planted PDF (labels first, number columns after, true 2-D positions): bag kept %s; binding lost %s" % ({l: r["bag_kept"][l] for l in LOADERS}, {l: r["binding_lost"][l] for l in LOADERS}))
    kept = [l for l in LOADERS if r["bag_kept"][l]]
    pdf_pos = len(kept) >= 4 and any(r["binding_lost"][l] for l in kept) and not any(r["binding_lost"][l] for l in LOADERS if not r["bag_kept"][l])        # YES on a real loader: bag kept, binding lost (a loader whose bag fails is not eligible)
    items2 = [(40, 700 - 18 * i, labels[i] + "   " + "   ".join(nums[i])) for i in range(len(labels))]
    pdf2 = os.path.join(tmp, "planted_rowwise.pdf"); make_pdf(pdf2, items2)
    r2 = work(("planted", pdf2, gt_text, [q]))[0]
    kept2 = [l for l in LOADERS if r2["bag_kept"][l]]
    pdf_neg = len(kept2) >= 4 and not any(r2["binding_lost"][l] for l in LOADERS) and not r2["binding_lost"]["gt_as_loader"]                    # and NO on an intact table
    msg.append("planted row-wise PDF: bag kept %s; binding lost %s" % ({l: r2["bag_kept"][l] for l in LOADERS}, {l: r2["binding_lost"][l] for l in LOADERS}))
    ok = bool(ok and pdf_pos and pdf_neg and not r["binding_lost"]["gt_as_loader"] and lean_pdfplumber(pdf) == S0.load("pdfplumber", pdf))
    print("; ".join(msg)); print("SELFTEST CH0T", "PASS" if ok else "FAIL"); return ok


def main():
    ap = argparse.ArgumentParser(); [ap.add_argument("--" + k) for k in ("data", "qa", "rows", "out", "tmp")]
    ap.add_argument("--workers", type=int, default=2); ap.add_argument("--limit", type=int, default=0); ap.add_argument("--selftest", action="store_true"); a = ap.parse_args()
    if a.selftest:
        ok = selftest(a.tmp or os.path.join(HERE, "selftest_tmp")); print("FINISHED"); sys.exit(0 if ok else 2)
    def harness(msg):
        os.makedirs(a.out, exist_ok=True); open(os.path.join(a.out, "verdict.txt"), "w").write("VERDICT=HARNESS\nREASON=%s\n" % msg); print("VERDICT=HARNESS\nREASON=" + msg); print("FINISHED"); sys.exit(2)
    for k in ("data", "qa", "rows", "out"):
        if not getattr(a, k): harness("missing --" + k)
    if not selftest(os.path.join(a.out, "selftest_tmp")): harness("selftest failed")
    import pyarrow.parquet as pq
    qa = json.load(open(a.qa)); byq = collections.defaultdict(list)
    for q in qa:
        if str(S0B.field(q, "evidence_source")).lower() == "table" and "&" in str(S0B.field(q, "evidence_context", "evidence")): byq[str(S0B.field(q, "doc_name", "doc"))].append(q)
    t = pq.read_table(os.path.join(a.data, "OHR-Bench_v2.parquet"), columns=["doc_name", "page_idx", "gt_text"]).to_pylist(); docs = collections.defaultdict(list)
    for r in t: docs[r["doc_name"]].append((int(r["page_idx"]), r["gt_text"]))
    wrm = collections.defaultdict(dict)
    for ln in open(a.rows):
        r = json.loads(ln); w = [p[2] for p in r["pages"] if p[2] is not None]; wrm[r["doc"]][r["loader"]] = (sum(w) / len(w)) if w else 0.0
    image_only = {d for d in wrm if max(wrm[d].values()) < 0.05}
    jobs = [(d, os.path.join(a.data, "pdfs", d + ".pdf"), "\n".join(x for _, x in sorted(docs[d])), byq[d]) for d in sorted(byq) if d in docs and d not in image_only and os.path.exists(os.path.join(a.data, "pdfs", d + ".pdf"))]
    if a.limit: jobs = jobs[:: max(1, len(jobs) // a.limit)][: a.limit]
    os.makedirs(a.out, exist_ok=True); rows = []; t0 = time.time()
    small = sorted(jobs, key=lambda j: os.path.getsize(j[1]))[:2]          # gate (child process): lean pdfplumber == frozen pdfplumber on the two smallest real files
    with Pool(1, maxtasksperchild=1) as gp:
        for j, same in zip(small, gp.map(lean_equals_frozen, [x[1] for x in small])):
            if not same: harness("lean pdfplumber differs from the frozen loader on " + j[0])
    with Pool(a.workers, maxtasksperchild=4) as p, open(os.path.join(a.out, "ch0t_rows.jsonl"), "w") as f:
        for res in p.imap_unordered(work, jobs):
            for r in res: f.write(json.dumps(r) + "\n"); rows.append(r)
    s = summarize(rows, image_only); s.update({"qa_sha256": hashlib.sha256(open(a.qa, "rb").read()).hexdigest(), "docs_run": len(jobs), "limit": a.limit, "secs": time.time() - t0})
    json.dump(s, open(os.path.join(a.out, "ch0t_summary.json"), "w"), indent=1); smoke = bool(a.limit)
    open(os.path.join(a.out, "verdict.txt"), "w").write("VERDICT=%s%s\nREASON=%s\n" % (s["verdict"], "_SMOKE_UNJUDGED" if smoke else "", s["reason"]))
    print(json.dumps(s, indent=1)); print("VERDICT=%s%s" % (s["verdict"], "_SMOKE_UNJUDGED" if smoke else "")); print("FINISHED")
    sys.exit(2 if s["verdict"] == "HARNESS" and not smoke else 0)

if __name__ == "__main__": main()

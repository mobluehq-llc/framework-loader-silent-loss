#!/usr/bin/env python3
"""CH stage-1 pilots: the ONE shared frozen design (sample, chunking, BM25, arms, evidence test, bootstrap).
Imported by ch1r.py (retrieval pilot CH1r) and ch1p.py (answer pilot CH1p). Pure python + stdlib; imports the FROZEN
stage-0 module ch_stage0.py (hash-checked) for the tokeniser. See PLAN_STAGE1_PILOT.md."""
import collections, hashlib, heapq, json, math, os, random, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
S0_SHA = "6b688e2240418fad3c0629dc94a248eba2cb44cf0aede59e2dc9be120c6a8f60"
QA_SHA = "2446db28741fa9f392067ee7aae7f3b05e0d85c584069a50ddd5b1b5bc783f58"
PARQUET_SHA = "e7a1a8ac1f72c84a2fcdc0faf3af09190654c41a1dd33a8e3cf52393e4b53c82"
SEED = 20261126
N_SAMPLE, N_LOST = 300, 150
CHUNK, OVERLAP, TOPK = 1000, 200, 5
PRIMARY = ("text", "table")
MIN_LOST = 60            # fewer lost-evidence questions than this cannot carry the R1/R2 bars: HARNESS
BOOT_B = 10000
K1, BB = 1.5, 0.75


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def import_s0():
    p = os.path.join(HERE, "ch_stage0.py")
    got = sha256_file(p)
    if got != S0_SHA: raise SystemExit("HARNESS: ch_stage0.py hash MISMATCH want %s got %s" % (S0_SHA, got))
    import ch_stage0
    return ch_stage0


S0 = import_s0()
WORDR, NUMR = S0.WORD, S0.NUM


def bm_tokens(s):
    s = s.lower()
    return WORDR.findall(s) + [x.replace(",", "") for x in NUMR.findall(s)]


def kt(text, kind):
    """(word Counter, number Counter); kind 'gt' = markdown/latex ground-truth text (cleaned as stage 0 did), 'raw' = loader text."""
    return S0.toks(S0.clean_gt(text) if kind == "gt" else text)


def evtext(q):
    e = q.get("evidence_context", "")
    return " ".join(map(str, e)) if isinstance(e, list) else str(e)


def pages_of(q):
    p = q.get("evidence_page_no")
    return sorted(int(x) for x in (p if isinstance(p, list) else [p])) if p is not None else []


def passes(ev, doc):
    """Stage-0b rule: word recall >= 0.8 (>= 5 evidence words) and numeric recall == 1.0 (>= 1 number). None = nothing measurable."""
    ew, en = ev; nw, nn = sum(ew.values()), sum(en.values())
    if nw < 5 and nn < 1: return None
    ok = True
    if nw >= 5: ok = ok and S0.recall(ew, doc[0]) >= 0.8
    if nn >= 1: ok = ok and S0.recall(en, doc[1]) >= 1.0
    return ok


def chunks(text):
    """Fixed 1,000-character chunks, 200 overlap (step 800), per document."""
    out, i, n = [], 0, len(text)
    if n == 0: return out
    while True:
        c = text[i:i + CHUNK]
        if c.strip(): out.append(c)
        if i + CHUNK >= n: break
        i += CHUNK - OVERLAP
    return out


class BM25:
    """Pure-python BM25 (k1=1.5, b=0.75) over a list of chunk texts of one kind. Extras (repair/sham chunks) are scored
    with THIS index's idf and avgdl so an arm differs from D only by the added chunks."""
    def __init__(self, texts, kind):
        from array import array
        self.texts, self.kind, self.post = texts, kind, {}
        self.dl = array("I"); self.N = len(texts)
        for cid, t in enumerate(texts):
            toks = bm_tokens(S0.clean_gt(t) if kind == "gt" else t); self.dl.append(len(toks))
            for term, tf in collections.Counter(toks).items():
                p = self.post.get(term)
                if p is None: p = self.post[term] = (array("I"), array("H"))
                p[0].append(cid); p[1].append(min(tf, 65535))
        self.avgdl = (sum(self.dl) / self.N) if self.N else 1.0

    def idf(self, df): return math.log(1 + (self.N - df + 0.5) / (df + 0.5))

    def rank(self, qterms, extras=(), k=TOPK):
        """extras: list of (text, kind). Returns [(src, idx, score)] best first, src 'b' base chunk or 'x' extra. Ties: lower order first."""
        sc = {}
        for t in qterms:
            p = self.post.get(t)
            if not p: continue
            idf = self.idf(len(p[0]))
            for cid, tf in zip(p[0], p[1]):
                sc[cid] = sc.get(cid, 0.0) + idf * tf * (K1 + 1) / (tf + K1 * (1 - BB + BB * self.dl[cid] / self.avgdl))
        cand = [(-s, cid, "b", cid) for cid, s in sc.items()]
        for j, (t, kd) in enumerate(extras):
            toks = bm_tokens(S0.clean_gt(t) if kd == "gt" else t); c = collections.Counter(toks); dl = len(toks); s = 0.0
            for term in qterms:
                tf = c.get(term, 0)
                if tf:
                    p = self.post.get(term); idf = self.idf(len(p[0]) if p else 0)
                    s += idf * tf * (K1 + 1) / (tf + K1 * (1 - BB + BB * dl / self.avgdl))
            if s > 0: cand.append((-s, self.N + j, "x", j))
        return [(src, idx, -ns) for ns, _o, src, idx in heapq.nsmallest(k, cand)]


def text_kind(index, extras, r):
    src, idx, _ = r
    return (index.texts[idx], index.kind) if src == "b" else extras[idx]


def evidence_in(ev, tk):
    """True iff the concatenated chunks (list of (text, kind)) satisfy the registered rule for evidence token pair ev."""
    ow, on = collections.Counter(), collections.Counter()
    for t, k in tk:
        w, n = kt(t, k); ow.update(w); on.update(n)
    return passes(ev, (ow, on)) is True


def overlap_best(ev, doc_texts):
    """Index of the doc chunk with the highest token overlap with the evidence (ties: lowest index). None if no chunks."""
    ew, en = ev; tot = sum(ew.values()) + sum(en.values()); best, bi = -1.0, None
    for i, t in enumerate(doc_texts):
        w, n = S0.toks(t)
        s = (sum(min(c, w.get(x, 0)) for x, c in ew.items()) + sum(min(c, n.get(x, 0)) for x, c in en.items())) / tot if tot else 0.0
        if s > best: best, bi = s, i
    return bi


def draw_sham(qid, all_pages, evidence_pages, flagged, gtpages, k):
    """Seeded draw of k gt pages of the same document that are NOT the evidence pages and NOT flagged lost by stage 0 (pypdf), gt text >= 200 chars."""
    cand = sorted(p for p in all_pages if p not in evidence_pages and p not in flagged and len(gtpages[p]) >= 200)
    rng = random.Random("%d:%s" % (SEED, qid))
    return sorted(rng.sample(cand, min(k, len(cand))))


def boot_ci(vec, B=BOOT_B, seed=SEED):
    """Paired bootstrap over questions of the mean of vec: (mean, lo2.5, hi97.5)."""
    n = len(vec)
    if n == 0: return (None, None, None)
    rng = random.Random(seed); m = sum(vec) / n; ms = sorted(sum(rng.choices(vec, k=n)) / n for _ in range(B))
    return (m, ms[int(0.025 * B)], ms[int(0.975 * B) - 1])


def jsonl_write(path, rows):
    with open(path, "w") as f:
        for r in rows: f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


def jsonl_read(path): return [json.loads(l) for l in open(path) if l.strip()]


def selftest():
    ok = True
    t = "".join("%04d" % i for i in range(1000))                      # 4000 chars
    c = chunks(t); ok &= len(c) == 5 and c[1][:200] == c[0][800:1000] and all(len(x) <= 1000 for x in c) and chunks("") == []
    texts = ["alpha beta gamma revenue 1,234 total", "delta epsilon zeta unrelated words here", "revenue grew to 5678 in the region", "nothing relevant at all"] * 3
    ix = BM25(texts, "raw"); r = ix.rank(bm_tokens("what was revenue 5678"))
    ok &= len(r) == TOPK and ix.texts[r[0][1]] == texts[2]
    ex = [("the nonaccrual loans retained were 842 million", "gt")]
    r2 = ix.rank(bm_tokens("nonaccrual loans retained 842"), ex); ok &= r2[0][0] == "x"
    ev = kt("Nonaccrual loans retained \\$ & 842 & 689", "gt")
    ok &= evidence_in(ev, [("the nonaccrual loans retained were 842 and 689 last year", "raw")]) and not evidence_in(ev, [("nonaccrual loans retained were 84 and 689", "raw")])
    ok &= overlap_best(ev, ["zzz", "nonaccrual loans retained 842 689", "loans"]) == 1
    sh = draw_sham("q1", [0, 1, 2, 3, 4], [1], {2}, {p: "x" * 300 for p in range(5)}, 2); ok &= len(sh) == 2 and not set(sh) & {1, 2} and sh == draw_sham("q1", [0, 1, 2, 3, 4], [1], {2}, {p: "x" * 300 for p in range(5)}, 2)
    m, lo, hi = boot_ci([1.0] * 20 + [0.0] * 80); ok &= abs(m - 0.2) < 1e-9 and 0.11 < lo < 0.2 < hi < 0.30
    m, lo, hi = boot_ci([0.0] * 100); ok &= (m, lo, hi) == (0.0, 0.0, 0.0)
    print("SELFTEST COMMON", "PASS" if ok else "FAIL"); return ok


if __name__ == "__main__": sys.exit(0 if selftest() else 1)

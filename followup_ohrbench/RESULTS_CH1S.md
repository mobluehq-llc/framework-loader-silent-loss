> Release copy. Otherwise verbatim: the original header, host names and private paths are generalised (machine A = main-run host, machine B = repeat host). Any hash registered in the text refers to the unedited file.

# CH1s RESULTS: stage-1 slice on the whole OHR-Bench pool, llama3.1:8b (run 2026-11-26 on machine A GPU0)
Plan: `PLAN_CH1S.md` (Amendment 5). **Label: CONFIRMATORY** for B1-B4 as registered (main arm); the class table EXPLORATORY.

## Verification
Queue line checked `ch1s.py` 9f15289d..., `ch1_common.py` 42f0419a..., `ch1p.py` 70c69088..., `ch_stage0.py` 6b688e22... = PLAN (re-hashed on machine A after the run); `--meta-sha` ca23b8d1... = PLAN; prep pool 471 lost and 4,151 not lost = CH1r. 1,671 questions (471 + 1,200), 2,579 real calls (4,105 reused), 0 failed or empty (limit 5%), D-wrong 825 unweighted (345 lost), 2,030 s. FINISHED. Copies: `results_ch1s/verdict.txt`, `summary.json` (sha256 in repo), `out_g0.log`; manifest.jsonl 1.9 MB stays on machine A.

## Verdict (first line): `VERDICT=NOT MET` (B2, B4a, B4b met; B1, B3 not met: 3 met, 2 not met, 0 not measured)
| Bar | Value | Result |
|---|---|---|
| B1 SI lower 95% >= 0.05 | SI 0.0673 [0.0491, 0.0884] (lower misses by 0.0009) | NOT MET |
| B2 sham recovers <= 5% of lost-and-wrong (upper <= 10%) | 1.4% [0.3, 2.8] | MET |
| B3 SI - SR lower 95% > 0 (reported) | -47.8 points [-53.8, -41.8] | NOT MET |
| B4a (S_rec - 0.25 O_rec)/D-wrong >= 0 | +0.045 | MET |
| B4b lower of (S_rec - 0.10 O_rec)/D-wrong > 0 | 0.059, lower 0.039 | MET |
Weighted shares of D-wrong: I (ingestion-attributable) 6.7%; R_reason (evidence in top 5 and still wrong) 54.5% [49.7, 59.4]; retrieval misses 28.3% (R_retr 21.2%, rescued by the oracle 7.1%); LNF_ret 6.1%; LNF_miss 4.2%; SHAM 0.1%. Accuracy lost half: D 0.268, S 0.535, O 0.314, H 0.268; not-lost half: D 0.600, S 0.600, O 0.636. Predictions: B2 0.90 held; B1 0.60 not held (SI point 6.7% vs predicted 8%); B3 0.05 held; B4 0.70 held; MET overall 0.55 not held. CH1w replicate (machine B, subset of the same questions) read SI 6.6% [4.1, 9.7]: the same value.

## Reading (EXPLORATORY) and kill lines
K1 fires in its "not shown" form: B1's lower limit 0.0491 is under 5% and the upper limit 8.8% is above it, so ingestion is NOT shown to be a 5% slice and the "ingestion, not reasoning" claim is dropped for OHR-Bench with this model. It is a near miss on the threshold (MDE of the design was 7.3%; observed 6.7% is under it), not a clean negative. K2 not fired (sham 1.4%). The point estimate says ingestion loss explains about 1 in 15 wrong answers, retrieval about 1 in 4, evidence present but unused more than half. SI is a lower bound (plan): table-binding loss (CH0t) is counted in the not-lost classes.
## Decision it changes
Per the plan, stage 1 (3-5 GPU-days) is not built for the failure-share claim; CH reduces to the stage-0b prevalence claim plus the CH0t binding finding ("the evidence is often absent or unbound in the index") without a failure-share claim. The replicate `CH1s_g1` (qwen2.5:7b, GPU1, still queued behind a long job) is reported apart if it runs; the author may withdraw it (human decision).

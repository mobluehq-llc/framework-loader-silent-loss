> Release copy. Otherwise verbatim: the original header, host names and private paths are generalised (machine A = main-run host, machine B = repeat host). Any hash registered in the text refers to the unedited file.

# CH1w RESULTS: stage-1 slice on machine B, llama3.1:8b, 150 lost + 250 not-lost (run 2026-11-26)
Plan: `PLAN_CH1S.md`. **Label: CONFIRMATORY** for B1-B4 as registered, as a REPLICATE slice (reported apart, never pooled with CH1s). Its MDE is about 8.5% and SE about 1.3 points (plan).

## Verification
`ch1s.py` 9f15289d..., `ch1_common.py` 42f0419a..., `ch_stage0.py` 6b688e22..., `ch1p.py` 70c69088..., prep files and `meta_w.json` 4d389403... checked by the machine B guard. The run was resumed once (first exit 143 at 680 rows, then complete); a mid-run push printed a sha MISMATCH while the file was still growing, and the final push verified (push_rc=0). Final manifest 1,600 lines, sha256 773385... (machine A `…`). 671 real calls, 0 failed or empty. Copies in `results_ch1w/`.

## Verdict (first line): `VERDICT=NOT MET` (B1 NOT MET, B2 MET, B3 NOT MET, B4a MET, B4b MET: 3 met, 2 not met)
- Share of D-wrong questions, pool-weighted: **I (ingestion-attributable) SI = 6.6% [4.1, 9.7]** (B1 needs lower limit >= 5%: not met; point under the 10% "material" line). R_reason (evidence in top 5, still wrong) 54.3% [45.5, 63.1]; retrieval misses 26.7% (R_retr 20.9%, rescued by the oracle 5.8%); LNF_ret 6.3%, LNF_miss 5.7%, SHAM 0.3%.
- B2 sham: the sham arm recovered 3.3% [0.8, 6.6] of lost-and-wrong questions (MET). B3 (SI > SR): SI minus SR -47.7 points [-57.2, -38.2] (NOT MET; predicted 5% to hold).
- Accuracy by arm, lost half: D 0.200, S 0.487, O 0.267, H 0.207; not-lost half: D 0.612, S 0.612, O 0.644.
Predictions: B2 0.90 held; B1 0.60 not held at this slice size (point near the predicted 8%, lower limit under 5%); B3 0.05 held; MET overall 0.40 for this slice: not held.

## Reading and gate
The slice says ingestion explains a small slice (point 6.6%, upper limit 9.7%) of a default pipeline's wrong answers and that most failures have the evidence in the top 5 (54%): reasoning, generation or scoring, not ingestion. Per K1 a replicate with upper limit under 5% could allow withdrawing CH1s; **it is 9.7%, so CH1s is not withdrawn** and, with CH1p's `VERDICT=GO`, stays armed. A NOT MET here is reported as slice-size limited (lower limit 4.1% against the 5% line), not as a verdict on the main arm. Not claimed: any other benchmark, retriever or model.

> Release copy. Otherwise verbatim: the original header, host names and private paths are generalised (machine A = main-run host, machine B = repeat host). Any hash registered in the text refers to the unedited file.

# CH stage 0b RESULTS: loss of the evidence a question needs, six default PDF loaders, OHR-Bench (run 2026-11-26 on machine A)
Plan: `PLAN.md` Amendments 3 and 4. **Label: CONFIRMATORY** for H0 and P1q (rule, bars and runner frozen before the question file was read). The by-source split and the answer-level share are reported-not-barred; the comparison to the prediction is EXPLORATORY commentary.

## Verification
- `ch_stage0.py` sha256 `6b688e22...` and `ch_stage0b.py` `b16c9b5a...` = PLAN (re-hashed on machine A); `ohrbench/qas_v2.json` `2446db28...` = Amendment 4 (the queue's `sha256sum -c` printed OK for all three). `out_ch0b/ch0b_rows.jsonl` sha256 `be528532...` (8,456 rows, one per question run; stays on machine A), `ch0b_summary.json` `785b7713...` (copy: `stage0b/ch0b_summary.json`). Queue output ends `DONE0B questions=8456 docs=1107`; wall 652 s. The `/Length` warnings in the log are pdfminer's notices on malformed PDFs, not failures.
- Denominators (nothing dropped silently): 8,498 questions in the file; 1,117 documents have questions, **10 documents are unmatched to a PDF, so 42 questions were not run**; 8,456 run; 7,467 scorable (the evidence passes the same test on `gt_text`; the other 989 are counted apart as unscorable); 4,360 scorable primary-scope questions (text and table evidence) in 597 text-layer files; **421 image-only files excluded** by the stage-0 definition.

## Results
- **H0 (harness): MET.** With `gt_text` fed in as the loader, 0 of 4,360 questions lose evidence (limit 2%); 0 of 597 files.
- **P1q: MET** for all six loaders (bar: >= 5% of text-layer files with a scorable primary question have lost evidence, Clopper-Pearson lower limit > 2%). Files with a question whose evidence is lost, 95% limits:

| Loader | files lost | share of files | questions lost | share of questions |
|---|---|---|---|---|
| pypdf | 157 / 597 | 26.3% (22.8-30.0) | 458 / 4,360 | 10.5% (9.6-11.5) |
| PyPDF2 | 184 | 30.8% (27.1-34.7) | 591 | 13.6% (12.6-14.6) |
| pdfminer (page mode) | 205 | 34.3% (30.5-38.3) | 1,203 | 27.6% (26.3-28.9) |
| pdfminer (high level) | 158 | 26.5% (23.0-30.2) | 472 | 10.8% (9.9-11.8) |
| pdfplumber | 169 | 28.3% (24.7-32.1) | 461 | 10.6% (9.7-11.5) |
| pypdfium2 | 145 | 24.3% (20.9-27.9) | 348 | 8.0% (7.2-8.8) |

The lower limits are 21 to 31%, four to six times the 5% bar and 10 to 15 times the 2% limit.

Reported (no bar), share of questions whose evidence is lost, by evidence source (n; pypdf / pypdf2 / pdfminer page / pdfminer high / pdfplumber / pypdfium2, %): text (2,747) 7.0 / 9.6 / 31.3 / 7.1 / 5.7 / 4.0; table (1,613) 16.4 / 20.3 / 21.3 / 17.2 / 18.9 / 14.8; formula (622) 17.5 / 21.5 / 17.7 / 16.2 / 20.3 / 14.5; chart (545) 56.3 / 60.7 / 56.7 / 56.3 / 56.3 / 55.8; reading order (275) 5.1 to 7.6 for all; multi-evidence (102) 11.8 to 24.5. Answer level (the answer string's numbers, or its words, absent from the whole loader output; 2,928 questions with a scorable answer): 5.4 / 6.5 / 19.1 / 5.5 / 5.0 / 3.8.

## Reading (EXPLORATORY; not in the PLAN)
- The registered claim, that the evidence a question needs is lost, holds, and at a rate a long way above the bar. It is also well below stage 0's page-level 50-64%: question-level 8-14% (pdfminer page mode 28%), file-level 24-34%. Stage 0's figure did include reading-order and layout differences, as RESULTS_STAGE0.md warned, and a rule that counts a token found anywhere in the document under-counts loss.
- Prediction (written before the question file was seen): H0 holds (yes); P1q met for table evidence and not for text evidence (**wrong for text**: text evidence is also lost at 4-31% of questions, and the file-level bar is passed on the pooled primary scope, not per source); question-level loss 3-10% (8.0-13.6% for five loaders, 27.6% for one: partly outside); file-level 10-25% (24-34%: at or above the top of the range). So the "mostly reading order" reading is not what the data say.
- pdfminer's page mode loses about 4 times as many text questions (860 vs 194) as its high-level mode on the same files; I have not looked at why (a harness or layout-analysis artefact is possible), so its row should not be quoted as a loader property.
- Limits as registered: one benchmark; bag-of-tokens cannot see table cells that survive but lose their row and column binding (table loss under-counted); chart evidence is lost by every loader at about 56% because the evidence is in the image (reported apart); prior art G0 (OHR-Bench paper) still unread; the 2,000 EDGAR PDFs and FinanceBench were not used.

## Consequence for stage 1
The premise of stage 1 (the evidence a question needs is often absent from the default index) is supported on OHR-Bench. The stage-1 pilots `CH1r` and `CH1p` are not yet run: `CH1r` is armed on machine A and starts when its memory condition holds (free memory was 2 GB at 17:39Z, the condition is over 3 GB). No verdict file is required of this job by any queue item.

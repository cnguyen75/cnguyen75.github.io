---
track: 11
side: b
slug: abstention-gate-option-shift
title: Does the guarantee survive more options?
when: oct 2026 to present
part: part two | 10
register: progress
ready: true
status_label: write-up in progress
one_line: An abstention gate certified to let through at most 5% wrong answers was calibrated on five options and deployed on up to 150. The certificate it earns at five options is nearly empty, and at the larger count it lets through 7.2% on a hosted decision model and 6.5 to 9.5% on a small fine-tuned one. The standard fixes either cannot certify or hide the problem.
with: With Prof. Eric Suess, CSU East Bay
as_of: 2026-12-16
---

## question

A decision model answers a question by picking one of K options, or abstaining. A Learn-then-Test (LTT) abstention gate sets the confidence threshold so that, with 90% confidence, at most 5% of the answers it accepts are wrong. The guarantee is proved for exchangeable data: the items the gate is calibrated on and the items it meets later are supposed to be draws from the same distribution.

The number of options is not part of that bargain. A gate calibrated on five-way questions and deployed on 150-way ones meets scores from a different distribution, because the model makes more errors as options are added. So the question is whether the guarantee survives a change in the option count between calibration and deployment. K is treated as an observed covariate that breaks exchangeability, and the fixes that treat it as one are tested too.

## approach

STEPS:
1. Pre-register everything | α, δ, the threshold grid, the support floor, the splits, the four regimes and the violation criterion were fixed before any run. Every deviation since is a dated amendment: 40 so far, including one recording that the main grids were first run on a different confidence score from the pre-registered one.
2. A grid of option counts | Calibrate at K = 5, 20, 50 or 150 and deploy at each of the four: 16 cells, with the diagonal as the control. Repeated on a second task (Banking77, up to 77 options), over three training seeds, and with models trained at a single option count.
3. Four ways to calibrate | Pooled over K, per K, K-weighted, and on a K-normalised score.
4. Two models | Jev, a hosted decision model, through its released outputs; and SmolLM2-135M and 360M fine-tuned to behave the same way, with an anchored listwise loss and KL anchors to the frozen base. Each answer is also scored under several orderings of the options and averaged; that averaged confidence is the pre-registered primary score. A token-trie readout with a tree attention mask scores every option in one forward pass, and agrees with brute force to 2e-5.
5. Data | CLINC-150 and Banking77, with seeded option sets, the gold option placed uniformly at random, disjoint splits and a duplicate audit.

## where it stands

A gate certified at five options is the loosest the procedure allows, because an accurate model makes too few errors there to fail any test. Deployed at a larger option count, its error rate among accepted answers follows the model's ungated error rate at that count. On the hosted model, Jev, that is 7.2% at 150 options against the 5% target. On the fine-tuned Banking77 135M model it is 6.5% at 77 options under the pre-registered score and 9.5% under the single-order score, both violations. The fine-tuned CLINC models stay inside the bound under the pre-registered score (3.7% and 3.3% at 150 options); under the single-order score the 135M model sits at 5.2%, which the test set cannot resolve either way.

Calibrating at the deployment option count is the only exact fix, and the standard fixed-sequence test completes it for two of four model and task pairs. It stops at its first step, on a few dozen items, after one to three confident errors, although looser thresholds would pass; tripling the calibration data did not help, and a Bonferroni correction certifies all four. Reweighting to the deployment mix inherits the problem. Ranking the confidence within each option count is valid only at about half coverage, and the error rate among accepted answers is still thirty times higher at 150 options than at five.

Averaging over option orders lowers the error rate by up to two points but adds under one point of coverage where the gate already works, as pre-registered. At two options, which the 135M model never saw, it picks the first option every time: the single-order gate lets through 49% errors and the averaged one 0.2%.

STATS:
7.2% | realised risk on the hosted model, calibrated at 5 options and deployed at 150 | the target is 5%
6.5% | on a fine-tuned model at 77 options under the pre-registered score | 9.5% under the single-order score
2 of 4 | largest option counts the standard test can certify | with 400 to 500 items
40 | dated amendments to the pre-registration

## results

Accuracy by option count, the fine-tuned 135M model against Jev:

TABLE:
Options | Fine-tuned 135M | Jev
5 | 0.992 | 0.990
20 | 0.965 | 0.975
50 | 0.940 | 0.957
150 | 0.918 | 0.913

What each way of calibrating did at the largest option count:

TABLE:
Calibration | What it does | What happened at the largest option count
Carried over from 5 options | the gate certified at the small count | 7.2% on Jev; 6.5% and 9.5% on Banking77 135M; inside the bound on CLINC under the pre-registered score
Per option count | one gate per count, exact | certifies for 2 of 4 pairs; the test stalls at its first step on the others
Reweighted to the deployment mix | exact for a known mix | does whatever the heaviest count does
Rank-normalised score | same score distribution at every count | valid at about 50% coverage; error among accepted answers 30 times higher at 150 options than at 5

## what's next

- The paper: a full draft exists, and my supervisor's comments come next.
- Target: a workshop paper or a reviewed arXiv preprint. The code, scores, and pre-registration will be released with it.

The claim stays modest. The contribution is treating K as a shift covariate and the negative results on the fixes, not a new gate.

## built with

BUILT-WITH:
languages and frameworks | Python, PyTorch, Transformers, NumPy, SciPy, scikit-learn, tokenizers
data | CLINC-150 and Banking77, both public; Jev through its released outputs

PAPERS:
2610.00346 | Amir Rafe and Subasish Das | 2026 | Benchmarking System One decision models against trained classifiers and language models for automated decision gates
2610.19811 | Soundouss Messoudi and Youness Mansar | 2026 | Calibration and Risk-Budgeted Decisions with System One Models | Appendix B.4
2110.01052 | Anastasios N. Angelopoulos, Stephen Bates, Emmanuel J. Candès, Michael I. Jordan and Lihua Lei | 2021 | Learn then Test: Calibrating Predictive Algorithms to Achieve Risk Control
2202.13415 | Rina Foygel Barber, Emmanuel J. Candes, Aaditya Ramdas and Ryan J. Tibshirani | 2022 | Conformal prediction beyond exchangeability
2208.02814 | Anastasios N. Angelopoulos, Stephen Bates, Adam Fisch, Lihua Lei and Tal Schuster | 2022 | Conformal Risk Control
1904.06019 | Ryan J. Tibshirani, Rina Foygel Barber, Emmanuel J. Candes and Aaditya Ramdas | 2019 | Conformal Prediction Under Covariate Shift
2606.29054 | Varun Kotte | 2026 | When Can Conformal Risk Control Certify LLM Outputs? Bounds, Impossibility, and Adaptation for Structured Generation
2312.16160 | Edgar Dobriban and Mengxin Yu | 2023 | SymmPI: Predictive Inference for Data with Group Symmetries

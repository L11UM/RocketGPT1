# RocketCheck 1.1

A small model that reads a claim and a passage, and says whether the passage supports the claim, disputes it, or does not settle it. It has 22.9 million parameters, is 23 MB, and runs in a browser.

It is not a chatbot, and it is not the model behind Rocket 2.0's answers.

## Scores

Held-out questions, using the same 8-bit file the site uses. "Supported or not" is balanced accuracy, where guessing scores 50%.

| Test | Questions | Version 1 | Version 1.1 | Older word-matching check |
| --- | --- | --- | --- | --- |
| Whole study abstracts (PubMedQA), never used in training | 227 | 57.6% | **70.8%** | not measured |
| Health claims (HealthVer), one passage each | 1,823 | 76.8% | 77.0% | 50.8% |
| Health claims, right passage hidden among others | 393 | 73.9% | 74.0% | not measured |
| General facts (VitaminC) | 3,000 | 75.3% | 75.7% | 58.1% |
| Long Wikipedia passages (WiCE), never used in training | 400 | **74.7%** | 72.4% | 72.7% |

Choosing between all three answers, version 1.1 gets 59.5% on study abstracts, 72.0% on health passages and 63.8% on general facts. Version 1 got 52.9%, 73.0% and 68.1%.

Why we changed it: version 1 often read "we found no effect" as backing the claim. On the 82 PubMedQA test studies whose answer was no, it said "supports" for 39. Version 1.1 does so for 10. When version 1.1 says "supports" about a study abstract it is right 89% of the time (version 1: 70%). When it says "disputes" it is right 58% of the time there, and 62% to 71% on the other tests.

**It is not good enough to judge whole claims.** Alone on the 120 claims in `evals/`, reading three real papers each, it got 57 right, 14 wrong, and was unsure on 49. Rocket 2.0 uses it only to question single points in an answer.

Read these with care:

- We trained four candidates for 1.1 and scored two of them on the test sets, so those sets had a small influence on which one we kept.
- It misreads everyday comparisons such as "slept longer than those who did not". A further round of training on such sentences did not help, and we dropped it.
- PubMedQA asks questions. `findings.py` rewrites them as claims by rule, and a few come out clumsy. Half the abstracts were used to choose settings, and the other half only for the final test.
- HealthVer's test claims are new, but their topics and 453 of their passages also appear in its training data.
- Most HealthVer claims are about COVID-19. Everything is in English.
- The thresholds were chosen on validation data only.

## Make it again

You need Python 3.11 or newer. Version 1 took about 55 minutes on two CPU cores, and version 1.1 another 80.

1. `pip install -r requirements.txt`
2. Get [HealthVer](https://github.com/sarrouti/HealthVer), [VitaminC](https://github.com/TalSchuster/VitaminC), [Evidence Inference](https://github.com/jayded/evidence-inference) and [PubMedQA](https://github.com/pubmedqa/pubmedqa).
3. Get all-MiniLM-L6-v2 as full-precision ONNX, with `model.onnx` and `tokenizer.json` in one folder. We used the copy in the npm package `@maycombhq/embed-model`.
4. Run the three `train.py` commands at the top of that file, with `python blend.py rocketcheck-1.pt trials.pt blended.pt` after the second.
5. `python export.py rocketcheck-1.1.pt rocketcheck-1.1.onnx`
6. `python evaluate.py rocketcheck-1.1.onnx --base minilm --health healthver/data --general vitaminc --studies pubmedqa --test`

The version 1 weights came from an earlier script with the same data, settings and steps. `train.py` is a tidier version of it, so a new run will come close but will not match exactly.

## License

The code is part of this repository. The model file is CC BY-SA 4.0, because VitaminC requires share-alike. Credits are in `assets/rocketcheck/NOTICE.txt`.

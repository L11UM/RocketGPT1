# RocketCheck 1

A small model that reads a claim and a passage, and says whether the passage supports the claim, disputes it, or does not settle it. It has 22.9 million parameters, is 23 MB, and runs in a browser.

It is not a chatbot, and it is not the model behind Rocket 2.0's answers.

## Scores

Held-out questions, using the same 8-bit file the site uses. "Supported or not" is balanced accuracy, where guessing scores 50%.

| Test | Questions | Supported or not | All three answers | Older word-matching check |
| --- | --- | --- | --- | --- |
| Health claims (HealthVer), one passage each | 1,823 | 76.8% | 73.0% | 50.8% |
| Health claims, right passage hidden among others | 393 | 73.9% | 67.7% | not measured |
| General facts (VitaminC) | 3,000 | 75.3% | 68.1% | 58.1% |
| Long Wikipedia passages (WiCE), never used in training | 400 | 74.7% | not measured | 72.7% |

When it says "supports" it is right 72% to 82% of the time. When it says "disputes" it is right 63% to 72% of the time.

Read these with care:

- We trained two versions. The first used only health claims. It scored higher on hidden health passages (79.5%) and about the same on single ones (77.9%), but 52.6% on WiCE, close to guessing. We chose the second because it works across subjects. Both were scored on the health and WiCE tests, so those two tests influenced which one we kept.
- HealthVer's test claims are new, but their topics and 453 of their passages also appear in its training data.
- Most HealthVer claims are about COVID-19. Everything is in English.
- The thresholds (0.4 for each answer) were chosen on validation data only.

## Make it again

You need Python 3.11 or newer. Training took about 55 minutes on two CPU cores.

1. `pip install -r requirements.txt`
2. Get [HealthVer](https://github.com/sarrouti/HealthVer) and [VitaminC](https://github.com/TalSchuster/VitaminC).
3. Get all-MiniLM-L6-v2 as full-precision ONNX, with `model.onnx` and `tokenizer.json` in one folder. We used the copy in the npm package `@maycombhq/embed-model`.
4. `python train.py --base minilm --health healthver/data --general vitaminc`
5. `python export.py rocketcheck-1.pt rocketcheck-1.onnx`
6. `python evaluate.py rocketcheck-1.onnx --base minilm --health healthver/data --general vitaminc --test`

The published file came from an earlier script with the same data, settings and steps. `train.py` is a tidier version of it, so a new run will come close but will not match exactly.

## License

The code is part of this repository. The model file is CC BY-SA 4.0, because VitaminC requires share-alike. Credits are in `assets/rocketcheck/NOTICE.txt`.

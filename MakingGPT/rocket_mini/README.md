# Rocket Mini

A small AI that runs on your own laptop or phone with no internet. We start from Qwen3.5-2B, an open model (Apache 2.0), and train it on a free Google Colab GPU.

## Train it

[Open the notebook on Kaggle](https://www.kaggle.com/kernels/welcome?src=https://github.com/L11UM/RocketGPT1/blob/mass-training/MakingGPT/rocket_mini/Train_Rocket_Mini.ipynb). It uses two free GPUs and keeps going after you close the tab. [Google Colab](https://colab.research.google.com/github/L11UM/RocketGPT1/blob/mass-training/MakingGPT/rocket_mini/Train_Rocket_Mini.ipynb) also works, for a shorter run with the tab open. The notebook has the steps.

## How it learns

1. **Practice.** The model tries each question four times. We keep an answer only if it can be shown to be right: the right source is cited, the exact fact is there, the math comes out, or it admits the sources have no answer.
2. **Train.** It learns from those proven answers in its own words. Where it never got one right, it learns from the human answer instead. Math it never solved is skipped, because short human solutions teach a small model to skip steps.
3. **Remember.** Half of the everyday chats keep the model's own replies, so it does not forget how to chat while it learns the rest.
4. **Repeat.** Each run can carry on from the last one.

## What it learns from

| Source | Used for | License |
| --- | --- | --- |
| [Dolly 15k](https://huggingface.co/datasets/databricks/databricks-dolly-15k) | Answering from sources, writing | CC BY-SA 3.0 |
| [SQuAD 2.0](https://huggingface.co/datasets/rajpurkar/squad_v2) | Exact facts, and trick questions the source can't answer | CC BY-SA 4.0 |
| [GSM8K](https://huggingface.co/datasets/openai/gsm8k) | Math word problems | MIT |
| [OpenAssistant 2](https://huggingface.co/datasets/OpenAssistant/oasst2) | Conversation, using only the replies people ranked best | Apache 2.0 |
| `MakingGPT/data/about.jsonl` | Who RocketGPT is, taken from our mission statement | Ours |
| `MakingGPT/data/train.jsonl` and `team.jsonl` | How Rocket should sound. Each counts three times | Ours |

People wrote the public sets. The only machine-written answers are the model's own. We don't train on answers from ChatGPT, Claude or similar services, because their terms restrict it.

The easiest way to add your own examples is in the app: press **Good answer** or **Correct it** under a reply, then **Chats → Download them** to get `team.jsonl`. You can also write them by hand, one conversation per line:

```json
{"messages":[{"role":"user","content":"Your question"},{"role":"assistant","content":"The answer you'd want Rocket to give"}]}
```

A few hundred careful examples change how it sounds more than longer training does.

## How we know if it worked

Step 6 asks both models about 470 questions kept out of training: citing the right source, exact facts, admitting when the sources lack an answer, and math. It says whether ours is better, and that needs a clear average gain with nothing dropping by more than 5 points. Knowing about RocketGPT is shown but doesn't count, since the original never heard of us. `blind_test.md` has 30 pairs of chat replies to judge by eye.

## Use it

- **iPhone, iPad or any browser:** open `rocket-mini.html` on the site. On iPhone, add it to the Home Screen first and open it from there.
- **Windows, Mac or Linux:** put the `.gguf` file and `Modelfile` in one folder, then `ollama create rocket-mini` and `ollama run rocket-mini`.

## Tested so far

Every step, including two workers sharing the work and carrying on from an earlier run, has run on a tiny stand-in model on a CPU. The real model has not yet been trained on a GPU with this kit, which is why the notebook starts with a trial run.

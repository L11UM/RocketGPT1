# Rocket Mini

A small AI that runs on your own laptop or phone with no internet. We start from Qwen3.5-2B, an open model (Apache 2.0), and train it on a free Google Colab GPU.

## Train it

[Open the notebook in Colab](https://colab.research.google.com/github/L11UM/RocketGPT1/blob/own-model-and-checks/MakingGPT/rocket_mini/Train_Rocket_Mini.ipynb), choose a T4 GPU, then **Runtime → Run all**. It takes about 2 to 3 hours and ends by downloading `rocket-mini-q4_k_m.gguf`.

## What it learns from

| Source | Used for | License |
| --- | --- | --- |
| [Dolly 15k](https://huggingface.co/datasets/databricks/databricks-dolly-15k) | Answering from sources with a citation, saying when they lack the answer, writing | CC BY-SA 3.0 |
| [OpenAssistant 2](https://huggingface.co/datasets/OpenAssistant/oasst2) | Conversation, using only the replies people ranked best | Apache 2.0 |
| `MakingGPT/data/train.jsonl` and `team.jsonl` | How Rocket should sound. Each counts three times | Ours |

Both public sets were written by people. We don't train on answers from ChatGPT, Claude or similar services, because their terms restrict it.

The easiest way to add your own is in the app: press **Good answer** or **Correct it** under a reply, then **Chats → Download them** to get `team.jsonl`, and tick the box in step 2 of the notebook. You can also write them by hand, with one conversation per line in `MakingGPT/data/team.jsonl`:

```json
{"messages":[{"role":"user","content":"Your question"},{"role":"assistant","content":"The answer you'd want Rocket to give"}]}
```

A few hundred careful examples change the result more than longer training.

## How we know if it worked

Step 4 asks both models about 220 questions kept out of training: does it cite the right source, match the human answer, and admit when the sources lack one? It prints whether ours is better, and writes `blind_test.md`, 30 pairs of chat replies to judge by eye. If ours isn't better, use the original model.

## Use it

- **iPhone, iPad or any browser:** open `rocket-mini.html` on the site. On iPhone, add it to the Home Screen first and open it from there.
- **Windows, Mac or Linux:** put the `.gguf` file and `Modelfile` in one folder, then `ollama create rocket-mini` and `ollama run rocket-mini`.

## Tested so far

The full path (data, training, comparison, export, opening the file in llama.cpp and in the app) runs on a tiny stand-in model on a CPU. It has not yet been run on a Colab GPU with the real model.

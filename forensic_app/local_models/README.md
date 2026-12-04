# Installing a local model for Deep staged reasoning

"Deep staged reasoning" (the checkbox on the Run reasoning tab) needs a capable local
model to interpret the learning signals the pipeline surfaces. The reasoning **pipeline**
is what delivers the discrimination — but it still needs a model strong enough (~27–32B
class) to read the nuance. Everything below runs **fully local; no data leaves the machine.**

On our internal discrimination benchmark (subtle-learning markers, LLM-judged, in-app):

| model | size | result | when to use |
|---|---|---|---|
| **Ternary Bonsai 27B** (Q2_g64) | ~7.6 GB | **4/6** | best quality at a laptop / consumer-GPU footprint (recommended for on-prem / university boxes) |
| qwen2.5:32b | ~20 GB | 3/6 | easiest to install (on the Ollama registry); needs a bigger GPU |
| phi4:14b | ~9 GB | (fallback) | smaller machines; lower discrimination |

Single-pass mode scores 0–1/6 regardless of model: the lever is the pipeline, not model size.
(A 70B is **not** better — we measured 2–3/6.)

---

## Option A — easiest: qwen2.5:32b from the Ollama registry

One command, works on any current Ollama, nothing else to download:

```
ollama pull qwen2.5:32b
```

Then in the app pick `qwen2.5:32b` in the Model dropdown and tick **Deep staged reasoning**.

## Option B — recommended for laptops / on-prem: Ternary Bonsai 27B

A 32B-class result at ~7.6 GB. It is a *ternary-quantised* GGUF, so two requirements:

1. **A recent Ollama** (the ternary `Q2_g64` build needs an up-to-date Ollama / llama.cpp).
   If `ollama create` later fails with an "unsupported tensor" / "invalid file magic" error,
   update Ollama to the latest version from https://ollama.com/download and retry.
2. **The model file** — download `Ternary-Bonsai-27B-Q2_g64.gguf` from the publisher
   (PrismML, on Hugging Face). Use the **`Q2_g64`** variant specifically — the `Q2_0`/`PQ2_0`
   files need a custom llama.cpp fork and will NOT load in stock Ollama.

Then register it:

```
ollama create bonsai27b -f Modelfile.bonsai27b
```

(Run from this folder, with the `.gguf` beside the Modelfile — or edit the `FROM` path.)

Then pick `bonsai27b` in the Model dropdown and tick **Deep staged reasoning**.
Note: it is a thinking model — a report takes a couple of minutes; that is normal.

---

## Helper script

`setup_local_model.sh` (macOS / Linux) automates both options:

```
./setup_local_model.sh qwen            # Option A: pull qwen2.5:32b
./setup_local_model.sh bonsai /path/to/Ternary-Bonsai-27B-Q2_g64.gguf   # Option B
```

It checks Ollama is installed, does the pull/create, and verifies the model answers.
On Windows, follow the two commands above in PowerShell (Ollama for Windows provides `ollama`).

## Hosted GPU (optional)
If the model is too big for this machine, use the **Hosted GPU** field on the Run tab to point
at an Ollama you control on another box (e.g. a lab server over an SSH tunnel). Data still goes
only to a machine you own — never to a model vendor.

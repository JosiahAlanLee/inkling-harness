# Inkling 2 Mini on a Mac Studio

Running Inkling 2 Mini (`inkling-2-mini` from the Ollama library) locally on a base Mac Studio (M4 Max, 36 GB), with:

- **LoopCD** (Liu et al., *Decoding Looped Transformers Better for (Almost) Free*, arXiv 2610.02185) added to Ollama's MLX engine as a small patch. It is off unless you turn it on.
- **`inkling`**: a search-first command-line chat with live web search.
- **An evaluation harness**: the closed-book SimpleQA and HumanEval tests and the search-enabled test used to measure LoopCD, plus a memory-vs-context measurement.

> Status: draft. Results below are filled in from the run on 2026-11-24/25.

## Results

| Config | QA index | Non-hallucination | HumanEval pass@1 | Search: correct / wrong / searched | tok/s |
|---|---|---|---|---|---|
| LoopCD off | _tbd_ | _tbd_ | _tbd_ | _tbd_ | _tbd_ |
| LoopCD fixed, ω 0.5 | _tbd_ | _tbd_ | _tbd_ | _tbd_ | _tbd_ |
| LoopCD adaptive, ω max 1.0 | _tbd_ | _tbd_ | _tbd_ | _tbd_ | _tbd_ |

Method notes:
- SimpleQA: 300 questions (fixed shuffle), greedy decoding, `think: "none"`, "I don't know" allowed. Scored like AA-Omniscience: correct +1, wrong −1, abstain 0.
- The grader is automatic string matching. It is noisy in absolute terms but identical across configs.
- Answers that came back empty because hidden reasoning used the whole token budget are re-asked once with a 2048-token budget and an always-answer system prompt (`rerun.py`).
- HumanEval runs all 164 problems in `sandbox-exec` with no network.

## Build the patched Ollama (no Xcode needed)

```bash
build/build.sh
```

This clones Ollama v0.40.17 and applies Homebrew's build patch plus `loopcd.patch`. It then builds against Homebrew's `mlx-c` into `./ollama-loopcd/ollama`.

Turn LoopCD on with environment variables when starting the server:

```bash
INKLING_LOOPCD=adaptive INKLING_LOOPCD_OMEGA=1.0 ./ollama-loopcd/ollama serve
```

Use `fixed` (constant strength ω) or `adaptive` (ω scaled by 1 − (p1 − p2)). Leave `INKLING_LOOPCD` unset for stock behaviour.

How it works: the state at the end of loop pass 1 runs through its own copy of the 6 post-loop layers (with separate caches). Its logits z1 then guide the final logits: z' = zR + ω(zR − z1).

## The `inkling` CLI

```bash
ollama create inkling-2-mini-search -f cli/Modelfile
cli/inkling "what changed in the latest macOS release?"
```

It uses DuckDuckGo search and page fetching, a search-first system prompt, and a check that asks the model to search if it answered a current-events question from memory. It needs [uv](https://docs.astral.sh/uv/).

## Run the evaluation

```bash
nohup caffeinate -dimsu eval/pipeline.sh > eval/pipeline.log 2>&1 &
```

`eval/serve.sh` stops your normal Ollama (Homebrew service, Ollama.app, or your own LaunchAgent via `OLLAMA_LAUNCHD_LABEL`), runs the patched build on localhost, and restores the normal Ollama afterwards. The whole run takes about 10 hours and resumes if interrupted.

`eval/measure_mem.py` records memory use against prompt size.

## Gotchas found along the way

- **`think: false` returns an empty reply** with Inkling 2 (stock Ollama too). Use `think: "none"`. Even then the model reasons out of sight for roughly 60–600 tokens before answering, so budget `num_predict` accordingly.
- **A system message in the request replaces the Modelfile's `SYSTEM`.** If your client sends its own system message (a date note, say), include the Modelfile prompt in it.
- **Never send concurrent requests to the patched build.** Two overlapping requests set off a macOS GPU-driver kernel panic (`IOGPUGroupMemory`) on macOS 15.6. `serve.sh` sets `OLLAMA_NUM_PARALLEL=1`.
- **Memory:** the 36 GB machine runs out of GPU memory at about 26.5k prompt tokens (HTTP 500). See the memory measurement for where it goes. Ollama's `OLLAMA_KV_CACHE_TYPE` does nothing for this model: it only applies to the GGUF/llama.cpp engine, not MLX.

## Credits and licences

- Ollama (MIT).
- `build/patches/homebrew-ollama.patch` is taken from Homebrew's `ollama` formula (BSD-2-Clause).
- LoopCD is from arXiv 2610.02185.
- SimpleQA and HumanEval are downloaded from OpenAI's public sources by `eval/get_data.sh` and are not redistributed here.
- This repo: MIT (see `LICENSE`). The patches keep their upstream licences (Ollama: MIT; Homebrew formula patch: BSD-2-Clause).

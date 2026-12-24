# LoopCD on Inkling 2 Mini: local results

These tests measure LoopCD-Logits (arXiv 2610.02185, *Decoding Looped Transformers Better for (Almost) Free*) on Inkling 2 Mini, running locally through a patched Ollama. Tests ran 24–25 November 2026.

## Setup

- **Hardware:** Mac Studio, Apple M4 Max, 36 GB unified memory, macOS 15.6.
- **Model:** `inkling-2-mini` from the Ollama library (NVFP4).
  - 24 layers, with layers 6–17 looped 3 times.
  - Only 4 of the 24 layers (5, 11, 17 and 23) attend over the full prompt; the rest use a 1,024-token sliding window.
- **Server:** Ollama v0.40.17 (MLX engine), built from source with a small LoopCD patch.
  - The state at the end of loop pass 1 runs through its own copy of the 6 post-loop layers. Its logits z1 guide the final logits zR: z' = zR + ω(zR − z1).
  - **Fixed:** constant ω.
  - **Adaptive:** ω = ωmax · (1 − (p1 − p2)), where p1 and p2 are the top two token probabilities.
- **Configs compared:** LoopCD off, fixed ω = 0.5, adaptive ωmax = 1.0. All use the same patched binary.
- **Decoding:** greedy (temperature 0, seed 1), one request at a time.

## 1. Closed-book factuality (SimpleQA, 300 questions)

**Method:**
- 300 SimpleQA questions in a fixed random order, using the same questions for every config.
- Thinking set to `"none"` and answers budgeted at 512 tokens.
- The prompt asks for a short answer from memory, with "I don't know" allowed.

**Scoring:**
- Scored like AA-Omniscience: correct +1, wrong −1, abstain 0. Index = 100 × (correct − wrong) / n. Non-hallucination = 1 − wrong / (wrong + abstain).
- Even with thinking set to `"none"`, the model reasons out of sight before answering. Some answers came back empty because that reasoning used the whole budget.
- Those empty answers were re-asked once with a 2,048-token budget and a system prompt requiring a visible final answer. "I don't know" was still allowed. Answers still empty after that count as wrong.
- The grader is automatic string matching. It is noisy in absolute terms but identical across configs.

| | LoopCD off | Fixed ω 0.5 | Adaptive ωmax 1.0 |
|---|---|---|---|
| Correct | 7 | 4 | 5 |
| Wrong | 36 | 20 | **13** |
| I don't know | 255 | 275 | 281 |
| Still empty after re-ask | 2 | 1 | 1 |
| **QA index** | −10.3 | −5.7 | **−3.0** |
| **Non-hallucination** | 87.0% | 92.9% | **95.3%** |
| Empty on first try (re-asked) | 37 | 13 | 15 |

Before re-asking, with empty answers counted as wrong, the QA index was −18.3, −8.3 and −7.3, and non-hallucination was 79.7%, 90.2% and 91.2%.

**Reading:**
- LoopCD cuts confident wrong answers by about two-thirds (36 → 13 with adaptive), turning them into "I don't know".
- It does not raise the number of correct answers.
- The index gain (+7.3) is close to the +5.6 the authors reported for this model on AA-Omniscience (−9.0 → −3.4).
- It also shortens the hidden reasoning, so fewer answers ran out of budget.

## 2. Coding (HumanEval, 164 problems)

Each completion runs against the official tests in a network-less sandbox, with a 2,048-token budget.

| | LoopCD off | Fixed ω 0.5 | Adaptive ωmax 1.0 |
|---|---|---|---|
| pass@1 | 93.3% | 95.1% | 94.5% |
| Mean output tokens | 756 | 648 | 630 |

No loss. The small gain is within noise (2–3 problems).

## 3. Speed

Decode speed in tokens per second, from the same runs:

| | LoopCD off | Fixed ω 0.5 | Adaptive ωmax 1.0 |
|---|---|---|---|
| SimpleQA | 19.2 | 14.3 (−26%) | 12.2 (−36%) |
| HumanEval | 27.9 | 20.5 (−27%) | 15.6 (−44%) |

LoopCD runs 6 extra layer visits per token, and adaptive also computes a softmax over the 201k-token vocabulary at every step. Shorter answers recover part of the cost in wall-clock time.

## 4. With web search (SimpleQA, 100 questions)

**Method:**
- The first 100 questions from section 1, asked through a search-first command-line chat. It has DuckDuckGo search and page-fetch tools, a search-first system prompt, and thinking on medium.
- Search results from sites that host the SimpleQA answer key, and any page mentioning SimpleQA, were removed. 6 results were blocked in each run.
- An answer is "no answer" when the 10-round tool limit ran out with no reply.

| | LoopCD off | Adaptive ωmax 1.0 |
|---|---|---|
| Correct | 81 | 82 |
| Wrong | 14 | 16 |
| No answer | 5 | 2 |
| Questions where it searched | 100% | 100% |
| Searches per question | 3.24 | 2.95 |
| Page fetches per question | 1.50 | 1.42 |
| Seconds per question | 54.4 | 61.0 (+12%) |

Question by question, 79 were correct in both runs and 11 wrong in both. LoopCD fixed 3 and broke 2. 3 went from no answer to wrong, and 2 had no answer in both.

**Reading:**
- With search on, LoopCD makes no measurable difference to accuracy.
- It does not reduce how often the model searches.
- Search itself is the big lever: about 81% correct, against about 2% from memory.

## 5. Memory against prompt size

**Method:**
- One request per prompt size (num_ctx 32,768, one output token).
- The runner process's physical footprint, which includes GPU memory, was sampled every 0.4 s.
- "KV estimate" is the expected full-attention cache: 8 full-attention layer visits × K and V × 8 KV heads × 128 dims × 2 bytes, about 32 KiB per token.

| Prompt tokens | Stock: peak | Stock: after | LoopCD adaptive: peak | LoopCD adaptive: after | KV estimate |
|---|---|---|---|---|---|
| 1,148 | 24.7 GiB | 21.2 GiB | 23.4 GiB | 20.6 GiB | 0.04 GiB |
| 4,385 | 26.2 | 21.3 | 26.0 | 21.3 | 0.13 |
| 8,798 | 26.1 | 21.3 | 26.1 | 22.2 | 0.27 |
| 13,172 | 26.1 | 21.5 | 27.6 | 21.4 | 0.40 |
| 17,532 | 27.6 | 21.5 | 28.1 | 21.6 | 0.54 |
| 21,874 | 28.6 | 21.8 | 29.5 | 22.0 | 0.67 |
| 26,315 | 29.5 | 22.0 | 29.3 | 22.2 | 0.80 |

**Reading:**
- **The cache is small.** Memory kept after a request grows by only about 0.4–0.9 GiB up to 26k tokens, in line with the estimate.
- **Peaks come from prompt processing.** Memory rises 3–8 GiB above that while the prompt is processed, in fixed 2,048-token chunks, then drops back.
- **KV-cache quantization would save at most about 0.4 GiB** at this length, so it isn't worth doing here. Ollama's `OLLAMA_KV_CACHE_TYPE` doesn't apply to MLX models in any case.
- **LoopCD's extra memory is within measurement noise.**
- **Untested idea:** a smaller prefill chunk might lower the peaks.

## Conclusions

1. **Reproduced:** LoopCD clearly reduces hallucination in closed-book answers. Confident wrong answers fall by about two-thirds and the QA index rises by about 7 points, with no coding loss and no training.
2. **Cost:** decode speed drops by 26–44%. Fixed ω 0.5 gets most of the benefit for less of that cost.
3. **With search, LoopCD changes nothing measurable** except making answers about 12% slower.
4. **Suggestion:** use LoopCD where the model must answer from memory and a confident wrong answer is costly. Leave it off for search-first chat.

## Caveats

- These are single runs at small sample sizes (300 / 164 / 100). The closed-book difference in wrong answers is large; the HumanEval and search differences are within noise.
- Grading is automatic string matching.
- Hidden reasoning in `"none"` mode varies between configs. That is why empty answers were re-asked under the same rule for every config.
- **Stability:** the patched build once triggered a macOS GPU-driver kernel panic (`IOGPUGroupMemory`) when two requests overlapped. All tests ran one request at a time after that.

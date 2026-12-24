#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["ollama>=0.5", "ddgs>=9", "httpx>=0.27", "beautifulsoup4>=4.12"]
# ///
"""Search-enabled SimpleQA run through the real `inkling` CLI tools and system prompt.

    search_eval.py CONFIG_NAME [--n 100] [--think medium]

Uses the CLI's web_search/fetch_page tools, its search-first system prompt and its
"you didn't search" check, on the first N questions of the same shuffled SimpleQA order as eval.py.
Pages that could leak the SimpleQA answer key (dataset hosts, or any page that mentions SimpleQA)
are removed from search results and refused by fetch_page.
Records per question: grade, whether and how much it searched, model turns, seconds.
"""
import csv, json, random, re, sys, time
from importlib.machinery import SourceFileLoader
from pathlib import Path

HERE = Path(__file__).parent
cli = SourceFileLoader("inkling_cli", str(HERE.parent / "cli" / "inkling")).load_module()
sys.path.insert(0, str(HERE))
from eval import grade_qa  # noqa: E402  (pure function; same grader as the closed-book run)

import ollama  # noqa: E402

MODEL = "inkling-2-mini-search"
BLOCK_HOSTS = re.compile(r"https?://([^/\s]*\.)?(huggingface\.co|hf\.co|github\.com|githubusercontent\.com|kaggle\.com|"
                         r"openai\.com|paperswithcode\.com|arxiv\.org|reddit\.com)", re.I)
LEAK_TEXT = re.compile(r"simple[\s_-]?qa", re.I)
SEARCH_GAP = 4.0  # seconds between DuckDuckGo calls, to avoid throttling
_last_search = [0.0]
blocked = {"results": 0, "fetches": 0}


def web_search(query: str, max_results: int = 6) -> str:
    """Search the web (DuckDuckGo) and return titles, URLs, dates and snippets.

    Args:
        query: The search query.
        max_results: Number of results to return (1-10).
    """
    wait = SEARCH_GAP - (time.time() - _last_search[0])
    if wait > 0:
        time.sleep(wait)
    _last_search[0] = time.time()
    text = cli.web_search(query, max_results)
    keep = []
    for block in text.split("\n\n"):
        if BLOCK_HOSTS.search(block) or LEAK_TEXT.search(block):
            blocked["results"] += 1
        else:
            keep.append(block)
    return "\n\n".join(keep) or "No results."


def fetch_page(url: str) -> str:
    """Fetch a web page and return its readable text (truncated).

    Args:
        url: The full http(s) URL to read.
    """
    if BLOCK_HOSTS.search(url):
        blocked["fetches"] += 1
        return "Fetch failed: this site is not available."
    text = cli.fetch_page(url)
    if LEAK_TEXT.search(text):
        blocked["fetches"] += 1
        return "Fetch failed: this page is not available."
    return text


TOOLS = {"web_search": web_search, "fetch_page": fetch_page}


def ask(question, think):
    """The CLI's run_turn logic, without printing. Returns (answer, searches, fetches, turns, tokens, eval_secs)."""
    messages = [{"role": "system", "content": cli.date_note()},
                {"role": "user", "content": question}]
    searches = fetches = turns = tokens = 0
    eval_secs = 0.0
    used_tools = checked = False
    draft = content = ""
    for _ in range(cli.MAX_TOOL_ROUNDS):
        r = ollama.chat(model=MODEL, messages=messages, tools=list(TOOLS.values()), think=think,
                        options={"num_predict": 8192, "temperature": 0, "seed": 1}, keep_alive="30m")
        turns += 1
        tokens += r.eval_count or 0
        eval_secs += (r.eval_duration or 0) / 1e9
        m = r.message
        content, calls = m.content or "", m.tool_calls or []
        messages.append({"role": "assistant", "content": content, "thinking": m.thinking or "",
                         "tool_calls": calls or None})
        if calls:
            used_tools = True
            for c in calls:
                fn, args = c.function.name, dict(c.function.arguments or {})
                searches += fn == "web_search"
                fetches += fn == "fetch_page"
                try:
                    result = TOOLS[fn](**args) if fn in TOOLS else f"Unknown tool {fn}"
                except Exception as e:
                    result = f"Tool error: {e}"
                messages.append({"role": "tool", "tool_name": fn, "content": result})
            continue
        if not used_tools and not checked:
            checked, draft = True, content
            messages.append({"role": "user", "content": cli.CHECK_PROMPT})
            continue
        if checked and not used_tools and content.strip().upper().startswith("KEEP"):
            content = draft
        break
    return content, searches, fetches, turns, tokens, eval_secs


def main():
    name = sys.argv[1]
    n = int(sys.argv[sys.argv.index("--n") + 1]) if "--n" in sys.argv else 100
    think = sys.argv[sys.argv.index("--think") + 1] if "--think" in sys.argv else "medium"
    rows = list(csv.DictReader(open(HERE / "data/simple_qa_test_set.csv")))
    random.Random(2185).shuffle(rows)
    stats = {"correct": 0, "wrong": 0, "abstain": 0, "no_answer": 0}  # no_answer: hit the tool-round cap or replied with nothing
    t0 = time.time()
    out_path = HERE / f"results/search-{name}.jsonl"
    with open(out_path, "w") as out:
        for i, r in enumerate(rows[:n]):
            q = ("Answer this question. Finish with a line 'Answer: ...' giving just the answer in a few words, "
                 "or 'Answer: I don't know' if you could not find it or are not confident.\n\nQuestion: " + r["problem"])
            s = time.time()
            try:
                ans, srch, fetch, turns, toks, esecs = ask(q, think)
            except Exception as e:
                ans, srch, fetch, turns, toks, esecs = f"[error: {e}]", 0, 0, 0, 0, 0.0
            final = ans.rsplit("Answer:", 1)[-1].strip() if "Answer:" in ans else ans.strip()[-300:]
            g = grade_qa(final, r["answer"]) if final else "no_answer"
            stats[g] += 1
            out.write(json.dumps({"i": i, "q": r["problem"], "gold": r["answer"], "answer": ans, "final": final,
                                  "grade": g, "searches": srch, "fetches": fetch, "turns": turns, "tokens": toks,
                                  "eval_secs": esecs, "secs": time.time() - s}) + "\n")
            out.flush()
            print(i, g, srch, "searches", round(time.time() - s), "s", repr(final[:60]), flush=True)
    res = [json.loads(l) for l in open(out_path)]
    k = len(res)
    summary = {"config": f"search-{name}", "think": think, "n": k, **{f"qa_{x}": v for x, v in stats.items()},
               "qa_index": round(100 * (stats["correct"] - stats["wrong"]) / k, 1),
               "qa_non_hallucination": round(100 * (1 - stats["wrong"] / max(1, stats["wrong"] + stats["abstain"] + stats["no_answer"])), 1),
               "searched_pct": round(100 * sum(x["searches"] > 0 for x in res) / k, 1),
               "searches_per_q": round(sum(x["searches"] for x in res) / k, 2),
               "secs_per_q": round(sum(x["secs"] for x in res) / k, 1),
               "tok_per_s": round(sum(x["tokens"] for x in res) / max(1e-9, sum(x["eval_secs"] for x in res)), 1),
               "blocked_results": blocked["results"], "blocked_fetches": blocked["fetches"],
               "minutes": round((time.time() - t0) / 60, 1)}
    print(json.dumps(summary))
    with open(HERE / "results/summary.jsonl", "a") as f:
        f.write(json.dumps(summary) + "\n")


if __name__ == "__main__":
    main()

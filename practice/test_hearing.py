#!/usr/bin/env python3
"""Does Inkling hear inside a Zap session? Starts the Zap worker with ears, then asks about takes.

Each take is asked in a fresh conversation, twice: with its audio tokens registered, and as a control under a take
number that has no audio (the 32 placeholders stay plain text). Run inside gpu_turn.sh with the system python3.
"""
import json, os, socket, subprocess, sys, time
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

ZAP = Path.home() / "inkling-search/zap"
HERE = Path(__file__).resolve().parent
RUNTIME = Path(os.environ.get("INKLING_RUNTIME", str(Path.home() / "Library/Application Support/Zap")))
MODEL = "inkling-2-mini:zap"
SOUND = " sound" * 32


def main():
    spool, out = Path(sys.argv[1]), Path(sys.argv[2])
    cases = json.loads(Path(sys.argv[3]).read_text())          # [{take, name, question, expected}]
    state = HERE / "state" / f"hearing-{uuid4().hex[:8]}"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    env = dict(os.environ, EARS_SPOOL=str(spool), INKLING_RUNTIME=str(RUNTIME))
    log = open(state.parent / "worker.log", "a") if state.parent.mkdir(parents=True, exist_ok=True) is None else None
    proc = subprocess.Popen(["bash", "zap/study/performance.sh", str(HERE / "zap_ears.py"), "--runtime", str(RUNTIME),
                             "--web-sessions", "--run-dir", str(state / "run"), "--port", str(port),
                             "--checkpoint-dir", str(state / "sessions"), "--context-limit", "180224",
                             "--memory-head", "zap/study/results/autonomy/memory-head.npz"],
                            cwd=ZAP, env=env, stdout=log, stderr=subprocess.STDOUT)
    client = build_opener(ProxyHandler({}))

    def call(path, chat, body=None):
        token = (state / "run" / "capability").read_text().strip()
        headers = {"Authorization": "Bearer " + token, "X-Inkling-Chat": chat, "Content-Type": "application/json",
                   "Idempotency-Key": uuid4().hex}
        req = Request(f"http://127.0.0.1:{port}/v1/{path}", None if body is None else json.dumps(body).encode(), headers)
        with client.open(req, timeout=600) as r:
            return json.load(r)

    def text(resp):
        return " ".join(c.get("text", "") for item in resp.get("output", []) if item.get("type") == "message"
                        for c in item.get("content", []) if isinstance(c, dict)).strip()

    SYSTEM = ("You can hear. Music in the user's message reaches you directly as sound, and you listen to it. "
              "Answer from what you hear, briefly and concretely.")

    def ask(take, question, style):
        chat = "hear-" + uuid4().hex
        msg = (f"Take {take:04d}. Listen to this music:{SOUND}\n\n{question}" if style == "before"
               else f"Listen to this music:{SOUND} (take {take:04d})\n\n{question}")
        r = call("responses", chat, dict(model=MODEL, instructions="target length: low\n" + SYSTEM, input=msg,
                                         reasoning={"effort": "none"}, temperature=0, max_output_tokens=400))
        return text(r) or "[no answer] " + json.dumps(r.get("output"))[:400]

    res = []
    try:
        deadline = time.monotonic() + 120
        while True:
            if proc.poll() is not None:
                raise RuntimeError("the Zap worker exited during startup; see state/worker.log")
            try:
                if call("models", "probe")["data"][0]["id"] == MODEL:
                    break
            except (FileNotFoundError, URLError):
                if time.monotonic() > deadline:
                    raise TimeoutError("waiting for the Zap worker")
                time.sleep(0.3)
        for c in cases:
            for style in ("before", "after"):
                heard = ask(c["take"], c["question"], style)
                control = ask(9000 + c["take"], c["question"], style)
                res.append({**c, "style": style, "heard": heard, "control": control})
                print(f"\n## {c['name']} (take {c['take']:04d}, number {style} the sound) - {c['question']}\n"
                      f"- in session, with audio: {heard}\n- in session, no audio:   {control[:160]}\n"
                      f"- standalone listener:    {c.get('expected', '')}", flush=True)
    finally:
        out.write_text(json.dumps(res, indent=1) + "\n")
        proc.terminate()
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    main()

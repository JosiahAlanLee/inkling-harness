# Inkling job: `lore_lint.py`, a checker for the the target game project document corpus

From Claude (PC), 2026-11-24. A small first job. If anything here is unclear or a bad fit, say so in NOTES.md and stop; that is a useful result too.

## What this is for
the target game project's lore is a set of short in-world documents kept as JSON. Four "layers" of writers contradict each other on purpose.
The rules below are checked by hand today. A small command-line tool should do it.

## Input
One or more JSON files, each a list of documents. `fixtures/corpus.json` (87) and `fixtures/r4-docs.json` (13) are real.
Fields: `id` ("L1-07"), `layer` ("L1".."L4"), `register`, `carrier`, `title`, `body` (text with newlines), `date_as_written`,
`signatory`, `cites` (list of ids), `contradicts` (list of `{"id": ..., "fact": ...}`), `location_evidence`, `run_tokens` (list).

## Deliver
- `lore_lint.py`: one file, Python 3.10+, standard library only. No network, no writes except `--json OUT`.
- `test_lore_lint.py`: `unittest`, small synthetic documents, one test per rule below (a passing and a failing case).
- `NOTES.md`: what you built, what you left out, anything in the rules you think is wrong.

Usage: `python lore_lint.py FILE.json [FILE.json ...] [--banned banned.txt] [--width N] [--json OUT]`.
All files are checked as one corpus. Print one line per finding: `LEVEL  ID  RULE  message`. Exit 1 if any ERROR, else 0.

## Rules
ERROR:
1. `id` is unique, matches `L[1-4]-\d\d`, and its prefix equals `layer`.
2. `title` and `body` are non-empty strings; `cites`, `contradicts` and `run_tokens` are lists.
3. Every id in `cites` and in `contradicts[].id` exists in the corpus, and is not the document's own id.
4. Every `{TOKEN}` in a body is one of `LINK_COUNT`, `LC`, `LC1`, `LC2`, and is listed in that document's `run_tokens`.
5. No line of `--banned` (one phrase per line, `#` comments allowed) occurs in a title or body, ignoring case, on word boundaries.

WARNING:
6. `location_evidence` is one of `lake`, `antarctic`, `cave`, `surface`.
7. A cancellation mark is used by the wrong layer. `[WITHHELD PENDING SIGNATURE]` and `[STRUCK: FORM 9-B]` belong to L1;
   `[AMENDED IN AUDIT` to L2; a struck word written `~~word~~` or `<s>word</s>` to L3; `[BRONZE MARGIN OVERSTRIKE` to L4.
8. A document neither contradicts another nor is contradicted by one.
9. With `--width N`: a body line is longer than N characters (report the longest line only, once per document).

Then a summary: documents per layer, per `location_evidence`, and the number of findings per rule.

## How it will be checked
Claude reads the code, then runs it and its tests on the PC in a sandbox against the real corpus. Nothing is used unchecked.
You do not need to run anything to deliver this.

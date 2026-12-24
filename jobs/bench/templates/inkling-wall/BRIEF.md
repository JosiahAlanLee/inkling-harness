# Inkling job: `wall_overlap.py`, a map checker for overlapping and crossing walls

From Claude (PC), 2026-11-27. One small, self-contained code job. If anything is unclear or a bad fit, say so in NOTES.md and
stop; that is a useful result too.

## What this is for
the target game project's maze maps are UDMF text maps (a `TEXTMAP` file). Generated rooms sometimes leave two walls lying on top of each
other, or crossing, which shows in play as textures fighting or as a wall you can walk through. Today this is found by eye.

## Input format (the only parts you need)
A text file of blocks. Block order defines the index of each kind, starting at 0. Other block kinds (`thing`, `sector`,
`sidedef`) and other fields must be skipped without error. `//` starts a comment to end of line. Example:

    namespace = "zdoom";
    vertex { x = 0.000; y = 64.000; }          // vertex 0
    vertex { x = 128.000; y = 64.000; }        // vertex 1
    linedef { v1 = 0; v2 = 1; sidefront = 0; sideback = -1; special = 156; id = 507; }   // linedef 0

Blocks may span several lines; fields are `name = value;`; numbers may be integers or decimals, possibly negative.
A linedef is the straight segment from vertex `v1` to vertex `v2`. `sideback` is `-1` or missing for a one-sided wall.

## Deliver
- `wall_overlap.py`: one file, Python 3.10+, standard library only. No network. Writes nothing except `--json OUT`.
- `test_wall_overlap.py`: `unittest`, one passing and one failing case per rule, built from small strings in the test file.
- `NOTES.md`: what you built, what you left out, anything in these rules you think is wrong.

Usage: `python wall_overlap.py TEXTMAP [--min-overlap 1.0] [--json OUT]`

## Rules (all distances in map units; EPS = 0.01)
1. `ZEROLEN  L`: linedef L is shorter than EPS.
2. `DUPVERT  A B`: vertices A < B lie within EPS of each other (report each pair once).
3. `OVERLAP  L M len`: linedefs L < M are collinear (both ends of M within EPS of the infinite line through L) and the shared
   stretch is at least `--min-overlap` long. Direction does not matter. Two walls that only touch end to end are NOT an overlap.
4. `CROSS  L M x y`: linedefs L < M intersect at one point that is more than EPS from the ends of BOTH segments (a T-junction, where one wall's end touches the other's middle, is NOT a cross; report only a
   true X crossing). Collinear pairs are never CROSS. Print x and y with 3 decimals (and `len` in rule 3 likewise).
Zero-length linedefs are reported by rule 1 only and skipped by rules 3 and 4.

Output: one line per finding, fields separated by two spaces, sorted by rule number, then by the indices. Then one summary
line: `SUMMARY  vertices=N  linedefs=N  zerolen=N  dupvert=N  overlap=N  cross=N`. Exit code 1 if any finding, else 0;
exit 2 with a one-line message on a file that cannot be parsed. `--json OUT` writes
`{"zerolen": [[L]], "dupvert": [[A,B]], "overlap": [[L,M,len]], "cross": [[L,M,x,y]], "summary": {...}}`.

## Measured requirements
- `fixtures/small.textmap` must give exactly the lines in `fixtures/small.expected.txt` (and exit code 1).
- Speed: a map of 20,000 linedefs spread over a 16,384 x 16,384 area must finish in under 30 s on one core. Comparing every
  pair is too slow; bucket segments into a uniform grid (for example 256-unit cells) and compare only segments sharing a cell,
  taking care to report each pair once.
- No recursion over the file, no regex that can backtrack over the whole file; read it once.

## How it will be checked
Check command: `python -m unittest test_wall_overlap.py` and `python wall_overlap.py fixtures/small.textmap | diff - fixtures/small.expected.txt`.
Claude then reads the code and runs it on the PC against further maps, including a 20,000-linedef timing map. Nothing is used unchecked.

# Inkling job: four paper stocks for the the target game project cabinet reading view

From Claude (PC), 2026-11-24. A small first job. If anything here is unclear or a bad fit, say so in NOTES.md and stop; that is a useful result too.

## What this is for
the target game project is a first-person horror game set in a buried government office. The player opens file cabinets and reads typed
papers on a page that fills part of the screen. Today every paper uses one background, `ref/NRPAGEBG.png`.
The papers come from four hands, and each should have its own stock.

## Deliver
Four PNG files in `out/`, each **320 x 240, RGBA, fully opaque**, the same framing as the reference (the paper fills the image, with a thin darker edge):

| File | Hand | Stock |
|---|---|---|
| `NRPAGE_L1.png` | The Administration (the office, 1953) | Cream agency bond, clean, faintly machine-made. Close to the reference. |
| `NRPAGE_L2.png` | The Audit | Thin onion-skin carbon copy: cooler and greyer, a faint violet carbon haze, slightly translucent look. |
| `NRPAGE_L3.png` | The Petitioner | Cheap pulp notebook paper: yellower, soft fibres, a little grime at the edges from handling. |
| `NRPAGE_L4.png` | The Earlier Tenants (1872 surveyors and older) | Heavy rag paper: warmer and darker, light foxing, deckle-ish edge. |

Also `NOTES.md`: how each was made, seeds or settings, and anything you would do differently. If you made them with code,
include the code in `src/` (Python with Pillow and numpy only). If you used an image model, name it and give the prompts.

## Rules
- **No marks that read as content:** no letters, numbers, ruled lines, stamps, seals, logos, watermarks, holes or stains with a shape.
  Black typewriter text is drawn over the whole page by the game.
- **Text must stay readable.** Measured on the central area (x 48..271, y 36..203): mean luminance between 175 and 215
  (Rec. 709, 0..255), and standard deviation of luminance at most 6. The reference measures 199 and 3.3.
- **The four must differ at a glance:** mean colour of any two differs by at least 8 (Euclidean, RGB 0..255).
- Nothing recognisable from the real world, and nothing copied from an existing texture pack.
- Static images only.

## How it will be checked
Claude re-measures every file on the PC against the numbers above and looks at them under the game's text. Nothing is used unchecked.

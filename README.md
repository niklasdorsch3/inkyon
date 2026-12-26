# Inkyon

*Ink + canyon.* Turns a drawing into a 3D landscape you can print.

Give it a photo of a drawing. Dark parts become cliffs, pencil lines become ridges, and
winding tunnels run through the high ground. Everything is smooth and rounded, comes out
as one piece, and is designed to print **without supports**.

## What you need

- [uv](https://docs.astral.sh/uv/), which installs everything else by itself
- [OpenSCAD](https://openscad.org/), to turn the result into an STL
- A slicer, such as Cura

Cutting a subject out of a photo only works on a Mac. Drawings do not need a Mac.

## Use it

Put a JPEG in this folder and run:

```bash
uv run convert.py drawing.jpg
```

No drawing at hand? Try one from `examples/`:

```bash
uv run convert.py examples/input_4.jpeg --stand
```

This makes `output.scad`. Open it in OpenSCAD, press **F6**, then **F7** to save an STL.

| Option | What it does |
| --- | --- |
| *(no picture)* | Uses the newest JPEG in the folder |
| `--stand` | Adds a foot and a tree-like trunk, so the print can stand up |
| `--stand left` | Puts the foot on another side: `bottom`, `top`, `left` or `right` |
| `--subject` | Cuts out the main subject (the default for photos) |
| `--whole` | Uses the whole picture (the default for drawings) |

Put the picture before `--stand`.

## See how it works

Every run saves a picture of each step. Open `steps/progress.html` to follow your drawing
from paper to landscape.

Older results are never lost: each run first moves the previous `output.scad` to `archive/`.

## Printing tips

- Print it lying flat, just as it loads, even with `--stand`. Tip it up afterwards.
- Turn supports off, and use 0.2 mm layers for smooth curves.
- Add a small brim. For a standing print, use 3 or 4 walls.

The script checks every layer and warns you if something might need supports. With
`--stand`, it also works out how far the print can tilt before it falls over. These are
calculations, so look at the preview in your slicer too.

## Change the look

All sizes are at the top of `convert.py`. Good ones to try: `TERRAIN_HEIGHT`, `CLIFFS`,
`TUNNELS`, `EDGE_ROUNDING` and `TRUNK_WIDTH`.

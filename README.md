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

This is `examples/input_4.jpeg` with `--stand`, from drawing to finished model:

<table>
<tr>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_01_your_picture.png" alt="Your picture"><br><b>1. Your picture</b><br>This is the picture we start with.</td>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_02_find_what_stands_out.png" alt="Find what stands out"><br><b>2. Find what stands out</b><br>The computer looks for parts that differ from the background. Yellow stands out most, blue is background.</td>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_03_pick_the_marks.png" alt="Pick the marks"><br><b>3. Pick the marks</b><br>It keeps those parts and forgets the background. Strong marks are black and faint ones are grey.</td>
</tr>
<tr>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_04_plan_the_hills.png" alt="Plan the hills"><br><b>4. Plan the hills</b><br>The picture is blurred into soft hills. Yellow will be high and blue will be low.</td>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_05_cut_out_shapes.png" alt="Cut out shapes"><br><b>5. Cut out shapes</b><br>The marks become smooth shapes, like paper cut-outs. Darker shapes will stand taller.</td>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_06_build_the_hills.png" alt="Build the hills"><br><b>6. Build the hills</b><br>The hills become a solid 3D block.</td>
</tr>
<tr>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_07_add_the_marks.png" alt="Add the marks"><br><b>7. Add the marks</b><br>The marks are raised up out of the hills.</td>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_08_add_the_cliffs.png" alt="Add the cliffs"><br><b>8. Add the cliffs</b><br>The darkest parts become tall cliffs that lean outwards at the top.</td>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_09_remove_the_floor.png" alt="Remove the floor"><br><b>9. Remove the floor</b><br>The flat bottom is sliced off and the outside edge is trimmed to a curve. Low valleys become holes.</td>
</tr>
<tr>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_10_plan_the_tunnels.png" alt="Plan the tunnels"><br><b>10. Plan the tunnels</b><br>The computer looks for tall places where a tunnel fits. The red lines are the tunnels it chose.</td>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_11_add_the_stand.png" alt="Add the stand"><br><b>11. Add the stand</b><br>One side gets a wide foot. A trunk with branches grows from it to the middle, like a tree. It all prints lying down, together with the rest.</td>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_12_smooth_it_all.png" alt="Smooth it all"><br><b>12. Smooth it all</b><br>The tunnels are cut and every edge is rounded, a bit like sanding clay. This is the finished model.</td>
</tr>
<tr>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_13_look_underneath.png" alt="Look underneath"><br><b>13. Look underneath</b><br>The finished model from below, where you can see the tunnels.</td>
<td width="33%" valign="top"><img src="examples/input_4_steps/step_14_stand_it_up.png" alt="Stand it up"><br><b>14. Stand it up</b><br>After printing, tip it up onto its foot. It leans forwards a little, so it does not fall over backwards.</td>
</tr>
</table>

The same steps as a web page: [progress.html](examples/input_4_steps/progress.html). GitHub shows
its code, so download it and open it in your browser.

Every run makes this page for your own drawing, in `steps/progress.html`.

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

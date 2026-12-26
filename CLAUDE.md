# Abstract art → OpenSCAD

Converts a JPEG, either a drawing or a photo, into a 3D-printable `output.scad`.

## Rules

- To change the model, **only edit `convert.py`** and re-run it.
- **Keep this file up to date.** Whenever `convert.py` or the design wishes change, update `CLAUDE.md` in the same turn.
- Never hand-edit `output.scad`; it is generated and gets replaced on every run.
- Never edit or delete anything in `archive/`, or the user's JPEGs.

## Files

- `convert.py`: the converter. Tunable settings are constants at the top.
- `*.jpg` / `*.jpeg`: input drawings or photos, added by the user.
- `output.scad`: the latest result, a single mesh (`polyhedron`).
- `steps/`: a picture of each stage, plus `progress.html`, which explains them in order. Replaced on every run.
- `archive/`: previous results, named `output_<timestamp>.scad`.
- `examples/`: copies of the abstract drawings for the public GitHub repo. Only add pictures the user has approved, as copies without metadata: the originals contain GPS locations. The originals stay out of git.
- `examples/input_4_steps/`: the progress pictures and page for `examples/input_4.jpeg --stand`, shown in the README. Refresh them, and the README table, when a stage changes. GitHub Pages serves the page at https://niklasdorsch3.github.io/inkyon/examples/input_4_steps/progress.html, updated on every push to `main`.
- `README.md`: introduction for people who find the project on GitHub. Keep it in step with the options above.

## Running

```bash
uv run convert.py                # uses the most recently modified JPEG in this folder
uv run convert.py drawing.jpg    # uses a specific JPEG
uv run convert.py --subject      # cut out the main subject (default for photos)
uv run convert.py --whole        # use the whole picture (default for drawings)
uv run convert.py drawing.jpg --stand        # add a foot on the bottom side, so the print can stand up
uv run convert.py drawing.jpg --stand left   # foot on another side: bottom, top, left or right
```

Put the picture before `--stand`. `--stand` works for drawings and photos.

Dependencies are declared inside `convert.py`; `uv` installs them automatically.

## Design wishes

- Strongly 3D: an abstract landscape made from the drawing, not a flat relief.
- Smooth, canyon-like slopes. Curves instead of straight lines, and rounded edges everywhere.
- Overhangs and tunnels, but it must always print **without supports**.
- No bottom platform: the landscape itself stands on the print bed, as one connected piece.
- Not too detailed, and not too many polygons.
- An optional stand on one side, so the finished print can stand up. It is a flag, off by default. The foot connects to the centre of the model with an organic, tree-like trunk, and nothing else touches the foot.
- Photos: only the main subject, such as the dog. No shadows and no ground.

## Script behaviour

1. Move any existing `output.scad` into `archive/`. This always happens first.
2. Load the JPEG and separate what stands out from the background, ignoring uneven lighting. Rough texture, common in photos, is detected with `MAX_FAINT` and blurred away. With `--whole`, dark shadows count as part of the picture.
3. Choose how to build it. Rough texture everywhere means it is probably a photo.
   - **Photo:** `build_subject()` cuts out the main subject with macOS's built-in tool, so this only works on a Mac. It makes a rounded body with raised light areas and outward-leaning sides, then continues at step 6. Settings start with `SUBJECT_`.
   - **Drawing**, or no subject found: `build_landscape()` continues below.
4. Build the landscape. Darker parts of the drawing become higher:
   - **Terrain:** smooth slopes from the blurred shading.
   - **Ridges:** pencil marks that stand up from the slopes.
   - **Cliffs:** the darkest areas, curving outwards towards the top.
5. Trim it to a curved outer border and cut away the floor, leaving open gaps in the valleys.
6. Cut winding, arched tunnels through the high ground.
7. Round everything off, and limit every overhang to `MAX_OVERHANG`.
   - **Only with `--stand`** (settings start with `STAND_`, `TRUNK_`, `BRANCH_` and `SPINE_`): before the rounding, `add_stand()` adds a wide foot below that side, centred under the weight, with an open gap (`STAND_GAP`) so it never touches the drawing itself. `grow_trunk()` grows a curved trunk from the middle of the foot to the centre of the model, with up to two branches; branches are skipped where the landscape already reaches the foot. The model leans 5° forwards so its weight is over the foot. After the rounding, `weak_spots()` looks for parts that would snap, `spine()` thickens them, and the rounding is repeated. The sole is then cut flat. The script prints how far the print can tilt before it falls over.
8. Join separate islands with low bars, and drop tiny ones.
9. Write `output.scad`, and save the progress pictures to `steps/`.
10. Check every layer and warn if anything needs supports. Gaps under about 1.5 mm are allowed, because printers bridge them easily.

Smoothness versus polygon count is set by `EDGE_ROUNDING`, `OUTLINE_CURVE` and `POLYGON_ERROR`.

## Explaining things

- Use short, simple language without jargon, both in chat and in `steps/progress.html`.
- If a stage of the script changes, update its picture and its text (the `progress.add()` calls).

## When a new JPEG arrives

1. Look at the image.
2. Run the script, and check that it prints "Printable without supports" and no warnings.
3. Render the result with OpenSCAD and compare it with the drawing and the design wishes.
4. If it does not match, adjust `convert.py` and run it again.

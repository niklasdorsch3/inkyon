# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "opencv-python-headless", "shapely", "manifold3d", "scipy", "scikit-image",
#   "pyobjc-framework-Vision; sys_platform == 'darwin'",
#   "pyobjc-framework-Quartz; sys_platform == 'darwin'"]
# ///
"""Convert a JPEG drawing into output.scad.

Usage: uv run convert.py [picture.jpg] [--subject | --whole] [--stand [SIDE]]
Without a picture, the most recently modified JPEG in this folder is used.
--subject  cut out the main subject (the default for photos)
--whole    use the whole picture (the default for drawings)
--stand    add a foot, so the print can stand up. SIDE is the side of the picture it
           goes on: bottom (the default), top, left or right
"""

import argparse
import base64
import html
import shutil
import sys
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import shapely
import shapely.affinity
import shapely.ops
from manifold3d import CrossSection, Manifold, Mesh, OpType
from scipy import ndimage
from shapely import Polygon, unary_union
from skimage.measure import marching_cubes

# --- Model settings (mm) ---
MODEL_SIZE = 180.0      # longest side of the drawing
BASE_MARGIN = 5.0       # border around the drawing

# There is no plate: valleys shallower than this become open gaps.
VALLEY_CUT = 1.2
MIN_PIECE = 60.0        # mm^2; smaller loose islands are dropped
BRIDGE_WIDTH = 6.0      # bars on the print bed that join larger islands
BRIDGE_HEIGHT = 4.0

# Canyons: smooth slopes, higher where the drawing is darker.
TERRAIN_HEIGHT = 18.0
TERRAIN_GRID = 2.0      # smaller = smoother slopes, slower
TERRAIN_BLUR = 0.02     # smoothing, as a fraction of the image

# Curves: everything is rounded off, so there are no straight lines or sharp edges.
OUTLINE_CURVE = 1.8     # mm; how strongly outlines are smoothed into curves
EDGE_ROUNDING = 1.5     # mm; how strongly the finished solid is rounded
VOXEL = 0.7             # mm; working resolution of the rounding
POLYGON_ERROR = 0.15    # mm; larger = fewer polygons

# Ridges: pencil marks stand up from the slopes.
RIDGE_HEIGHT = 2.5
RIDGE_STEPS = 3         # flat steps a ridge takes as it climbs a slope

# Cliffs: the darkest areas, curving outwards towards the top.
# Each is (share of the picture that is lighter, height above the plate).
CLIFFS = [(0.92, 25.0), (0.975, 34.0)]
CLIFF_BLUR = 0.01
OVERHANG_HEIGHT = 12.0  # the part of each cliff that leans out
MAX_OVERHANG = 40.0     # degrees from vertical; above 45 needs supports

# Tunnels: winding, with arched roofs that need no supports.
TUNNELS = 5             # at most this many
TUNNEL_WIDTH = 8.0
TUNNEL_HEIGHT = 9.0
TUNNEL_ROOF_COVER = 2.5 # least material above a tunnel
TUNNEL_LENGTH = (10.0, 60.0)
TUNNEL_BENDS = (0.3, -0.3, 0.2, -0.2, 0.1, -0.1, 0.0)  # sideways, per length

# Subjects: a person, animal or thing cut out of a photo.
SUBJECT_EDGE = 11.0     # height at the outline, which leans outwards
SUBJECT_DOME = 13.0     # extra height in the middle of the body
SUBJECT_DETAIL = 8.0    # extra height of light areas, such as pale fur
SUBJECT_GRID = 1.0
SUBJECT_TUNNELS = 2

# Stand (only with --stand): a foot along one side. It prints flat with the
# rest; afterwards the finished print is tipped up onto it.
STAND_DEPTH = 45.0      # front to back when standing (height while printing)
STAND_WIDTH = (0.45, 60.0, 110.0)  # share of the model's width, least, most
STAND_THICKNESS = 8.0
STAND_SLOPE = 10.0      # how far the foot curves out into the landscape
STAND_LEAN = 5.0        # degrees forwards, to bring the weight over the foot
STAND_CONTACT = 200.0   # mm^2 of solid landscape needed to carry the weight;
                        # thinner tips beyond that are cut off
TRUNK_WIDTH = 13.0      # tree-like trunk from the foot to the centre of the model
TRUNK_ROOTS = 14.0      # extra width where it grows out of the foot
TRUNK_BEND = 0.15       # how much it curves, as a share of its length
BRANCH_WIDTH = 8.0
BRANCH_SPREAD = 0.32    # where the branches end, as a share of the foot's width
STAND_PUSH = 5.0        # N; a push at the top that the narrowest part must survive
STAND_STRESS = 10.0     # MPa; load the plastic may take, low because it is hollow
SPINE_WIDTH = 12.0      # rounded ridge that thickens parts that are too weak
SPINE_HEIGHT = 14.0
MIN_TIP_ANGLE = 8.0     # warn if it falls over when tilted by less than this

# --- Tracing settings ---
WORK_PIXELS = 2000      # longest image side while tracing
MIN_CONTRAST = 12.0     # smallest colour difference that counts as drawing
FAINT_CONTRAST = 9.0    # same, for faint lines against their surroundings
FAINT_WIDTH = 0.03      # widest faint line, as a fraction of the image
MAX_FAINT = 0.3         # more faint marks than this share means rough texture,
                        # as in a photo, so it is blurred away
LINE_GROW = 0.3         # mm; widens every line by this much on each side
MIN_WIDTH = 2.4         # mm; anything thinner is removed
MIN_GAP = 2.0           # mm; narrower gaps are filled
MIN_AREA = 30.0         # mm^2; smaller specks and holes are ignored
DETAIL = 0.1            # mm; accuracy of outlines before rounding

FOUNDATION = 2.0        # working floor, cut away at the end

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "output.scad"
ARCHIVE = HERE / "archive"
STEPS = HERE / "steps"    # pictures of each stage, replaced on every run


def archive_previous():
    ARCHIVE.mkdir(exist_ok=True)
    if not OUTPUT.exists():
        return
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")
    target = ARCHIVE / f"output_{stamp}.scad"
    shutil.move(OUTPUT, target)
    print(f"Archived previous output to archive/{target.name}")


def read_arguments():
    parser = argparse.ArgumentParser(description="Convert a JPEG into output.scad.")
    parser.add_argument("picture", nargs="?", type=Path)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--subject", dest="mode", action="store_const", const="subject")
    choice.add_argument("--whole", dest="mode", action="store_const", const="whole")
    parser.add_argument("--stand", nargs="?", const="bottom", metavar="SIDE",
                        choices=("bottom", "top", "left", "right"))
    return parser.parse_args()


def find_jpeg(path):
    if path:
        if not path.is_file():
            sys.exit(f"File not found: {path}")
        return path
    jpegs = [p for p in HERE.iterdir() if p.suffix.lower() in (".jpg", ".jpeg")]
    if not jpegs:
        sys.exit("No JPEG found. Add one to this folder and run again.")
    return max(jpegs, key=lambda p: p.stat().st_mtime)


def load_image(path):
    # imdecode applies the photo's EXIF rotation.
    image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        sys.exit(f"Could not read image: {path}")
    scale = WORK_PIXELS / max(image.shape[:2])
    method = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=method)


def estimate_paper(lab):
    """Fit a smooth surface to the paper, so uneven lighting is ignored."""
    h, w = lab.shape[:2]

    def terms(y, x):
        return np.stack([np.ones_like(x), x, y, x * x, x * y, y * y], axis=-1)

    y, x = np.mgrid[0:h:8, 0:w:8].astype(np.float32)
    samples = lab[::8, ::8].reshape(-1, 3)
    basis = terms(y.ravel() / h, x.ravel() / w)
    # Paper is assumed to be the lighter part of the picture.
    keep = samples[:, 0] >= np.median(samples[:, 0])
    for _ in range(6):
        fit = np.linalg.lstsq(basis[keep], samples[keep], rcond=None)[0]
        error = np.linalg.norm(samples - basis @ fit, axis=1)
        close = error < max(MIN_CONTRAST, 2.5 * np.median(error[keep]))
        if close.sum() < 100:
            break
        keep = close
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    return terms(y / h, x / w) @ fit.astype(np.float32)


def read_drawing(image):
    """Return (contrast with the paper, normal marks, all marks)."""
    smooth = cv2.GaussianBlur(image, (5, 5), 0)
    lab = cv2.cvtColor(smooth.astype(np.float32) / 255, cv2.COLOR_BGR2LAB)
    contrast = np.linalg.norm(lab - estimate_paper(lab), axis=2)
    levels = np.clip(contrast * 2, 0, 255).astype(np.uint8)
    otsu, _ = cv2.threshold(levels, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    normal = levels > max(otsu, MIN_CONTRAST * 2)

    # Faint lines are darker than the area right around them.
    size = int(max(image.shape[:2]) * FAINT_WIDTH) | 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    for softness in (2, 5, 8):
        light = cv2.GaussianBlur(lab[:, :, 0], (0, 0), softness)
        faint = cv2.morphologyEx(light, cv2.MORPH_BLACKHAT, kernel) > FAINT_CONTRAST
        if (faint & ~normal).mean() <= MAX_FAINT:
            break
    textured = softness > 2  # rough texture everywhere: probably a photo
    return contrast, normal, normal | faint, textured


def find_subject(image):
    """Mask of the main subject from macOS's own cut-out tool, or None."""
    try:
        import Quartz
        import Vision
        from Foundation import NSData
    except ImportError:
        print("Cutting out a subject only works on a Mac")
        return None
    data = cv2.imencode(".png", image)[1].tobytes()
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(
        NSData.dataWithBytes_length_(data, len(data)), None)
    request = Vision.VNGenerateForegroundInstanceMaskRequest.alloc().init()
    ok, _ = handler.performRequests_error_([request], None)
    if not ok or not request.results():
        return None
    found = request.results()[0]
    buffer, _ = found.generateScaledMaskForImageForInstances_fromRequestHandler_error_(
        found.allInstances(), handler, None)
    if buffer is None:
        return None
    Quartz.CVPixelBufferLockBaseAddress(buffer, 1)
    height = Quartz.CVPixelBufferGetHeight(buffer)
    width = Quartz.CVPixelBufferGetWidth(buffer)
    stride = Quartz.CVPixelBufferGetBytesPerRow(buffer)
    raw = Quartz.CVPixelBufferGetBaseAddress(buffer).as_buffer(height * stride)
    mask = np.frombuffer(raw, np.float32).reshape(height, -1)[:, :width] > 0.5
    Quartz.CVPixelBufferUnlockBaseAddress(buffer, 1)
    return mask if mask.any() else None


# --- Progress pictures ---

class Progress:
    """Saves a picture of each stage, and a page that explains them in order."""

    def __init__(self):
        self.steps = []

    def add(self, title, text, picture):
        if picture.dtype != np.uint8:
            picture = np.clip(picture, 0, 255).astype(np.uint8)
        scale = 900 / max(picture.shape[:2])
        picture = cv2.resize(picture, None, fx=scale, fy=scale,
                             interpolation=cv2.INTER_AREA)
        self.steps.append((title, text, cv2.imencode(".png", picture)[1].tobytes()))

    def save(self, source):
        STEPS.mkdir(exist_ok=True)
        for old in STEPS.glob("step_*.png"):
            old.unlink()
        cards = []
        for n, (title, text, png) in enumerate(self.steps, 1):
            name = title.lower().replace(" ", "_")
            (STEPS / f"step_{n:02d}_{name}.png").write_bytes(png)
            data = base64.b64encode(png).decode()
            cards.append(f'<figure><img alt="{html.escape(title)}" '
                         f'src="data:image/png;base64,{data}"><figcaption>'
                         f"<h2>{n}. {html.escape(title)}</h2>"
                         f"<p>{html.escape(text)}</p></figcaption></figure>")
        (STEPS / "progress.html").write_text(f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>From picture to 3D</title><style>
body {{ font: 16px/1.5 system-ui, sans-serif; margin: 0 auto; max-width: 1200px;
       padding: 32px 20px; background: #f6f4ef; color: #26231e; }}
main {{ display: grid; gap: 24px;
       grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); }}
figure {{ margin: 0; background: #fff; border-radius: 8px; overflow: hidden; }}
img {{ width: 100%; height: 420px; object-fit: contain; display: block; }}
figcaption {{ padding: 4px 18px 14px; }}
h2 {{ font-size: 18px; margin: 10px 0 4px; }} p {{ margin: 0; }}
</style></head><body><h1>From picture to 3D</h1>
<p>Made from {html.escape(source)}.</p><br><main>
{"".join(cards)}
</main></body></html>
""")


def heat(field):
    """Colour a field from dark blue (low) to yellow (high)."""
    top = max(float(np.percentile(field, 99.5)), 1e-6)
    return cv2.applyColorMap(np.clip(field / top * 255, 0, 255).astype(np.uint8),
                             cv2.COLORMAP_VIRIDIS)


def view(solid, turn=-25, tilt=50, width=700):
    """Draw a solid from an angle, with simple shading and a depth buffer."""
    mesh = solid.to_mesh()
    points = mesh.vert_properties[:, :3].astype(float)
    a, b = np.radians(turn), np.radians(tilt)
    spin = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    lean = np.array([[1, 0, 0], [0, np.cos(b), np.sin(b)], [0, -np.sin(b), np.cos(b)]])
    points = points @ (lean @ spin).T
    low, high = points.min(axis=0), points.max(axis=0)
    scale = (width - 40) / (high - low)[0]
    height = int((high - low)[1] * scale) + 40
    points = np.stack([(points[:, 0] - low[0]) * scale + 20,
                       (high[1] - points[:, 1]) * scale + 20, points[:, 2]], 1)
    tri = points[mesh.tri_verts]
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    # Undo the pixel scaling, and the flip from y pointing down in pictures.
    normal *= (-1, 1, -1 / scale)
    size = np.linalg.norm(normal, axis=1)
    light = np.array([-0.45, 0.35, 0.82])
    shade = 0.35 + 0.65 * np.clip(normal @ light / np.maximum(size, 1e-9), 0, 1)

    picture = np.full((height, width, 3), 255, np.float32)
    depth = np.full((height, width), -np.inf)
    for t, n, brightness in zip(tri, normal, shade):
        if n[2] <= 1e-9:
            continue  # faces away from the viewer
        x0, y0 = np.floor(t[:, :2].min(axis=0)).astype(int)
        x1, y1 = np.ceil(t[:, :2].max(axis=0)).astype(int) + 1
        x, y = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = t
        area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        v = ((x - ax) * (cy - ay) - (cx - ax) * (y - ay)) / area
        w = ((bx - ax) * (y - ay) - (x - ax) * (by - ay)) / area
        z = az + v * (bz - az) + w * (cz - az)
        spot = depth[y0:y1, x0:x1]
        hit = (v >= -1e-6) & (w >= -1e-6) & (v + w <= 1 + 1e-6) & (z > spot)
        spot[hit] = z[hit]
        picture[y0:y1, x0:x1][hit] = np.array([70, 165, 235]) * brightness
    return picture


def outline_picture(shapes, frame, paths=(), pixels_per_mm=5):
    """Shapes from above, higher ones darker, with tunnel routes in red."""
    w, h = (frame.plate * pixels_per_mm).astype(int)
    picture = np.full((h, w, 3), 255, np.uint8)

    def to_pixels(coords):
        flipped = np.array(coords) * (1, -1) + frame.plate / 2
        return np.round(flipped * pixels_per_mm).astype(np.int32)

    for n, (shape, _) in enumerate(shapes):
        tone = 215 - 150 * n / max(len(shapes) - 1, 1)
        for part in polygons_of(shape):
            rings = [to_pixels(ring.coords) for ring in (part.exterior, *part.interiors)]
            cv2.fillPoly(picture, rings, (tone,) * 3)
            cv2.polylines(picture, rings, True, (40, 40, 40), 1, cv2.LINE_AA)
    for path in paths:
        cv2.polylines(picture, [to_pixels(path.coords)], False, (40, 40, 220),
                      int(TUNNEL_WIDTH * pixels_per_mm / 2), cv2.LINE_AA)
    return picture


class Frame:
    """Converts between image pixels and model mm, centred on the origin."""

    def __init__(self, marks):
        count, _, stats, _ = cv2.connectedComponentsWithStats(marks.astype(np.uint8))
        speck = 0.5 * (max(marks.shape) / MODEL_SIZE) ** 2
        boxes = stats[1:][stats[1:, cv2.CC_STAT_AREA] >= speck]
        if not len(boxes):
            sys.exit("No drawing found. Try lowering MIN_CONTRAST.")
        low = boxes[:, :2].min(axis=0)
        high = (boxes[:, :2] + boxes[:, 2:4]).max(axis=0)
        self.mm = MODEL_SIZE / (high - low).max()
        self.centre = (low + high) / 2
        self.size = (high - low) * self.mm
        self.plate = self.size + 2 * BASE_MARGIN

    def to_mm(self, pixels):
        return (pixels - self.centre) * self.mm * (1, -1)  # image y points down

    def sample(self, field, x, y):
        px = (x / self.mm + self.centre[0]).astype(np.float32)
        py = (-y / self.mm + self.centre[1]).astype(np.float32)
        return cv2.remap(field.astype(np.float32), px, py, cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_REPLICATE)


def blur(field, fraction):
    return cv2.GaussianBlur(field, (0, 0), max(field.shape) * fraction)


def terrain_field(contrast):
    """Height above the plate for every pixel: flat valleys, smooth slopes."""
    soft = blur(contrast, TERRAIN_BLUR)
    low, high = np.percentile(soft, (15, 97))
    t = np.clip((soft - low) / max(high - low, MIN_CONTRAST), 0, 1)
    return TERRAIN_HEIGHT * t * t * (3 - 2 * t)


# --- Flat shapes ---

def polygons_of(shape):
    return [p for p in getattr(shape, "geoms", [shape])
            if p.geom_type == "Polygon" and p.area >= MIN_AREA]


def curve(ring):
    """Smooth a closed outline into a flowing curve."""
    line = shapely.LineString(ring.coords)
    count = max(int(line.length / 0.4), 12)
    points = shapely.get_coordinates(shapely.line_interpolate_point(
        line, np.linspace(0, line.length, count, endpoint=False)))
    return ndimage.gaussian_filter1d(points, OUTLINE_CURVE / 0.4, axis=0, mode="wrap")


def curved_border(frame):
    """A rounded outer shape, instead of the picture's straight edges."""
    t = np.linspace(0, 2 * np.pi, 240, endpoint=False)
    c, d = np.cos(t), np.sin(t)
    x = np.sign(c) * np.abs(c) ** 0.5 * frame.plate[0] / 2
    y = np.sign(d) * np.abs(d) ** 0.5 * frame.plate[1] / 2
    return Polygon(np.stack([x, y], 1))


def trace(mask, frame):
    """Turn a mask into smooth outlines in mm."""
    contours, tree = cv2.findContours(mask.astype(np.uint8), cv2.RETR_CCOMP,
                                      cv2.CHAIN_APPROX_NONE)
    shapes = []
    for i, contour in enumerate(contours):
        if tree[0][i][3] != -1 or len(contour) < 4:
            continue
        holes, child = [], tree[0][i][2]
        while child != -1:
            if len(contours[child]) >= 4:
                holes.append(frame.to_mm(contours[child][:, 0, :]))
            child = tree[0][child][0]
        shapes.append(Polygon(frame.to_mm(contour[:, 0, :]), holes).buffer(0))

    # Fill narrow gaps, drop thin slivers and round everything off.
    gap, width = MIN_GAP / 2, MIN_WIDTH / 2
    shape = unary_union(shapes).buffer(LINE_GROW + gap)
    shape = shape.buffer(-gap - width).buffer(width)
    shape = unary_union([
        Polygon(curve(p.exterior), [curve(h) for h in p.interiors
                                    if Polygon(h).area >= MIN_AREA]).buffer(0)
        for p in polygons_of(shape)])
    return shape.simplify(DETAIL).intersection(curved_border(frame))


def extrude(shape, bottom, top, flare=1.0):
    # Outlines run anticlockwise and holes clockwise, as CrossSection expects.
    parts = [shapely.geometry.polygon.orient(p) for p in polygons_of(shape)]
    rings = [np.array(r.coords)[:-1] for p in parts
             for r in (p.exterior, *p.interiors)]
    if not rings:
        return Manifold()
    section = CrossSection(rings)
    return Manifold.extrude(section, top - bottom, scale_top=(flare, flare)
                            ).translate((0, 0, bottom))


# --- Solids ---

def terrain_solid(field, frame, grid=TERRAIN_GRID):
    w, h = frame.plate
    nx, ny = (int(np.ceil(v / grid)) + 1 for v in (w, h))
    x, y = np.meshgrid(np.linspace(-w / 2, w / 2, nx), np.linspace(-h / 2, h / 2, ny))
    z = FOUNDATION + frame.sample(field, x, y)
    index = np.arange(nx * ny).reshape(ny, nx)
    a, b = index[:-1, :-1].ravel(), index[:-1, 1:].ravel()
    c, d = index[1:, 1:].ravel(), index[1:, :-1].ravel()
    faces = [np.stack([a, b, c], 1), np.stack([a, c, d], 1)]

    # Walls down to z = 0 and a flat bottom.
    rim = np.concatenate([index[0, :-1], index[:-1, -1],
                          index[-1, :0:-1], index[:0:-1, 0]])
    top = np.stack([x.ravel(), y.ravel(), z.ravel()], 1)
    floor = top[rim] * (1, 1, 0)
    low = np.arange(len(rim)) + len(top)
    rim2, low2 = np.roll(rim, -1), np.roll(low, -1)
    middle = np.full(len(rim), len(top) + len(rim))
    faces += [np.stack([rim, low, low2], 1), np.stack([rim, low2, rim2], 1),
              np.stack([low2, low, middle], 1)]
    points = np.vstack([top, floor, [[0, 0, 0]]])
    return Manifold(Mesh(points.astype(np.float32),
                         np.vstack(faces).astype(np.uint32)))


def ridge_solids(marks, normal, field, frame):
    """Marks as flat-topped walls, stepping up where the slope climbs."""
    steps = np.linspace(0, TERRAIN_HEIGHT, RIDGE_STEPS + 1)
    solids = []
    for low, high in zip(steps, steps[1:]):
        mask = marks if low == 0 else normal & (field > low)
        top = FOUNDATION + high + RIDGE_HEIGHT
        if low == 0:
            top = FOUNDATION + high / 2 + RIDGE_HEIGHT
        solids.append((trace(mask, frame), top))
    return solids


def cliff_shapes(contrast, frame):
    dark = blur(contrast, CLIFF_BLUR)
    return [(trace(dark > max(np.quantile(dark, share), MIN_CONTRAST), frame),
             FOUNDATION + height) for share, height in CLIFFS]


def cliff_solid(shape, top, slices=8):
    """Walls that curve outwards towards the top."""
    edges = np.linspace(0, 1, slices + 1)
    # A parabola: vertical at the bottom, MAX_OVERHANG at the top.
    leans = OVERHANG_HEIGHT * np.tan(np.radians(MAX_OVERHANG)) * edges ** 2 / 2
    heights = top - OVERHANG_HEIGHT * (1 - edges)
    solid = Manifold()
    for part in polygons_of(shape):
        cx, cy = part.centroid.coords[0]
        local = shapely.affinity.translate(part, -cx, -cy)
        reach = np.linalg.norm(np.array(local.exterior.coords), axis=1).max()
        # Scaling moves every point by at most `lean`, which limits the angle.
        scales = 1 + leans / reach
        piece = extrude(local, 0, heights[0])
        for i in range(slices):
            section = shapely.affinity.scale(local, scales[i], scales[i],
                                             origin=(0, 0))
            piece += extrude(section, heights[i], heights[i + 1],
                             scales[i + 1] / scales[i])
        solid += piece.translate((cx, cy, 0))
    return solid


def tunnel_paths(field, shapes, frame, border, most=TUNNELS):
    """Find winding routes through high ground that open at both ends."""
    w, h = frame.plate
    xs, ys = np.arange(-w / 2, w / 2, 1.0), np.arange(-h / 2, h / 2, 1.0)
    x, y = np.meshgrid(xs, ys)
    ground = FOUNDATION + frame.sample(field, x, y)
    for shape, top in shapes:
        ground = np.where(shapely.contains_xy(shape, x, y),
                          np.maximum(ground, top), ground)
    ground = np.where(shapely.contains_xy(border, x, y), ground, 0)

    floor = FOUNDATION + VALLEY_CUT  # tunnels stand on the print bed
    needed = floor + TUNNEL_HEIGHT + TUNNEL_ROOF_COVER
    # Lowest ground over the tunnel's width: that decides the roof cover.
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(TUNNEL_WIDTH) + 1,) * 2)
    cover = cv2.erode(ground.astype(np.float32), disc)
    daylight = floor + 2.0

    distance = np.arange(0, TUNNEL_LENGTH[1], 1.0)

    def walk(px, py, dx, dy):
        i = np.round(px + dx * distance).astype(int)
        j = np.round(py + dy * distance).astype(int)
        inside = (i >= 0) & (i < len(xs)) & (j >= 0) & (j < len(ys))
        z = np.where(inside, ground[j.clip(0, len(ys) - 1), i.clip(0, len(xs) - 1)], 0)
        n = int(np.argmax(z < daylight)) if (z < daylight).any() else None
        if n is None:
            return None
        roofed = cover[j[:n].clip(0, len(ys) - 1), i[:n].clip(0, len(xs) - 1)]
        return n, int((roofed >= needed).sum())

    routes = []
    for j in range(0, len(ys), 3):
        for i in range(0, len(xs), 3):
            if cover[j, i] < needed:
                continue
            for angle in np.radians(np.arange(0, 180, 15)):
                dx, dy = np.cos(angle), np.sin(angle)
                ahead, back = walk(i, j, dx, dy), walk(i, j, -dx, -dy)
                if ahead is None or back is None:
                    continue
                length, roofed = ahead[0] + back[0], ahead[1] + back[1]
                if TUNNEL_LENGTH[0] <= length <= TUNNEL_LENGTH[1] and roofed >= 6:
                    start = np.array([xs[i] - dx * back[0], ys[j] - dy * back[0]])
                    end = np.array([xs[i] + dx * ahead[0], ys[j] + dy * ahead[0]])
                    routes.append((roofed / length, roofed, angle, start, end))
    routes.sort(key=lambda r: r[0] * min(r[1], 25), reverse=True)

    def bend(start, end):
        """The most strongly curved version that keeps its roof."""
        along = end - start
        side = np.array([-along[1], along[0]])
        t = np.linspace(0, 1, 40)[:, None]
        for amount in TUNNEL_BENDS:
            path = start + along * t + side * amount * np.sin(np.pi * t)
            i = np.round(path[:, 0] - xs[0]).astype(int).clip(0, len(xs) - 1)
            j = np.round(path[:, 1] - ys[0]).astype(int).clip(0, len(ys) - 1)
            if (cover[j, i] >= needed).mean() >= 0.45:
                break
        return shapely.LineString(path)

    chosen = []
    for _, _, _, start, end in routes:
        line = bend(start, end)
        if all(line.distance(other) >= TUNNEL_WIDTH * 2 for other in chosen):
            chosen.append(line)
        if len(chosen) == most:
            break
    return chosen


def round_off(solid, tunnels):
    """Cut the tunnels, round every edge, and keep it printable."""
    low_x, low_y, _, high_x, high_y, top = solid.bounding_box()
    pad = 4 * VOXEL
    xs = np.arange(low_x - pad, high_x + pad, VOXEL)
    ys = np.arange(low_y - pad, high_y + pad, VOXEL)
    zs = np.arange(VOXEL / 2, top + pad, VOXEL)
    x, y = np.meshgrid(xs, ys)
    away = np.full(x.shape, np.inf)
    for path in tunnels:
        away = np.minimum(away, shapely.distance(path, shapely.points(x, y)))

    fine = 3  # draw each layer enlarged, so its edges are accurate
    layers = []
    for z in zs:
        image = np.zeros((len(ys) * fine, len(xs) * fine), np.uint8)
        rings = [np.round(((np.array(ring) - (xs[0], ys[0])) / VOXEL + 0.5)
                          * fine * 16 - 8).astype(np.int32)
                 for ring in solid.slice(z).to_polygons() if len(ring) >= 3]
        if rings:
            cv2.fillPoly(image, rings, 255, shift=4)
        layer = cv2.resize(image, (len(xs), len(ys)),
                           interpolation=cv2.INTER_AREA) / np.float32(255)
        arch = np.sqrt(max(0, 1 - (z / TUNNEL_HEIGHT) ** 2)) * TUNNEL_WIDTH / 2
        layers.append(layer * np.clip((away - arch) / VOXEL + 0.5, 0, 1)
                      if arch else layer)
    # Repeat the lowest layer downwards, so the bottom edge stays flat.
    below = 4
    field = np.stack([layers[0]] * below + layers).astype(np.float32)
    field = ndimage.gaussian_filter(field, EDGE_ROUNDING / VOXEL, mode="nearest")

    # Each layer may reach at most MAX_OVERHANG past the one below it.
    reach = np.tan(np.radians(MAX_OVERHANG))
    angles = np.arange(0, 2 * np.pi, np.pi / 8)
    h, w = field.shape[1:]
    for k in range(1, len(field)):
        limit = field[k - 1]
        for a in angles:
            move = np.float32([[1, 0, reach * np.cos(a)], [0, 1, reach * np.sin(a)]])
            limit = np.maximum(limit, cv2.warpAffine(field[k - 1], move, (w, h)))
        field[k] = np.minimum(field[k], limit)

    points, faces, _, _ = marching_cubes(np.pad(field, 1), 0.5)
    points = (points[:, ::-1] - 1) * VOXEL + (xs[0], ys[0], zs[0] - below * VOXEL)
    mesh = Mesh(points.astype(np.float32), faces.astype(np.uint32))
    solid = Manifold(mesh)
    if solid.volume() < 0:
        solid = Manifold(Mesh(points.astype(np.float32),
                              faces[:, ::-1].astype(np.uint32)))
    return solid.simplify(POLYGON_ERROR)


def subject_field(image, mask, frame):
    """Height above the bed: a rounded body, with light areas raised."""
    # Distance to the outline makes the middle of the body highest.
    inside = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)
    dome = np.sqrt(np.clip(inside / np.percentile(inside[mask], 98), 0, 1))
    dome = cv2.GaussianBlur(dome, (0, 0), 3 / frame.mm)

    light = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)[:, :, 0].astype(np.float32)
    # Fill the background with the nearest subject colour, so edges stay clean.
    near = ndimage.distance_transform_edt(~mask, return_distances=False,
                                          return_indices=True)
    light = cv2.GaussianBlur(light[tuple(near)], (0, 0), 0.8 / frame.mm)
    low, high = np.percentile(light[mask], (5, 98))
    detail = np.clip((light - low) / max(high - low, 1), 0, 1) ** 0.7
    field = SUBJECT_EDGE + SUBJECT_DOME * dome + SUBJECT_DETAIL * detail
    return field[tuple(near)]


def leaning_outline(shape):
    """The outline as walls that curve outwards up to SUBJECT_EDGE."""
    lean = OVERHANG_HEIGHT * np.tan(np.radians(MAX_OVERHANG)) / 2
    solid = Manifold()
    for part in polygons_of(shape):
        centre = part.centroid.coords[0]
        reach = np.linalg.norm(np.array(part.exterior.coords) - centre, axis=1).max()
        scale = 1 + lean / reach
        top = FOUNDATION + VALLEY_CUT + OVERHANG_HEIGHT
        solid += cliff_solid(part, top)
        solid += extrude(shapely.affinity.scale(part, scale, scale, origin=centre),
                         top, 200)
    return solid


def build_subject(image, mask, progress, stand):
    # Zoom in on the subject.
    y, x = np.where(mask)
    pad = 20
    box = (slice(max(y.min() - pad, 0), y.max() + pad),
           slice(max(x.min() - pad, 0), x.max() + pad))
    scale = WORK_PIXELS / max(image[box].shape[:2])
    image = cv2.resize(image[box], None, fx=scale, fy=scale,
                       interpolation=cv2.INTER_CUBIC)
    mask = cv2.resize(mask[box].astype(np.float32), image.shape[1::-1],
                      interpolation=cv2.INTER_CUBIC) > 0.5
    progress.add("Cut it out", "The computer finds the main subject and throws away "
                 "the ground and the shadows.", np.where(mask[..., None], image, 255))

    frame = Frame(mask)
    outline = trace(mask, frame)
    field = subject_field(image, mask, frame)
    progress.add("Plan the heights", "The middle of the body is highest, and light "
                 "fur is raised. Yellow is high and blue is low.",
                 heat(np.where(mask, field - SUBJECT_EDGE + 2, 0)))
    level = FOUNDATION + VALLEY_CUT
    solid = terrain_solid(field + VALLEY_CUT, frame, SUBJECT_GRID)
    progress.add("Build the shape", "The heights become a solid 3D block.", view(solid))
    solid ^= leaning_outline(outline)
    solid = solid.trim_by_plane((0, 0, 1), level).translate((0, 0, -level))
    progress.add("Trim the outline", "Everything outside the subject is cut away. The "
                 "sides lean outwards a little.", view(solid))
    tunnels = tunnel_paths(field, [], frame, outline, SUBJECT_TUNNELS)
    progress.add("Plan the tunnels", "The computer looks for tall places where a "
                 "tunnel fits. The red lines are the tunnels it chose.",
                 outline_picture([(outline, 0)], frame, tunnels))
    return finish(solid, tunnels, progress, stand)


def build(image, mode, progress, stand):
    progress.add("Your picture", "This is the picture we start with.", image)
    contrast, normal, marks, textured = read_drawing(image)
    if mode == "subject" or (mode is None and textured):
        mask = find_subject(image)
        if mask is not None:
            print("Using only the main subject (--whole uses the whole picture)")
            return build_subject(image, mask, progress, stand)
        print("No clear subject found, so using the whole picture")
    return build_landscape(contrast, normal, marks, progress, stand)


def build_landscape(contrast, normal, marks, progress, stand):
    progress.add("Find what stands out", "The computer looks for parts that differ from "
                 "the background. Yellow stands out most, blue is background.",
                 heat(contrast))
    progress.add("Pick the marks", "It keeps those parts and forgets the background. Strong "
                 "marks are black and faint ones are grey.",
                 np.where(normal, 0, np.where(marks, 150, 255)))
    frame = Frame(marks)
    field = terrain_field(contrast)
    ridges = ridge_solids(marks, normal, field, frame)
    cliffs = cliff_shapes(contrast, frame)
    progress.add("Plan the hills", "The picture is blurred into soft hills. Yellow "
                 "will be high and blue will be low.", heat(field))
    progress.add("Cut out shapes", "The marks become smooth shapes, like paper "
                 "cut-outs. Darker shapes will stand taller.",
                 outline_picture(ridges + cliffs, frame))

    solid = terrain_solid(field, frame)
    progress.add("Build the hills", "The hills become a solid 3D block.", view(solid))
    for shape, top in ridges:
        solid += extrude(shape, 0, top)
    progress.add("Add the marks", "The marks are raised up out of the hills.",
                 view(solid))
    for shape, top in cliffs:
        solid += cliff_solid(shape, top)
    progress.add("Add the cliffs", "The darkest parts become tall cliffs that lean "
                 "outwards at the top.", view(solid))
    solid ^= extrude(curved_border(frame), -1, 200)
    # Cut the floor away, so the landscape itself stands on the print bed.
    level = FOUNDATION + VALLEY_CUT
    solid = solid.trim_by_plane((0, 0, 1), level).translate((0, 0, -level))
    progress.add("Remove the floor", "The flat bottom is sliced off and the outside "
                 "edge is trimmed to a curve. Low valleys become holes.", view(solid))
    tunnels = tunnel_paths(field, ridges + cliffs, frame, curved_border(frame))
    progress.add("Plan the tunnels", "The computer looks for tall places where a "
                 "tunnel fits. The red lines are the tunnels it chose.",
                 outline_picture(ridges + cliffs, frame, tunnels))
    return finish(solid, tunnels, progress, stand)


def centre_of_gravity(solid):
    mesh = solid.to_mesh()
    a, b, c = mesh.vert_properties[:, :3].astype(float)[mesh.tri_verts.T]
    volume = np.einsum("ij,ij->i", a, np.cross(b, c))
    return (a + b + c).T @ volume / (4 * volume.sum())


def strand(start, end, width, roots, bend):
    """A curved, tapering branch lying on the print bed. Returns (solid, outline,
    points along its middle)."""
    start, end = np.array(start, float), np.array(end, float)
    along = end - start
    side = np.array([-along[1], along[0]]) * bend
    t = np.linspace(0, 1, 40)[:, None]
    # It leaves straight up from the foot, then swings over to its end.
    first = start + (0, 0.45 * np.linalg.norm(along)) + side
    second = end - along * 0.3 - side
    points = ((1 - t) ** 3 * start + 3 * (1 - t) ** 2 * t * first
              + 3 * (1 - t) * t ** 2 * second + t ** 3 * end)
    t = t[:, 0]
    # Wide roots, a slimmer middle, and a slightly wider end.
    radius = (width + roots * (1 - t) ** 4 + 0.35 * width * t ** 4) / 2

    def outline(z):
        # The cross-section is a tall dome, so it needs no supports.
        half = radius * np.sqrt(np.clip(1 - (z / (1.7 * radius)) ** 2, 0, 1))
        links = [unary_union([shapely.Point(a).buffer(ra), shapely.Point(b).buffer(rb)])
                 .convex_hull for a, b, ra, rb in
                 zip(points, points[1:], half, half[1:]) if min(ra, rb) > 0.2]
        return unary_union(links) if links else Polygon()

    solid = Manifold()
    for z in np.arange(0, 1.7 * radius.max(), 1.0):
        shape = outline(z)
        if not shape.is_empty:
            solid += extrude(shape, z, z + 1.01)
    return solid, outline(0), points


def grow_trunk(solid, sole, left, right):
    """A trunk with two branches, from the foot to the centre of the landscape."""
    ground = unary_union([footprint(p) for p in solid.decompose()])
    ground = ground.intersection(shapely.box(-1e4, sole, 1e4, 1e4))
    firm = ground.buffer(-2.5)
    if firm.is_empty:
        firm = ground
    centre = centre_of_gravity(solid.trim_by_plane((0, 1, 0), sole))[:2]
    foot_top = sole + STAND_THICKNESS
    middle = (left + right) / 2
    # End inside solid ground, not in an open gap.
    end = shapely.ops.nearest_points(firm, shapely.Point(centre))[0].coords[0]
    if end[1] < foot_top + TRUNK_WIDTH:
        return Manifold(), Polygon()
    bend = TRUNK_BEND if end[0] <= middle else -TRUNK_BEND
    trunk, outline, points = strand((middle, foot_top - 3), end, TRUNK_WIDTH,
                                    TRUNK_ROOTS, bend)
    outlines = [outline]
    fork = points[len(points) // 4]
    for direction in (-1, 1):
        x = middle + direction * BRANCH_SPREAD * (right - left)
        above = firm.intersection(shapely.LineString([(x, foot_top), (x, 1e4)]))
        if above.is_empty:
            continue
        y = above.bounds[1]
        # Skip it if the landscape already reaches the foot there.
        if y < fork[1] + BRANCH_WIDTH or ground.distance(
                shapely.Point(x, foot_top)) < BRANCH_WIDTH:
            continue
        branch, outline, _ = strand(fork, (x, y + 2), BRANCH_WIDTH, 5.0,
                                    direction * TRUNK_BEND)
        trunk += branch
        outlines.append(outline)
    return trunk, unary_union(outlines)


def add_stand(solid, tunnels):
    """Add a foot along the lowest y. Returns (solid, tunnels, y of the sole)."""
    # Specks that will be dropped later must not carry the foot.
    solid = Manifold.batch_boolean(
        [p for p in solid.decompose() if footprint(p).area >= MIN_PIECE], OpType.Add)
    low_x, low_y, _, high_x, high_y, _ = solid.bounding_box()
    upright = solid.rotate((90, 0, 0))  # y becomes z
    for contact in np.arange(low_y + 1, (low_y + high_y) / 2, 1.0):
        if upright.slice(contact).area() >= STAND_CONTACT:
            break
    else:
        print("WARNING: no solid place for the stand; try another --stand side")
        contact = low_y + 1
    x0, _, x1, _ = upright.slice(contact).bounds()
    # The foot overlaps the landscape, and its sole is just outside it.
    sole = contact - STAND_THICKNESS / 2

    share, least, most = STAND_WIDTH
    width = np.clip(share * (high_x - low_x), least, most)
    middle = centre_of_gravity(solid.trim_by_plane((0, 1, 0), sole))[0]
    left = min(middle - width / 2, x0)
    right = max(middle + width / 2, x1)
    lean = np.tan(np.radians(STAND_LEAN))
    foot, step, shapes = Manifold(), 1.0, []
    for z in np.arange(0, STAND_DEPTH, step):
        t = (z + step / 2) / STAND_DEPTH
        half = (right - left) / 2 * (1 - t ** 4) ** 0.25
        slope = STAND_SLOPE * max(0, 1 - 2 * t) ** 2
        # It starts below the sole, and is cut off flat after the rounding.
        shape = shapely.box((left + right) / 2 - half, sole - 4 + z * lean,
                            (left + right) / 2 + half,
                            sole + STAND_THICKNESS + slope + z * lean)
        shapes.append(shape)
        foot += extrude(shape, z, z + step + 0.01)
    trunk, outline = grow_trunk(solid, sole, left, right)
    shapes.append(outline)
    return solid + foot + trunk, avoid(tunnels, unary_union(shapes)), sole


def weak_spots(solid, sole):
    """Points (x, y) where the standing print could snap if it is pushed."""
    _, _, _, _, high_y, _ = solid.bounding_box()
    upright = solid.rotate((90, 0, 0))  # y becomes z, and z becomes -y
    grid, step, sections = 0.4, 2.0, []
    for y in np.arange(sole + STAND_THICKNESS, high_y, step):
        shape = footprint(upright, y)
        if shape.is_empty:
            continue
        x0, y0, x1, y1 = shape.bounds
        x, z = np.meshgrid(np.arange(x0, x1, grid) + grid / 2,
                           np.arange(y0, y1, grid) + grid / 2)
        z = z[shapely.contains_xy(shape, x, z)]
        if not len(z):
            continue
        off = z - z.mean()
        bend = (off ** 2).sum() * grid ** 2 / max(np.abs(off).max(), grid)
        widest = max(getattr(shape, "geoms", [shape]), key=lambda p: p.area)
        sections.append((y, widest.centroid.x, shape.area, bend))
    volume = np.array([area for _, _, area, _ in sections])
    above = np.cumsum(volume[::-1])[::-1] / volume.sum()
    # Small tips at the top carry nothing, so they may stay thin.
    return [(x, y) for (y, x, _, bend), share in zip(sections, above)
            if share > 0.1 and bend * STAND_STRESS < STAND_PUSH * (high_y - y)]


def spine(spots):
    """A low rounded ridge along the weak spots, running on into solid ground."""
    groups = [[spots[0]]]
    for spot in spots[1:]:
        if spot[1] - groups[-1][-1][1] > 12:
            groups.append([])
        groups[-1].append(spot)
    solid, shapes = Manifold(), []
    for group in groups:
        x, y = np.array(group).T
        x = ndimage.gaussian_filter1d(x, 2, mode="nearest")
        ends = 10.0
        path = shapely.LineString(np.c_[np.r_[x[0], x, x[-1]],
                                        np.r_[y[0] - ends, y, y[-1] + ends]])
        for z in np.arange(0, SPINE_HEIGHT, 1.0):
            half = SPINE_WIDTH / 2 * np.sqrt(1 - (z / SPINE_HEIGHT) ** 2)
            solid += extrude(path.buffer(half), z, z + 1.01)
        shapes.append(path.buffer(SPINE_WIDTH / 2))
    return solid, unary_union(shapes)


def avoid(tunnels, shape):
    """Keep tunnels out of a shape, and drop those that become too short."""
    shape = shape.buffer(TUNNEL_WIDTH / 2 + 2)
    return [t for t in (path.difference(shape) for path in tunnels)
            if t.length > TUNNEL_LENGTH[0]]


def sole_plane(sole):
    lean = np.radians(STAND_LEAN)
    return (0.0, float(np.cos(lean)), float(-np.sin(lean))), float(sole * np.cos(lean))


def tip_angle(solid, sole):
    """How many degrees the standing print can tilt before it falls over."""
    normal, offset = sole_plane(sole)
    points = solid.to_mesh().vert_properties[:, :3].astype(float)
    front = np.array([0, -normal[2], normal[1]])
    on_sole = points[np.abs(points @ normal - offset) < 0.1]
    contact = shapely.MultiPoint(np.c_[on_sole[:, 0], on_sole @ front]).convex_hull
    centre = centre_of_gravity(solid)
    weight = shapely.Point(centre[0], centre @ front)
    if not contact.contains(weight):
        return 0.0
    return float(np.degrees(np.arctan2(contact.exterior.distance(weight),
                                       centre @ normal - offset)))


def standing(solid):
    return solid.rotate((90 + STAND_LEAN, 0, 0))


def finish(solid, tunnels, progress, stand):
    if stand:
        # Turn the model so the chosen side is at the front of the print bed.
        turn = {"bottom": 0, "left": 90, "top": 180, "right": -90}[stand]
        solid = solid.rotate((0, 0, turn))
        tunnels = [shapely.affinity.rotate(t, turn, origin=(0, 0)) for t in tunnels]
        solid, tunnels, sole = add_stand(solid, tunnels)
        progress.add("Add the stand", "One side gets a wide foot. A trunk with "
                     "branches grows from it to the middle, like a tree. It all prints "
                     "lying down, together with the rest.", view(solid))
    rounded = round_off(solid, tunnels)
    if stand:
        for _ in range(3):
            spots = weak_spots(rounded, sole)
            if not spots:
                break
            print("Thickening a part that is too weak to stand on")
            ridge, shape = spine(spots)
            solid, tunnels = solid + ridge, avoid(tunnels, shape)
            rounded = round_off(solid, tunnels)
        else:
            if weak_spots(rounded, sole):
                print("WARNING: a narrow part may snap; try another --stand side")
        rounded = rounded.trim_by_plane(*sole_plane(sole))
    solid = rounded

    for nudge in np.arange(0, 0.5, 0.05):
        cut = solid.trim_by_plane((0, 0, 1), nudge).translate((0, 0, -nudge))
        result, bridges = join_pieces(cut)
        if is_closed(result):
            break
    else:
        print("WARNING: the mesh has open edges; the slicer may need to repair it")
    progress.add("Smooth it all", "The tunnels are cut and every edge is rounded, a "
                 "bit like sanding clay. This is the finished model.", view(result))
    progress.add("Look underneath", "The finished model from below, where you can "
                 "see the tunnels.", view(result, turn=0, tilt=180))
    if stand:
        progress.add("Stand it up", "After printing, tip it up onto its foot. It leans "
                     "forwards a little, so it does not fall over backwards.",
                     view(standing(result), turn=-25, tilt=75))
        angle = tip_angle(result, sole)
        print(f"Stands on its {stand} side, and can tilt {angle:.0f} degrees "
              "before it falls over")
        if angle < MIN_TIP_ANGLE:
            print("WARNING: it may fall over; try another --stand side")
    return result, len(tunnels), bridges


def rounded_mesh(solid):
    """Points and triangles as written to the file, with equal points merged."""
    mesh = solid.to_mesh()
    points, index = np.unique(np.round(mesh.vert_properties[:, :3].astype(float), 2),
                              axis=0, return_inverse=True)
    faces = index.reshape(-1)[mesh.tri_verts]
    a, b, c = faces.T
    return points, faces[(a != b) & (b != c) & (a != c)]


def is_closed(solid):
    """True if every edge is shared by exactly two triangles."""
    _, faces = rounded_mesh(solid)
    edges = np.sort(faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
    return bool((np.unique(edges, axis=0, return_counts=True)[1] == 2).all())


def footprint(solid, z=0.1):
    shape = Polygon()
    for ring in solid.slice(z).to_polygons():
        if len(ring) >= 3:
            shape = shape.symmetric_difference(Polygon(ring).buffer(0))
    return shape


def join_pieces(solid):
    """Join separate islands with low bars, and drop the tiny ones."""
    pieces = []
    for piece in solid.decompose():
        shape = footprint(piece)
        if piece.bounding_box()[2] < 0.05 and shape.area >= MIN_PIECE:
            pieces.append((piece, shape))
    pieces.sort(key=lambda p: p[1].area, reverse=True)
    if not pieces:
        sys.exit("Nothing left to print. Try lowering VALLEY_CUT or MIN_PIECE.")

    (solid, joined), rest, bridges = pieces[0], pieces[1:], 0
    while rest:
        rest.sort(key=lambda p: joined.distance(p[1]))
        piece, shape = rest.pop(0)
        # Start and end inside solid ground, not at a thin edge.
        cores = [s.buffer(-BRIDGE_WIDTH / 3) for s in (joined, shape)]
        a, b = shapely.ops.nearest_points(
            *(s if c.is_empty else c for s, c in zip((joined, shape), cores)))
        bar = shapely.LineString([a, b]).buffer(BRIDGE_WIDTH / 2, quad_segs=3)
        solid += piece + extrude(bar, 0, BRIDGE_HEIGHT)
        joined = unary_union([joined, shape, bar])
        bridges += 1
    return solid, bridges


def unsupported_area(solid, layer=0.4):
    """Largest area in any layer that rests on neither the layer below nor a
    45 degree overhang from it. Gaps under about 1.5 mm are left out, because
    a printer bridges those easily."""
    worst, worst_z, below = 0.0, 0.0, footprint(solid, layer / 2)
    for z in np.arange(layer * 1.5, solid.bounding_box()[5], layer):
        current = footprint(solid, z)
        loose = current.difference(below.buffer(layer * 1.05))
        area = loose.buffer(-0.3).buffer(0.3).area
        if area > worst:
            worst, worst_z = area, z
        below = current
    return worst, worst_z


def write_scad(solid, source):
    points, faces = rounded_mesh(solid)
    points = ",\n".join(f"[{x:.2f},{y:.2f},{z:.2f}]"
                        for x, y, z in points)
    # OpenSCAD wants faces clockwise when seen from outside.
    faces = ",\n".join(f"[{a},{c},{b}]" for a, b, c in faces)
    OUTPUT.write_text(f"""\
// Generated by convert.py from {source}. Do not edit by hand.
// Units are mm. Prints flat on the plate, without supports.

polyhedron(points = [
{points}
], faces = [
{faces}
]);
""")


def main():
    arguments = read_arguments()
    archive_previous()
    path = find_jpeg(arguments.picture)
    print(f"Converting {path.name}")
    progress = Progress()
    solid, tunnels, bridges = build(
        load_image(path), arguments.mode, progress, arguments.stand)
    write_scad(solid, path.name)
    progress.save(path.name)
    print("Saved the progress pictures: open steps/progress.html")
    low_x, low_y, _, high_x, high_y, top = solid.bounding_box()
    print(f"Wrote output.scad: {high_x - low_x:.0f} x {high_y - low_y:.0f} x "
          f"{top:.0f} mm, {solid.num_tri()} triangles, {tunnels} tunnels, "
          f"{bridges} joining bars")
    area, z = unsupported_area(solid)
    if area > 0.5:
        print(f"WARNING: {area:.1f} mm^2 may need supports at height {z:.1f} mm")
    else:
        print("Printable without supports")


if __name__ == "__main__":
    main()

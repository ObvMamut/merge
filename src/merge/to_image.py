"""Anything visual -> one combined image, a multi-page TIFF, an animation, or one file each."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageColor, ImageOps

from .kinds import ext_of, input_kind
from .tools import MergeError, Workspace, rasterize_pdf, warn
from .to_pdf import split_targets, to_pdf_file

Image.MAX_IMAGE_PIXELS = None

MAX_SIDE = {"jpg": 65500, "jpeg": 65500, "webp": 16383}
ALPHA_OK = {"png", "webp", "tif", "tiff", "gif"}


@dataclass
class Frame:
    path: Path
    index: int = 0
    duration: int | None = None  # ms, for frames that came from an animation

    def size(self) -> tuple[int, int]:
        with Image.open(self.path) as im:
            im.seek(self.index)
            w, h = im.size
            if im.getexif().get(0x0112, 1) in (5, 6, 7, 8):
                w, h = h, w
        return w, h

    def load(self) -> Image.Image:
        with Image.open(self.path) as im:
            im.seek(self.index)
            frame = ImageOps.exif_transpose(im) if self.index == 0 else im.copy()
            return frame.convert("RGBA")


def gather(inputs: list[Path], opts, ws: Workspace, animated: bool = False) -> list[Frame]:
    frames: list[Frame] = []
    for path in inputs:
        if input_kind(path) != "image":
            pdf = to_pdf_file(path, opts, ws)
            frames += [Frame(p) for p in rasterize_pdf(pdf, ws, opts.dpi)]
            continue
        try:
            with Image.open(path) as im:
                n = getattr(im, "n_frames", 1)
                is_anim = getattr(im, "is_animated", False) and im.format != "TIFF"
                if is_anim and animated:
                    for i in range(n):
                        im.seek(i)
                        frames.append(Frame(path, i, im.info.get("duration")))
                elif is_anim:
                    frames.append(Frame(path))  # first frame of an animation
                else:
                    frames += [Frame(path, i) for i in range(n)]  # multi-page TIFF
        except (OSError, SyntaxError) as exc:
            raise MergeError(f"{path.name}: can't read image ({exc})")
    if not frames:
        raise MergeError("the inputs produced no images")
    return frames


def parse_bg(value: str | None, ext: str) -> tuple[int, int, int, int]:
    value = value or "white"
    if value.lower() == "transparent":
        if ext not in ALPHA_OK:
            warn(f".{ext} has no transparency; using a white background")
            return (255, 255, 255, 255)
        return (0, 0, 0, 0)
    try:
        rgb = ImageColor.getrgb(value)
    except ValueError:
        raise MergeError(f"unknown colour {value!r} (try white, black, #ff8800, transparent)")
    return (*rgb[:3], 255)


def save(im: Image.Image, path: Path, opts, ext: str | None = None, **extra) -> None:
    ext = ext or ext_of(path)
    if ext in ("jpg", "jpeg", "bmp") or (ext not in ALPHA_OK and im.mode == "RGBA"):
        if im.mode == "RGBA":
            flat = Image.new("RGB", im.size, (255, 255, 255))
            flat.paste(im, mask=im.getchannel("A"))
            im = flat
        im = im.convert("RGB")
    elif im.mode == "RGBA" and im.getextrema()[3][0] == 255:
        im = im.convert("RGB")  # fully opaque: no need to store alpha
    kwargs: dict = dict(extra)
    if ext in ("jpg", "jpeg", "webp"):
        kwargs.setdefault("quality", opts.quality)
    if ext in ("tif", "tiff"):
        kwargs.setdefault("compression", "tiff_lzw")
    im.save(path, **kwargs)


# --------------------------------------------------------------- layouts

def compose(frames: list[Frame], opts, ext: str) -> Image.Image:
    layout = opts.layout or "vertical"
    sizes = [f.size() for f in frames]
    if opts.no_resize:
        targets = sizes
    elif layout == "horizontal":
        h0 = min(h for _, h in sizes)
        targets = [(max(1, round(w * h0 / h)), h0) for w, h in sizes]
    else:
        w0 = min(w for w, _ in sizes)
        targets = [(w0, max(1, round(h * w0 / w))) for w, h in sizes]
    gap = opts.gap

    def place(scale: float):
        ts = [(max(1, round(w * scale)), max(1, round(h * scale))) for w, h in targets]
        g = round(gap * scale)
        pos: list[tuple[int, int]] = []
        if layout == "vertical":
            cw = max(w for w, _ in ts)
            y = 0
            for w, h in ts:
                pos.append(((cw - w) // 2, y))
                y += h + g
            canvas = (cw, y - g)
        elif layout == "horizontal":
            ch = max(h for _, h in ts)
            x = 0
            for w, h in ts:
                pos.append((x, (ch - h) // 2))
                x += w + g
            canvas = (x - g, ch)
        else:
            cols = opts.cols or math.ceil(math.sqrt(len(ts)))
            rows = math.ceil(len(ts) / cols)
            cell_w = max(w for w, _ in ts)
            cell_h = max(h for _, h in ts)
            for i, (w, h) in enumerate(ts):
                r, c = divmod(i, cols)
                pos.append((c * (cell_w + g) + (cell_w - w) // 2,
                            r * (cell_h + g) + (cell_h - h) // 2))
            canvas = (cols * cell_w + (cols - 1) * g, rows * cell_h + (rows - 1) * g)
        return ts, pos, canvas

    ts, pos, canvas = place(1.0)
    limit = MAX_SIDE.get(ext)
    if limit and max(canvas) > limit:
        scale = limit / max(canvas) * 0.999
        warn(f"{canvas[0]}x{canvas[1]} is too big for .{ext}; scaled to fit {limit}px "
             f"(use .png or --layout grid to keep full size)")
        ts, pos, canvas = place(scale)

    out = Image.new("RGBA", canvas, parse_bg(opts.bg, ext))
    for frame, size, xy in zip(frames, ts, pos):
        im = frame.load()
        if im.size != size:
            im = im.resize(size, Image.Resampling.LANCZOS)
        out.alpha_composite(im, xy)
    return out


def fit_into(im: Image.Image, size: tuple[int, int], bg) -> Image.Image:
    if im.size == size:
        return im
    fitted = ImageOps.contain(im, size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", size, bg)
    canvas.alpha_composite(fitted, ((size[0] - fitted.width) // 2, (size[1] - fitted.height) // 2))
    return canvas


def animate(frames: list[Frame], out: Path, opts, ext: str) -> None:
    bg = parse_bg(opts.bg, ext)
    first = frames[0].size()
    images = [fit_into(f.load(), first, bg) for f in frames]
    durations = [f.duration or opts.delay for f in frames]
    if ext == "gif" and bg[3] == 255:
        images = [im.convert("RGB") for im in images]
    kwargs = {"save_all": True, "append_images": images[1:], "duration": durations,
              "loop": opts.loop}
    if ext == "gif":
        kwargs["disposal"] = 2
    else:
        kwargs["quality"] = opts.quality
    images[0].save(out, **kwargs)


# ------------------------------------------------------------------ entry

def build(inputs: list[Path], out: Path, opts, ws: Workspace) -> str:
    ext = ext_of(out)
    animated = ext == "gif" or (ext == "webp" and opts.animate)
    if animated and any(input_kind(p) == "video" for p in inputs):
        from .to_av import build_gif
        return build_gif(inputs, out, opts, ws)
    frames = gather(inputs, opts, ws, animated=animated)
    if animated:
        animate(frames, out, opts, ext)
        return f"{len(frames)} frames"
    if ext in ("tif", "tiff") and opts.layout is None:
        bg = parse_bg(opts.bg, ext)
        pages = [fit_into(f.load(), f.size(), bg) for f in frames]
        flat = [p.convert("RGB") if p.getextrema()[3][0] == 255 else p for p in pages]
        save(flat[0], out, opts, save_all=True, append_images=flat[1:])
        return f"{len(frames)} pages"
    image = compose(frames, opts, ext)
    save(image, out, opts)
    return f"{image.width}x{image.height}"


def build_split(inputs: list[Path], pattern: Path, opts, ws: Workspace) -> list[Path]:
    frames = gather(inputs, opts, ws)
    targets = split_targets(pattern, len(frames), opts, inputs)
    for frame, target in zip(frames, targets):
        save(frame.load(), target, opts)
    return targets

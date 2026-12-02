"""Audio and video: join, mix, crossfade, slideshows, soundtracks, GIF from video."""

from __future__ import annotations

import re
from pathlib import Path

from PIL import Image

from .kinds import ext_of, input_kind
from .tools import (MergeError, Workspace, ffprobe, has_stream, media_duration, need,
                    rasterize_pdf, run, warn)
from .to_pdf import flatten_image, to_pdf_file

FF = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error"]

AUDIO_CODECS = {
    "mp3": ["-c:a", "libmp3lame", "-q:a", "2"],
    "wav": ["-c:a", "pcm_s16le"],
    "flac": ["-c:a", "flac"],
    "ogg": ["-c:a", "libvorbis", "-q:a", "5"],
    "oga": ["-c:a", "libvorbis", "-q:a", "5"],
    "opus": ["-c:a", "libopus", "-b:a", "128k"],
    "m4a": ["-c:a", "aac", "-b:a", "192k"],
    "aac": ["-c:a", "aac", "-b:a", "192k", "-f", "adts"],
    "aiff": ["-c:a", "pcm_s16be"],
}

# segments are all encoded identically so they can be joined without re-encoding
SEG_VIDEO = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
SEG_AUDIO = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
SILENCE = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]


# ------------------------------------------------------------------ audio

def _audio_graph(n: int, opts) -> tuple[str, str]:
    parts = [f"[{i}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]"
             for i in range(n)]
    if n == 1:
        return ";".join(parts), "a0"
    if opts.mix:
        parts.append("".join(f"[a{i}]" for i in range(n)) + f"amix=inputs={n}:duration=longest[out]")
        return ";".join(parts), "out"
    if opts.crossfade > 0:
        prev = "a0"
        for i in range(1, n):
            parts.append(f"[{prev}][a{i}]acrossfade=d={opts.crossfade}[x{i}]")
            prev = f"x{i}"
        return ";".join(parts), prev
    parts.append("".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[out]")
    return ";".join(parts), "out"


def mix_audio(sources: list[Path], out: Path, opts, codec: list[str]) -> None:
    need("ffmpeg")
    for p in sources:
        if not has_stream(p, "audio"):
            raise MergeError(f"{p.name} has no audio track")
    if opts.crossfade > 0 and not opts.mix and len(sources) > 1:
        for p in sources:
            if media_duration(p) <= opts.crossfade:
                raise MergeError(f"{p.name} is shorter than the {opts.crossfade}s crossfade")
    graph, label = _audio_graph(len(sources), opts)
    cmd = list(FF)
    for p in sources:
        cmd += ["-i", p]
    run([*cmd, "-filter_complex", graph, "-map", f"[{label}]", "-vn", *codec, out])


def build_audio(inputs: list[Path], out: Path, opts, ws: Workspace) -> str:
    mix_audio(inputs, out, opts, AUDIO_CODECS[ext_of(out)])
    return f"{media_duration(out):.1f}s"


# ------------------------------------------------------------------ video

def _even(n: float) -> int:
    n = int(n)
    return max(2, n - n % 2)


def parse_size(value: str) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", value)
    if not m:
        raise MergeError(f"--size {value!r}: use WxH, e.g. 1920x1080")
    return _even(int(m[1])), _even(int(m[2]))


def _clip_size(path: Path) -> tuple[int, int]:
    for s in ffprobe(path).get("streams", []):
        if s.get("codec_type") != "video":
            continue
        w, h = int(s["width"]), int(s["height"])
        rot = int(float(s.get("tags", {}).get("rotate", 0)))
        for side in s.get("side_data_list", []):
            rot = int(float(side.get("rotation", rot)))
        return (h, w) if abs(rot) % 180 == 90 else (w, h)
    raise MergeError(f"{path.name} has no video stream")


def _is_animated(path: Path) -> bool:
    with Image.open(path) as im:
        return bool(getattr(im, "is_animated", False)) and im.format != "TIFF"


def visuals(inputs: list[Path], opts, ws: Workspace) -> tuple[list[tuple[str, Path]], list[Path]]:
    """Split inputs into ordered visual items ('still'/'clip', path) and audio tracks."""
    items: list[tuple[str, Path]] = []
    audio: list[Path] = []
    for p in inputs:
        kind = input_kind(p)
        if kind == "audio":
            audio.append(p)
        elif kind == "video" or (kind == "image" and _is_animated(p)):
            items.append(("clip", p))
        elif kind == "image":
            items.append(("still", flatten_image(p, ws)))
        else:
            pdf = to_pdf_file(p, opts, ws)
            items += [("still", page) for page in rasterize_pdf(pdf, ws, opts.dpi)]
    if not items:
        raise MergeError("a video needs at least one image, page or clip")
    return items, audio


def _canvas(items: list[tuple[str, Path]], opts) -> tuple[int, int]:
    if opts.size:
        return parse_size(opts.size)
    kind, path = items[0]
    if kind == "still":
        with Image.open(path) as im:
            w, h = im.size
    else:
        w, h = _clip_size(path)
    return _even(w), _even(h)


def _vf(size: tuple[int, int], fps: float, bg: str) -> str:
    w, h = size
    return (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color={bg},setsar=1,fps={fps},format=yuv420p")


def _bg(opts) -> str:
    bg = (opts.bg or "black").lower()
    return "black" if bg == "transparent" else bg


def encode_segment(kind: str, path: Path, seconds: float, size, fps, opts, ws) -> Path:
    seg = ws.path(".mkv")
    vf = _vf(size, fps, _bg(opts))
    if kind == "still":
        run([*FF, "-loop", "1", "-framerate", str(fps), "-i", path, *SILENCE,
             "-t", f"{seconds:.3f}", "-vf", vf, "-map", "0:v", "-map", "1:a",
             *SEG_VIDEO, *SEG_AUDIO, seg])
    elif has_stream(path, "audio"):
        run([*FF, "-i", path, "-vf", vf, "-map", "0:v:0", "-map", "0:a:0",
             *SEG_VIDEO, *SEG_AUDIO, seg])
    else:
        run([*FF, "-i", path, *SILENCE, "-vf", vf, "-map", "0:v:0", "-map", "1:a",
             "-shortest", *SEG_VIDEO, *SEG_AUDIO, seg])
    return seg


def _concat(segments: list[Path], ws: Workspace) -> Path:
    listing = ws.path(".txt")
    listing.write_text("".join("file '" + str(s).replace("'", "'\\''") + "'\n" for s in segments))
    joined = ws.path(".mkv")
    run([*FF, "-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", joined])
    return joined


def _segments(items, still_seconds: float, size, fps, opts, ws) -> list[Path]:
    return [encode_segment(kind, path, still_seconds, size, fps, opts, ws) for kind, path in items]


def build_video(inputs: list[Path], out: Path, opts, ws: Workspace) -> str:
    need("ffmpeg")
    ext = ext_of(out)
    items, audio = visuals(inputs, opts, ws)
    size = _canvas(items, opts)
    fps = opts.fps or 30

    soundtrack = None
    if audio:
        soundtrack = ws.path(".wav")
        mix_audio(audio, soundtrack, opts, ["-c:a", "pcm_s16le"])

    still_seconds = opts.duration
    if opts.fit_audio:
        stills = sum(1 for k, _ in items if k == "still")
        if not soundtrack:
            warn("--fit-audio needs an audio input; ignored")
        elif not stills:
            warn("--fit-audio only stretches still images, and there are none; ignored")
        else:
            clips = sum(media_duration(p) for k, p in items if k == "clip")
            still_seconds = (media_duration(soundtrack) - clips) / stills
            if still_seconds < 0.1:
                raise MergeError("the audio is shorter than the video clips; nothing to stretch")

    joined = _concat(_segments(items, still_seconds, size, fps, opts, ws), ws)

    cmd = [*FF, "-i", joined]
    if soundtrack:
        cmd += ["-i", soundtrack, "-filter_complex", "[1:a]apad[a]",
                "-map", "0:v", "-map", "[a]", "-shortest"]
    else:
        cmd += ["-map", "0:v", "-map", "0:a"]
    if ext == "webm":
        cmd += ["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-row-mt", "1",
                "-deadline", "good", "-cpu-used", "4", "-c:a", "libopus", "-b:a", "128k"]
    else:
        cmd += ["-c:v", "copy"]
        if ext == "avi":  # AVI wants Annex-B H.264 and MP3 audio
            cmd += ["-bsf:v", "h264_mp4toannexb", "-c:a", "libmp3lame", "-q:a", "2"]
        else:
            cmd += ["-c:a", "aac", "-b:a", "192k"] if soundtrack else ["-c:a", "copy"]
        if ext in ("mp4", "m4v", "mov"):
            cmd += ["-movflags", "+faststart"]
    run([*cmd, out])
    return f"{size[0]}x{size[1]}, {media_duration(out):.1f}s"


def build_gif(inputs: list[Path], out: Path, opts, ws: Workspace) -> str:
    """Animated GIF/WebP when video is involved (ffmpeg with a generated palette)."""
    need("ffmpeg")
    items, audio = visuals(inputs, opts, ws)
    if audio:
        warn("audio inputs are ignored for an animation")
    size = _canvas(items, opts)
    fps = opts.fps or 12
    joined = _concat(_segments(items, opts.delay / 1000, size, fps, opts, ws), ws)
    scale = f"scale='min({opts.width},iw)':-2:flags=lanczos"
    if ext_of(out) == "gif":
        run([*FF, "-i", joined, "-vf",
             f"{scale},split[s0][s1];[s0]palettegen=stats_mode=diff[p];[s1][p]paletteuse",
             "-loop", str(opts.loop), "-an", out])
    else:
        run([*FF, "-i", joined, "-vf", scale, "-c:v", "libwebp_anim", "-quality",
             str(opts.quality), "-loop", str(opts.loop), "-an", out])
    with Image.open(out) as im:  # ffprobe can't read animated WebP; Pillow can
        return f"{getattr(im, 'n_frames', 1)} frames"


def build(inputs: list[Path], out: Path, opts, ws: Workspace) -> str:
    if ext_of(out) in AUDIO_CODECS:
        return build_audio(inputs, out, opts, ws)
    return build_video(inputs, out, opts, ws)

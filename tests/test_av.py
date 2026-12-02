import pytest

from conftest import duration, merge, needs, ok, streams

pytestmark = needs("ffmpeg", "ffprobe")


def approx(x, tol=0.2):
    return pytest.approx(x, abs=tol)


# ------------------------------------------------------------------ audio

def test_audio_concat_mixed_formats(make, out):
    a = make.audio("a.wav", 1.0)
    b = make.audio("b.mp3", 2.0, 880)
    ok(a, b, "-o", out / "r.mp3")
    assert duration(out / "r.mp3") == approx(3.0)
    assert streams(out / "r.mp3", "audio")[0]["codec_name"] == "mp3"


def test_audio_mix_overlays(make, out):
    a = make.audio("a.wav", 1.0)
    b = make.audio("b.flac", 2.0, 660)
    ok(a, b, "-o", out / "r.wav", "--mix")
    assert duration(out / "r.wav") == approx(2.0)


def test_audio_crossfade(make, out):
    a = make.audio("a.wav", 1.0)
    b = make.audio("b.wav", 2.0)
    ok(a, b, "-o", out / "r.ogg", "--crossfade", "0.5")
    assert duration(out / "r.ogg") == approx(2.5)


def test_crossfade_longer_than_track_is_an_error(make, out):
    a = make.audio("a.wav", 0.5)
    b = make.audio("b.wav", 2.0)
    proc = merge(a, b, "-o", out / "r.wav", "--crossfade", "1")
    assert proc.returncode == 1 and "crossfade" in proc.stderr


def test_audio_extracted_from_video(make, out):
    v = make.video("clip.mp4", 1.0)
    a = make.audio("a.wav", 1.0)
    ok(v, a, "-o", out / "r.m4a")
    assert duration(out / "r.m4a") == approx(2.0)
    assert not streams(out / "r.m4a", "video")


def test_silent_video_into_audio_is_an_error(make, out):
    v = make.video("silent.mp4", 1.0, audio=False)
    proc = merge(v, "-o", out / "r.mp3")
    assert proc.returncode == 1 and "no audio" in proc.stderr


# ------------------------------------------------------------------ video

def test_join_clips_of_different_size_and_audio(make, out):
    v1 = make.video("a.mp4", 1.0, (320, 240))
    v2 = make.video("b.mov", 1.0, (640, 480), audio=False)
    ok(v1, v2, "-o", out / "r.mp4")
    path = out / "r.mp4"
    assert duration(path) == approx(2.0, 0.25)
    v = streams(path, "video")[0]
    assert (v["width"], v["height"], v["codec_name"]) == (320, 240, "h264")
    assert streams(path, "audio")[0]["codec_name"] == "aac"


def test_slideshow_from_images(make, out):
    a = make.image("a.png", (400, 300))
    b = make.image("b.jpg", (300, 400), "blue")
    ok(a, b, "-o", out / "s.mp4", "--duration", "1")
    path = out / "s.mp4"
    assert duration(path) == approx(2.0)
    v = streams(path, "video")[0]
    assert (v["width"], v["height"]) == (400, 300)


def test_odd_image_size_is_made_even(make, out):
    ok(make.image("odd.png", (101, 51)), "-o", out / "s.mp4", "--duration", "0.5")
    v = streams(out / "s.mp4", "video")[0]
    assert (v["width"], v["height"]) == (100, 50)


def test_soundtrack_is_cut_to_video_length(make, out):
    img = make.image("a.png", (320, 240))
    song = make.audio("song.mp3", 3.0)
    ok(img, song, "-o", out / "s.mp4", "--duration", "1")
    assert duration(out / "s.mp4") == approx(1.0)
    assert streams(out / "s.mp4", "audio")


def test_fit_audio_stretches_stills(make, out):
    a = make.image("a.png", (320, 240))
    b = make.image("b.png", (320, 240))
    song = make.audio("song.wav", 3.0)
    ok(a, b, song, "-o", out / "s.mp4", "--fit-audio")
    assert duration(out / "s.mp4") == approx(3.0, 0.25)


def test_pdf_pages_become_slides(make, out):
    p = make.pdf("deck.pdf", 2)
    ok(p, "-o", out / "s.mp4", "--duration", "0.5")
    assert duration(out / "s.mp4") == approx(1.0)


def test_webm_uses_vp9_opus(make, out):
    v = make.video("a.mp4", 1.0)
    ok(v, "-o", out / "r.webm")
    assert streams(out / "r.webm", "video")[0]["codec_name"] == "vp9"
    assert streams(out / "r.webm", "audio")[0]["codec_name"] == "opus"


def test_size_option(make, out):
    v = make.video("a.mp4", 0.5)
    ok(v, "-o", out / "r.mkv", "--size", "160x120")
    v0 = streams(out / "r.mkv", "video")[0]
    assert (v0["width"], v0["height"]) == (160, 120)


def test_bad_size_option(make, out):
    proc = merge(make.video("a.mp4", 0.5), "-o", out / "r.mp4", "--size", "big")
    assert proc.returncode == 1 and "WxH" in proc.stderr


def test_audio_only_into_video_is_an_error(make, out):
    proc = merge(make.audio("a.wav", 1.0), "-o", out / "r.mp4")
    assert proc.returncode == 1 and "image" in proc.stderr


def test_avi_output(make, out):
    v = make.video("a.mp4", 1.0)
    ok(v, make.image("b.png", (320, 240)), "-o", out / "r.avi", "--duration", "1")
    assert streams(out / "r.avi", "video")[0]["codec_name"] == "h264"
    assert streams(out / "r.avi", "audio")[0]["codec_name"] == "mp3"
    assert duration(out / "r.avi") == approx(2.0, 0.25)


def test_animated_webp_from_video(make, out):
    from PIL import Image
    v = make.video("a.mp4", 1.0, audio=False)
    ok(v, "-o", out / "a.webp", "--animate")
    with Image.open(out / "a.webp") as im:
        assert im.n_frames > 5

from PIL import Image

from conftest import merge, needs, ok


def dims(path):
    with Image.open(path) as im:
        return im.size


def test_vertical_stack_matches_narrowest_width(make, out):
    a = make.image("a.png", (200, 100))
    b = make.image("b.png", (100, 100), "blue")
    ok(a, b, "-o", out / "r.png")
    assert dims(out / "r.png") == (100, 150)


def test_horizontal_matches_shortest_height(make, out):
    a = make.image("a.png", (200, 100))
    b = make.image("b.png", (100, 50), "blue")
    ok(a, b, "-o", out / "r.png", "--layout", "horizontal")
    assert dims(out / "r.png") == (200, 50)  # 200x100 -> 100x50, plus 100x50


def test_grid_with_gap(make, out):
    imgs = [make.image(f"{n}.png", (100, 100)) for n in range(4)]
    ok(*imgs, "-o", out / "r.png", "--layout", "grid", "--cols", "2", "--gap", "10")
    assert dims(out / "r.png") == (210, 210)


def test_grid_default_columns_are_square_ish(make, out):
    imgs = [make.image(f"{n}.png", (50, 50)) for n in range(5)]
    ok(*imgs, "-o", out / "r.png", "--layout", "grid")
    assert dims(out / "r.png") == (150, 100)  # 3 cols x 2 rows


def test_no_resize_centers_on_background(make, out):
    a = make.image("a.png", (200, 100), "red")
    b = make.image("b.png", (100, 100), "blue")
    ok(a, b, "-o", out / "r.png", "--no-resize", "--bg", "black")
    with Image.open(out / "r.png") as im:
        assert im.size == (200, 200)
        assert im.convert("RGB").getpixel((10, 150)) == (0, 0, 0)  # padding
        assert im.convert("RGB").getpixel((100, 150)) == (0, 0, 255)


def test_jpg_output_from_transparent_png(make, out):
    a = make.image("t.png", (64, 64), (0, 0, 0, 0), mode="RGBA")
    ok(a, "-o", out / "r.jpg")
    with Image.open(out / "r.jpg") as im:
        assert im.mode == "RGB"
        assert im.getpixel((5, 5))[0] > 240  # flattened onto white


def test_transparent_background(make, out):
    a = make.image("a.png", (100, 50))
    b = make.image("b.png", (50, 50))
    ok(a, b, "-o", out / "r.png", "--no-resize", "--bg", "transparent")
    with Image.open(out / "r.png") as im:
        assert im.mode == "RGBA" and im.getpixel((0, 75))[3] == 0


def test_bad_color(make, out):
    proc = merge(make.image("a.png"), "-o", out / "r.png", "--bg", "notacolour")
    assert proc.returncode == 1 and "colour" in proc.stderr


def test_pdf_pages_stack_into_one_image(make, out):
    p = make.pdf("two.pdf", 2, size=(300, 400))
    ok(p, "-o", out / "r.png", "--dpi", "72")
    w, h = dims(out / "r.png")
    assert (w, h) == (300, 800)


def test_split_pdf_into_numbered_pngs(make, out):
    p = make.pdf("three.pdf", 3)
    ok(p, "-o", out / "page_%02d.png")
    assert sorted(f.name for f in out.iterdir()) == ["page_01.png", "page_02.png", "page_03.png"]


def test_multipage_tiff(make, out):
    imgs = [make.image(f"{n}.png", (80, 60)) for n in range(3)]
    ok(*imgs, "-o", out / "r.tif")
    with Image.open(out / "r.tif") as im:
        assert im.n_frames == 3


def test_tiff_with_layout_is_single_page(make, out):
    imgs = [make.image(f"{n}.png", (80, 60)) for n in range(3)]
    ok(*imgs, "-o", out / "r.tiff", "--layout", "horizontal")
    with Image.open(out / "r.tiff") as im:
        assert im.n_frames == 1 and im.size == (240, 60)


def test_animated_gif_from_images(make, out):
    imgs = [make.image(f"{n}.png", (60, 40), c) for n, c in enumerate(["red", "green", "blue"])]
    ok(*imgs, "-o", out / "a.gif", "--delay", "300")
    with Image.open(out / "a.gif") as im:
        assert im.n_frames == 3 and im.info["duration"] == 300 and im.size == (60, 40)


def test_animated_webp(make, out):
    imgs = [make.image(f"{n}.png", (60, 40), c) for n, c in enumerate(["red", "blue"])]
    ok(*imgs, "-o", out / "a.webp", "--animate")
    with Image.open(out / "a.webp") as im:
        assert im.n_frames == 2


def test_exif_rotation_applied_when_stacking(make, out):
    p = make._p("rot.jpg")
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (400, 200), "green").save(p, exif=exif)
    ok(p, "-o", out / "r.png")
    assert dims(out / "r.png") == (200, 400)


def test_oversized_jpeg_is_scaled_down_with_warning(make, out):
    imgs = [make.image(f"{n}.png", (40, 9000)) for n in range(8)]  # 72000 px tall
    proc = ok(*imgs, "-o", out / "tall.jpg")
    w, h = dims(out / "tall.jpg")
    assert h <= 65500 and "scaled" in proc.stderr


@needs("ffmpeg")
def test_gif_from_video_and_image(make, out):
    v = make.video("clip.mp4", 1.0, (320, 240), audio=False)
    img = make.image("title.png", (320, 240))
    ok(img, v, "-o", out / "a.gif")
    with Image.open(out / "a.gif") as im:
        assert im.n_frames > 5 and im.size == (320, 240)

import subprocess

import pikepdf
from PIL import Image
from pypdf import PdfReader, PdfWriter

from conftest import merge, needs, ok

A4 = (595.3, 841.9)


def pages(path):
    return PdfReader(path).pages


def size(page):
    """Displayed page size in points (honours /Rotate, as viewers do)."""
    w, h = round(float(page.mediabox.width), 1), round(float(page.mediabox.height), 1)
    return (h, w) if page.rotation % 180 else (w, h)


def pdf_text(path):
    return subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True).stdout


def test_two_jpgs_become_two_a4_pages(make, out):
    a = make.image("1.jpg", (300, 400))
    b = make.image("2.jpg", (300, 400), "blue")
    ok("-i", a, b, "-o", out / "out.pdf")
    ps = pages(out / "out.pdf")
    assert len(ps) == 2
    assert all(size(p) == A4 for p in ps)


def test_landscape_image_gets_landscape_page(make, out):
    a = make.image("wide.jpg", (800, 300))
    ok(a, "-o", out / "r.pdf")
    assert size(pages(out / "r.pdf")[0]) == (A4[1], A4[0])


def test_exif_rotation_decides_orientation(make, out):
    p = make._p("rot.jpg")
    exif = Image.Exif()
    exif[0x0112] = 6  # stored landscape, displayed portrait
    Image.new("RGB", (400, 200), "green").save(p, exif=exif)
    ok(p, "-o", out / "r.pdf")
    assert size(pages(out / "r.pdf")[0]) == A4


def test_jpeg_is_embedded_without_reencoding(make, out):
    a = make.image("photo.jpg", (320, 240))
    ok(a, "-o", out / "r.pdf")
    assert a.read_bytes() in (out / "r.pdf").read_bytes()


def test_page_fit_uses_image_size(make, out):
    a = make.image("a.png", (400, 200))
    ok(a, "-o", out / "r.pdf", "--page", "fit")
    w, h = size(pages(out / "r.pdf")[0])
    assert (w, h) != A4 and abs(w / h - 2.0) < 0.01


def test_letter_page(make, out):
    ok(make.image("a.png"), "-o", out / "r.pdf", "--page", "letter")
    assert size(pages(out / "r.pdf")[0]) == (792.0, 612.0)  # landscape letter


def test_transparent_png_is_flattened(make, out):
    a = make.image("t.png", (100, 100), (255, 0, 0, 0), mode="RGBA")
    b = make.image("p.gif", (100, 100), 3, mode="P")
    ok(a, b, "-o", out / "r.pdf")
    assert len(pages(out / "r.pdf")) == 2


def test_mixed_pdf_and_images_keep_order(make, out):
    p2 = make.pdf("two.pdf", 2)
    img = make.image("x.png")
    p1 = make.pdf("one.pdf", 1)
    ok(p2, img, p1, "-o", out / "r.pdf")
    ps = pages(out / "r.pdf")
    assert len(ps) == 4
    assert size(ps[2]) == (A4[1], A4[0])  # the image page (landscape)


def test_split_pdf_into_single_pages(make, out):
    src = make.pdf("three.pdf", 3)
    ok(src, "-o", out / "p_%d.pdf")
    files = sorted(out.glob("p_*.pdf"))
    assert [f.name for f in files] == ["p_1.pdf", "p_2.pdf", "p_3.pdf"]
    assert all(len(pages(f)) == 1 for f in files)


def test_split_refuses_to_overwrite(make, out):
    src = make.pdf("two.pdf", 2)
    (out / "p_2.pdf").write_text("keep")
    proc = merge(src, "-o", out / "p_%d.pdf")
    assert proc.returncode == 1 and "-f" in proc.stderr
    assert (out / "p_2.pdf").read_text() == "keep"
    assert not (out / "p_1.pdf").exists()


def test_password_pdf_gives_clear_error(make, out):
    src = make.pdf("plain.pdf", 1)
    w = PdfWriter(clone_from=str(src))
    w.encrypt(user_password="secret", owner_password="o", algorithm="RC4-128")
    locked = make.root / "locked.pdf"
    w.write(locked)
    proc = merge(locked, "-o", out / "r.pdf")
    assert proc.returncode == 1 and "password" in proc.stderr


def test_owner_only_encrypted_pdf_is_merged(make, out):
    src = make.pdf("plain.pdf", 1)
    restricted = make.root / "restricted.pdf"
    with pikepdf.open(src) as pdf:
        pdf.save(restricted, encryption=pikepdf.Encryption(owner="owner", user="", R=6))
    ok(restricted, src, "-o", out / "r.pdf")
    assert len(pages(out / "r.pdf")) == 2


def test_garbage_pdf_gives_clear_error(make, out):
    bad = make.bytes("bad.pdf", b"this is not a pdf")
    proc = merge(bad, "-o", out / "r.pdf")
    assert proc.returncode == 1 and "bad.pdf" in proc.stderr


@needs("soffice")
def test_docx_png_pdf_into_one_pdf(make, out):
    d = make.docx("report.docx", "# Rapport\n\nBonjour le monde.")
    img = make.image("fig.png")
    p = make.pdf("annex.pdf", 2)
    ok(p, d, img, "-o", out / "all.pdf")
    path = out / "all.pdf"
    assert len(pages(path)) == 4
    assert "Bonjour" in pdf_text(path)


@needs("pandoc", "xelatex")
def test_markdown_with_accents_to_pdf(make, out):
    md = make.text("notes.md", "# Résumé\n\nÉté, déjà, garçon.\n")
    ok(md, "-o", out / "r.pdf")
    assert "garçon" in pdf_text(out / "r.pdf")


@needs("wkhtmltopdf")
def test_html_to_pdf(make, out):
    h = make.text("page.html", "<html><body><h1>Hello HTML</h1></body></html>")
    ok(h, "-o", out / "r.pdf")
    assert "Hello HTML" in pdf_text(out / "r.pdf")


@needs("soffice")
def test_txt_and_csv_to_pdf(make, out):
    t = make.text("a.txt", "plain line one\n  indented line two\n")
    c = make.csv("t.csv", [["name", "qty"], ["apple", 3]])
    ok(t, c, "-o", out / "r.pdf")
    text = pdf_text(out / "r.pdf")
    assert "plain line one" in text and "apple" in text


@needs("xelatex")
def test_full_latex_document_is_compiled_directly(make, out):
    tex = make.text("doc.tex", "\\documentclass{article}\\begin{document}"
                               "Direct \\LaTeX{} compile\\end{document}\n")
    ok(tex, "-o", out / "r.pdf")
    assert "Direct" in pdf_text(out / "r.pdf")


def test_dir_of_scans(make, out):
    for n in (3, 1, 2):
        make.image(f"scans/page{n}.jpg", (300, 400))
    make.text("scans/notes.log", "ignore me")
    proc = ok(make.root / "scans", "-o", out / "hw.pdf")
    assert len(pages(out / "hw.pdf")) == 3
    assert "skipped 1" in proc.stderr

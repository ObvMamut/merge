import subprocess
import zipfile

from conftest import needs, ok

pytestmark = needs("pandoc")


def docx_xml(path):
    with zipfile.ZipFile(path) as z:
        return z.read("word/document.xml").decode()


def members(path):
    with zipfile.ZipFile(path) as z:
        return z.namelist()


def plain(path):
    return subprocess.run(["pandoc", str(path), "-t", "plain"], capture_output=True,
                          text=True, check=True).stdout


def test_markdown_and_docx_into_docx_with_page_break(make, out):
    md = make.text("a.md", "# Chapitre un\n\nPremier texte.\n")
    d = make.docx("b.docx", "# Chapter two\n\nSecond text.")
    ok(md, d, "-o", out / "all.docx")
    text = plain(out / "all.docx")
    assert text.index("Premier texte") < text.index("Second text")
    assert 'w:type="page"' in docx_xml(out / "all.docx")


def test_no_break(make, out):
    a = make.text("a.md", "one\n")
    b = make.text("b.md", "two\n")
    ok(a, b, "-o", out / "r.docx", "--no-break")
    assert 'w:type="page"' not in docx_xml(out / "r.docx")


def test_image_and_relative_image_are_embedded(make, out):
    make.image("sub/pic.png", (40, 40))
    md = make.text("sub/doc.md", "Look:\n\n![a picture](pic.png)\n")
    photo = make.image("photo.jpg", (80, 60))
    ok(md, photo, "-o", out / "r.docx")
    media = [m for m in members(out / "r.docx") if m.startswith("word/media/")]
    assert len(media) == 2


def test_csv_becomes_table(make, out):
    c = make.csv("t.csv", [["name", "qty"], ["apple", "3"]])
    ok(c, "-o", out / "r.docx")
    xml = docx_xml(out / "r.docx")
    assert "<w:tbl>" in xml and "apple" in xml


def test_text_pdf_is_extracted(make, out):
    p = make.text_pdf("a.pdf", "Extracted words here")
    ok(p, "-o", out / "r.md")
    assert "Extracted words here" in (out / "r.md").read_text()


def test_scanned_pdf_becomes_page_images(make, out):
    scan = make.pdf("scan.pdf", 2)  # image-only pages, no text
    proc = ok(scan, "-o", out / "r.docx")
    media = [m for m in members(out / "r.docx") if m.startswith("word/media/")]
    assert len(media) == 2 and "image" in proc.stderr


def test_same_extension_markdown_is_joined_verbatim(make, out):
    a = make.text("a.md", "* star bullet\n")
    b = make.text("b.md", "Para *emph*\n")
    ok(a, b, "-o", out / "r.md")
    assert (out / "r.md").read_text() == "* star bullet\n\nPara *emph*\n"


def test_mixed_into_markdown_via_pandoc(make, out):
    a = make.text("a.md", "Hello from md\n")
    h = make.text("b.html", "<p>Hello from <b>html</b></p>")
    ok(a, h, "-o", out / "r.md")
    text = (out / "r.md").read_text()
    assert "Hello from md" in text and "**html**" in text


def test_markdown_output_keeps_docx_media_next_to_it(make, out):
    pic = make.image("pic.png", (30, 30))
    src = make.text("src.md", f"![p]({pic})\n")
    d = make.root / "withpic.docx"
    subprocess.run(["pandoc", str(src), "-o", str(d)], check=True)
    ok(d, "-o", out / "notes.md")
    media = list((out / "notes_media").iterdir())
    assert len(media) == 1
    assert "notes_media/" in (out / "notes.md").read_text()


def test_html_output_is_self_contained(make, out):
    md = make.text("a.md", "# Title\n")
    img = make.image("x.png", (20, 20))
    ok(md, img, "-o", out / "r.html")
    html = (out / "r.html").read_text()
    assert "data:image/png;base64" in html and "<html" in html


def test_images_into_pptx_one_slide_each(make, out):
    imgs = [make.image(f"{n}.png", (160, 120)) for n in range(3)]
    ok(*imgs, "-o", out / "deck.pptx")
    slides = [m for m in members(out / "deck.pptx")
              if m.startswith("ppt/slides/slide") and m.endswith(".xml")]
    assert len(slides) == 3


def test_txt_output_from_docx(make, out):
    d = make.docx("a.docx", "Some **bold** words.")
    ok(d, "-o", out / "r.txt")
    assert "Some bold words." in (out / "r.txt").read_text()


def test_txt_lines_and_indentation_survive(make, out):
    t = make.text("poem.txt", "first line\n    indented line\n\nnew stanza\n")
    ok(t, "-o", out / "r.docx")
    text = plain(out / "r.docx")
    assert "first line\n" in text and "indented line" in text


def test_toc(make, out):
    md = make.text("a.md", "# One\n\n## Two\n")
    ok(md, "-o", out / "r.docx", "--toc")
    assert "TOC" in docx_xml(out / "r.docx")


def test_epub_output(make, out):
    a = make.text("a.md", "# Ch 1\n\ntext\n")
    b = make.text("b.md", "# Ch 2\n\nmore\n")
    ok(a, b, "-o", out / "book.epub")
    assert "mimetype" in members(out / "book.epub")


@needs("soffice")
def test_odt_output_keeps_page_breaks(make, out):
    a = make.text("a.md", "Alpha page\n")
    b = make.text("b.md", "Beta page\n")
    ok(a, b, "-o", out / "r.odt")
    with zipfile.ZipFile(out / "r.odt") as z:
        content = z.read("content.xml").decode()
        styles = content + z.read("styles.xml").decode()
    assert "Alpha page" in content and "Beta page" in content
    assert 'fo:break-before="page"' in styles or 'fo:break-after="page"' in styles


@needs("soffice")
def test_slides_input_become_images(make, out):
    src = make.text("deck.md", "# Slide A\n\n---\n\n# Slide B\n")
    deck = make.root / "deck.pptx"
    subprocess.run(["pandoc", str(src), "-o", str(deck)], check=True)
    ok(deck, "-o", out / "r.docx")
    media = [m for m in members(out / "r.docx") if m.startswith("word/media/")]
    assert len(media) >= 2

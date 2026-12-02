from pathlib import Path

from merge.cli import _pickable
from merge.pick import Picker, list_candidates


def paths(*names: str) -> list[Path]:
    return [Path(n) for n in names]


def jpg_only(p: Path) -> bool:
    return p.suffix == ".jpg"


def test_numbers_follow_tick_order():
    p = Picker(paths("a.txt", "b.txt", "c.txt"))
    p.move(2)
    p.toggle()
    p.move(-2)
    p.toggle()
    assert p.picked == paths("c.txt", "a.txt")
    assert p.number(Path("c.txt")) == 1
    assert p.number(Path("a.txt")) == 2
    assert p.number(Path("b.txt")) is None


def test_untick_renumbers_the_rest():
    p = Picker(paths("a", "b", "c"))
    for _ in range(3):
        p.toggle()
        p.move(1)
    p.move(-10)  # clamps to the first item
    p.toggle()
    assert p.picked == paths("b", "c")
    assert p.number(Path("b")) == 1


def test_pick_all_appends_rest_in_list_order_and_skips_unusable():
    p = Picker(paths("1.jpg", "2.jpg", "10.jpg", "song.mp3"), jpg_only)
    p.move(2)
    p.toggle()  # 10.jpg first
    p.pick_all()
    assert p.picked == paths("10.jpg", "1.jpg", "2.jpg")
    p.pick_all()  # everything usable is picked: clears
    assert p.picked == []


def test_unusable_item_cannot_be_picked():
    p = Picker(paths("a.jpg", "song.mp3"), jpg_only)
    p.move(1)
    assert p.toggle() is False
    assert p.picked == []


def test_filter_narrows_case_insensitively_and_keeps_cursor_in_range():
    p = Picker(paths("scan_1.JPG", "notes.pdf", "scan_2.jpg"))
    p.move(2)
    p.set_filter("SCAN")
    assert p.visible() == paths("scan_1.JPG", "scan_2.jpg")
    assert 0 <= p.cursor < 2
    p.set_filter("zzz")
    assert p.visible() == []
    assert p.current() is None
    assert p.toggle() is False


def test_pick_all_with_filter_only_picks_visible_and_survives_clearing():
    p = Picker(paths("a.jpg", "b.pdf", "c.jpg"))
    p.set_filter("jpg")
    p.pick_all()
    p.set_filter("")
    assert p.picked == paths("a.jpg", "c.jpg")
    assert p.visible() == paths("a.jpg", "b.pdf", "c.jpg")


def test_list_candidates_natural_order_skips_hidden_folders_and_output(tmp_path):
    for name in ("10.txt", "2.txt", "1.txt", ".hidden.txt", "out.pdf"):
        (tmp_path / name).write_text("x")
    (tmp_path / "sub").mkdir()
    names = ["1.txt", "2.txt", "10.txt"]
    assert list_candidates(tmp_path, tmp_path / "out.pdf") == [tmp_path / n for n in names]
    assert list_candidates(tmp_path, None) == [tmp_path / n for n in [*names, "out.pdf"]]


def test_pickable_follows_output_format(make, out):
    photo = make.image("a.jpg")
    song = make.bytes("song.mp3", b"\xff\xfb fake mp3")
    code = make.text("a.py", "x = 1\n")
    blob = make.bytes("blob.bin", b"\x00\x01")
    to_pdf = _pickable(out / "r.pdf")
    assert to_pdf(photo) and not to_pdf(song)
    to_txt = _pickable(out / "r.txt")  # .txt joins any text file verbatim
    assert to_txt(code) and not to_txt(blob)

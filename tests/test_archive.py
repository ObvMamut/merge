import tarfile
import zipfile

from conftest import merge, ok


def zip_names(path):
    with zipfile.ZipFile(path) as z:
        return sorted(z.namelist())


def test_folder_and_file_into_zip(make, out):
    make.text("proj/a.txt", "a")
    make.text("proj/sub/b.txt", "b")
    c = make.text("c.txt", "c")
    ok(make.root / "proj", c, "-o", out / "r.zip")
    assert zip_names(out / "r.zip") == ["c.txt", "proj/a.txt", "proj/sub/b.txt"]


def test_zip_inputs_are_merged(make, out):
    z = make.root / "old.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("x.txt", "old x")
        zf.writestr("docs/y.txt", "y")
    newer = make.text("x.txt", "new x")
    proc = ok(z, newer, "-o", out / "r.zip")
    assert zip_names(out / "r.zip") == ["docs/y.txt", "x.txt"]
    with zipfile.ZipFile(out / "r.zip") as zf:
        assert zf.read("x.txt") == b"new x"
    assert "x.txt" in proc.stderr  # collision warning


def test_no_unpack_keeps_archives(make, out):
    z = make.root / "inner.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("x.txt", "x")
    ok(z, "-o", out / "r.zip", "--no-unpack")
    assert zip_names(out / "r.zip") == ["inner.zip"]


def test_tar_gz_from_zip_and_folder(make, out):
    z = make.root / "a.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("a.txt", "a")
    make.text("d/b.txt", "b")
    ok(z, make.root / "d", "-o", out / "r.tar.gz")
    with tarfile.open(out / "r.tar.gz") as tf:
        assert sorted(m.name for m in tf.getmembers() if m.isfile()) == ["a.txt", "d/b.txt"]


def test_tar_input_into_zip(make, out):
    t = make.root / "a.tar.xz"
    src = make.text("inside.txt", "hi")
    with tarfile.open(t, "w:xz") as tf:
        tf.add(src, arcname="inside.txt")
    ok(t, "-o", out / "r.zip")
    assert zip_names(out / "r.zip") == ["inside.txt"]


def test_zip_slip_is_refused(make, out):
    z = make.root / "evil.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("../../evil.txt", "boom")
    proc = merge(z, "-o", out / "r.zip")
    assert proc.returncode == 1 and "unsafe" in proc.stderr
    assert not (out.parent / "evil.txt").exists()

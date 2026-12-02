from conftest import merge, ok


def test_refuses_to_overwrite_without_force(make, out):
    a = make.text("a.txt", "a\n")
    target = out / "r.txt"
    target.write_text("keep me")
    proc = merge(a, "-o", target)
    assert proc.returncode == 1
    assert "exists" in proc.stderr and "-f" in proc.stderr
    assert target.read_text() == "keep me"
    ok(a, "-o", target, "-f")
    assert target.read_text() == "a\n"


def test_refuses_output_that_is_an_input(make):
    a = make.text("a.txt", "a\n")
    b = make.text("b.txt", "b\n")
    proc = merge(a, b, "-o", a, "-f")
    assert proc.returncode == 1
    assert "is also an input" in proc.stderr
    assert a.read_text() == "a\n"


def test_unsupported_combination_names_valid_outputs(make, out):
    song = make.bytes("song.mp3", b"\xff\xfb fake mp3")
    proc = merge(song, "-o", out / "x.pdf")
    assert proc.returncode == 1
    assert "audio" in proc.stderr and ".pdf" in proc.stderr
    assert "mp3" in proc.stderr and "mp4" in proc.stderr  # suggested outputs
    assert not (out / "x.pdf").exists()


def test_missing_input(out):
    proc = merge("nope.jpg", "-o", out / "x.pdf")
    assert proc.returncode == 1
    assert "nope.jpg" in proc.stderr


def test_dash_i_and_positional_inputs_combine(make, out):
    a = make.text("a.txt", "A\n")
    b = make.text("b.txt", "B\n")
    c = make.text("c.txt", "C\n")
    ok(a, "-i", b, c, "-o", out / "r.txt")
    assert (out / "r.txt").read_text() == "A\nB\nC\n"


def test_directory_expands_in_natural_order_and_skips_unusable(make, out):
    for n in (10, 2, 1):
        make.text(f"d/{n}.txt", f"{n}\n")
    make.bytes("d/.hidden.txt", b"hidden\n")
    ok(make.root / "d", "-o", out / "r.txt")
    assert (out / "r.txt").read_text() == "1\n2\n10\n"


def test_sort_natural_reorders_explicit_inputs(make, out):
    files = [make.text(f"{n}.txt", f"{n}\n") for n in (10, 2)]
    ok(*files, "-o", out / "r.txt", "--sort", "natural")
    assert (out / "r.txt").read_text() == "2\n10\n"


def test_dry_run_writes_nothing(make, out):
    a = make.image("a.png")
    proc = ok(a, "-o", out / "r.pdf", "-n")
    assert "a.png" in proc.stdout and "image" in proc.stdout
    assert not (out / "r.pdf").exists()


def test_formats_and_doctor_need_no_files():
    assert "pdf" in ok("--formats").stdout
    proc = ok("--doctor")
    assert "ffmpeg" in proc.stdout and "pandoc" in proc.stdout


def test_requires_output():
    proc = merge("a.txt")
    assert proc.returncode != 0
    assert "-o" in proc.stderr


def test_no_inputs_outside_a_terminal_still_errors(out):
    # stdout is a pipe here, so no picker opens: scripts keep today's errors
    proc = merge("-o", out / "r.pdf")
    assert proc.returncode != 0
    assert "no inputs given" in proc.stderr
    proc = merge()
    assert proc.returncode != 0
    assert "-o" in proc.stderr


def test_output_directory_must_exist(make, tmp_path):
    a = make.text("a.txt", "a\n")
    proc = merge(a, "-o", tmp_path / "missing" / "r.txt")
    assert proc.returncode == 1
    assert "directory" in proc.stderr


def test_cat_rejects_binary(make, out):
    blob = make.bytes("blob.bin", b"\x00\x01\x02")
    proc = merge(blob, "-o", out / "r.log")
    assert proc.returncode == 1
    assert "binary" in proc.stderr


def test_cat_header(make, out):
    a = make.text("a.py", "x = 1")
    b = make.text("b.py", "y = 2\n")
    ok(a, b, "-o", out / "all.py", "--header")
    assert (out / "all.py").read_text() == "# ==> a.py <==\nx = 1\n# ==> b.py <==\ny = 2\n"

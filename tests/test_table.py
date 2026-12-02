import csv
import json

import openpyxl
import yaml

from conftest import merge, needs, ok


def read_csv(path, delimiter=","):
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.reader(fh, delimiter=delimiter))


def test_csv_union_of_headers(make, out):
    a = make.csv("a.csv", [["name", "qty"], ["apple", "3"]])
    b = make.csv("b.csv", [["name", "price"], ["pear", "1.5"]])
    ok(a, b, "-o", out / "r.csv")
    assert read_csv(out / "r.csv") == [["name", "qty", "price"], ["apple", "3", ""],
                                       ["pear", "", "1.5"]]


def test_semicolon_and_latin1_csv(make, out):
    fr = make.bytes("fr.csv", "nom;ville\nRené;Créteil\n".encode("cp1252"))
    en = make.csv("en.csv", [["nom", "ville"], ["Ann", "York"]])
    ok(fr, en, "-o", out / "r.csv")
    assert read_csv(out / "r.csv") == [["nom", "ville"], ["René", "Créteil"], ["Ann", "York"]]


def test_tsv_output_with_source_column(make, out):
    a = make.csv("a.csv", [["k"], ["1"]])
    b = make.csv("b.csv", [["k"], ["2"]])
    ok(a, b, "-o", out / "r.tsv", "--source-col")
    assert read_csv(out / "r.tsv", "\t") == [["source", "k"], ["a.csv", "1"], ["b.csv", "2"]]


def test_csv_and_xlsx_into_xlsx_with_types(make, out):
    a = make.csv("a.csv", [["id", "zip", "amount"], ["7", "01234", "2.50"]])
    wb = openpyxl.Workbook()
    wb.active.append(["id", "zip", "amount"])
    wb.active.append([8, "75001", 10])
    x = make.root / "b.xlsx"
    wb.save(x)
    ok(a, x, "-o", out / "r.xlsx")
    sheet = openpyxl.load_workbook(out / "r.xlsx").active
    rows = list(sheet.iter_rows(values_only=True))
    assert rows == [("id", "zip", "amount"), (7, "01234", 2.5), (8, "75001", 10)]
    assert sheet["A1"].font.bold


def test_sheets_option(make, out):
    a = make.csv("jan.csv", [["x"], ["1"]])
    b = make.csv("feb.csv", [["y"], ["2"]])
    ok(a, b, "-o", out / "r.xlsx", "--sheets")
    wb = openpyxl.load_workbook(out / "r.xlsx")
    assert wb.sheetnames == ["jan", "feb"]
    assert list(wb["feb"].iter_rows(values_only=True)) == [("y",), (2,)]


def test_all_sheets(make, out):
    wb = openpyxl.Workbook()
    wb.active.title = "S1"
    wb.active.append(["a"])
    wb.active.append([1])
    s2 = wb.create_sheet("S2")
    s2.append(["a"])
    s2.append([2])
    x = make.root / "book.xlsx"
    wb.save(x)
    ok(x, "-o", out / "r.csv", "--all-sheets")
    assert read_csv(out / "r.csv") == [["a"], ["1"], ["2"]]


def test_json_records_and_jsonl_into_csv(make, out):
    j = make.json("a.json", [{"a": 1, "b": "x"}])
    jl = make.text("b.jsonl", '{"a": 2}\n{"c": true}\n')
    ok(j, jl, "-o", out / "r.csv")
    assert read_csv(out / "r.csv") == [["a", "b", "c"], ["1", "x", ""], ["2", "", ""],
                                       ["", "", "True"]]


def test_json_deep_merge(make, out):
    a = make.json("a.json", {"name": "app", "db": {"host": "x", "port": 1}, "tags": ["a"]})
    b = make.text("b.yaml", "db:\n  port: 2\ntags: [b]\nnew: yes\n")
    ok(a, b, "-o", out / "r.json")
    assert json.loads((out / "r.json").read_text()) == {
        "name": "app", "db": {"host": "x", "port": 2}, "tags": ["a", "b"], "new": True}


def test_arrays_concat_into_yaml(make, out):
    a = make.json("a.json", [1, 2])
    b = make.text("b.yml", "- 3\n")
    ok(a, b, "-o", out / "r.yaml")
    assert yaml.safe_load((out / "r.yaml").read_text()) == [1, 2, 3]


def test_object_plus_array_is_an_error(make, out):
    a = make.json("a.json", {"x": 1})
    b = make.json("b.json", [1])
    proc = merge(a, b, "-o", out / "r.json")
    assert proc.returncode == 1 and "object" in proc.stderr and "list" in proc.stderr


def test_csv_to_jsonl(make, out):
    a = make.csv("a.csv", [["k", "v"], ["x", "1"]])
    ok(a, "-o", out / "r.jsonl")
    assert (out / "r.jsonl").read_text() == '{"k": "x", "v": "1"}\n'


def test_invalid_json_is_reported(make, out):
    bad = make.text("bad.json", "{nope")
    proc = merge(bad, "-o", out / "r.json")
    assert proc.returncode == 1 and "bad.json" in proc.stderr


@needs("soffice")
def test_ods_output_and_input(make, out):
    a = make.csv("a.csv", [["k"], ["1"]])
    ok(a, "-o", out / "r.ods")
    ok(out / "r.ods", "-o", out / "back.csv")
    assert read_csv(out / "back.csv") == [["k"], ["1"]]

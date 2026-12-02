"""Interactive file picker: `merge -o out.pdf` with no inputs, in a terminal.

Files are merged in the order they are ticked; each picked row shows its number.
"""

from __future__ import annotations

import curses
from pathlib import Path
from typing import Callable

from .kinds import ext_of
from .tools import MergeError, natural_key

HELP = "space pick  a all  / filter  enter merge  q quit"
FILTER_HELP = "enter keep  esc clear"
ENTER = ("\n", "\r", curses.KEY_ENTER)
BACKSPACE = ("\x7f", "\b", curses.KEY_BACKSPACE)


def list_candidates(folder: Path, output: Path | None) -> list[Path]:
    """Visible regular files in ``folder``, natural order, minus the output itself."""
    out_res = output.resolve() if output else None
    files = [c for c in folder.iterdir()
             if c.is_file() and not c.name.startswith(".") and c.resolve() != out_res]
    return sorted(files, key=natural_key)


class Picker:
    """Selection state, kept apart from curses so it can be tested."""

    def __init__(self, items: list[Path], accepts: Callable[[Path], bool] = lambda p: True):
        self.items = items
        self.usable = {p for p in items if accepts(p)}
        self.picked: list[Path] = []  # tick order = merge order
        self.cursor = 0  # index into visible()
        self.filter = ""

    def visible(self) -> list[Path]:
        needle = self.filter.lower()
        return [p for p in self.items if needle in p.name.lower()]

    def current(self) -> Path | None:
        shown = self.visible()
        return shown[self.cursor] if shown else None

    def move(self, delta: int) -> None:
        self.cursor = max(0, min(self.cursor + delta, len(self.visible()) - 1))

    def toggle(self) -> bool:
        """Tick or untick the item under the cursor; False if there is nothing pickable."""
        item = self.current()
        if item is None or item not in self.usable:
            return False
        if item in self.picked:
            self.picked.remove(item)
        else:
            self.picked.append(item)
        return True

    def pick_all(self) -> None:
        """Pick every visible usable item not yet picked; if none are left, untick them."""
        targets = [p for p in self.visible() if p in self.usable]
        if all(p in self.picked for p in targets):
            self.picked = [p for p in self.picked if p not in targets]
        else:
            self.picked += [p for p in targets if p not in self.picked]

    def set_filter(self, text: str) -> None:
        self.filter = text
        self.cursor = 0

    def number(self, item: Path) -> int | None:
        return self.picked.index(item) + 1 if item in self.picked else None


def run_picker(folder: Path, output: Path | None,
               accepts: Callable[[Path], bool]) -> list[Path] | None:
    """Show the picker; return the picked files in tick order, or None if cancelled."""
    items = list_candidates(folder, output)
    if not items:
        raise MergeError(f"no files to pick from in {folder.resolve()}")
    picker = Picker(items, accepts)
    if not picker.usable:
        raise MergeError(f"none of the files in {folder.resolve()} can go into "
                         f".{ext_of(output)}")
    return curses.wrapper(_loop, picker, output)


def _put(scr, y: int, text: str, attr: int = 0) -> None:
    h, w = scr.getmaxyx()
    if 0 <= y < h and w > 1:
        try:
            scr.addnstr(y, 0, text, w - 1, attr)
        except curses.error:
            pass


def _loop(scr, picker: Picker, output: Path | None) -> list[Path] | None:
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    curses.set_escdelay(25)
    scr.keypad(True)
    title = f"merge -> {output}" if output else "merge -> (output name asked next)"
    unusable = f"can't go into .{ext_of(output)}" if output else ""
    width = len(str(len(picker.items)))
    top, filtering, message = 0, False, ""

    while True:
        h, w = scr.getmaxyx()
        rows = max(1, h - 4)
        shown = picker.visible()
        top = min(top, picker.cursor)
        top = max(top, picker.cursor - rows + 1, 0)

        scr.erase()
        count = (f"{len(shown)} of {len(picker.items)} files" if picker.filter
                 else f"{len(picker.items)} files")
        _put(scr, 0, f"{title}    {count}, {len(picker.picked)} picked", curses.A_BOLD)
        _put(scr, 1, "-" * (w - 1))
        for row, item in enumerate(shown[top:top + rows]):
            here = top + row == picker.cursor
            n = picker.number(item)
            line = f"{'>' if here else ' '} [{n or '':>{width}}] {item.name}"
            attr = curses.A_BOLD if n else 0
            if item not in picker.usable:
                line, attr = f"{line}    {unusable}", curses.A_DIM
            _put(scr, 2 + row, line, attr | (curses.A_REVERSE if here else 0))
        if not shown:
            _put(scr, 2, "  no files match the filter", curses.A_DIM)
        _put(scr, h - 2, "-" * (w - 1))
        if filtering:
            footer = f"/{picker.filter}    {FILTER_HELP}"
        elif message:
            footer = message
        else:
            footer = HELP + (f"    filter: {picker.filter}" if picker.filter else "")
        _put(scr, h - 1, footer, curses.A_BOLD if message and not filtering else 0)
        scr.refresh()

        key = scr.get_wch()
        message = ""
        if key == curses.KEY_RESIZE:
            continue
        if key == curses.KEY_UP:
            picker.move(-1)
        elif key == curses.KEY_DOWN:
            picker.move(1)
        elif key == curses.KEY_PPAGE:
            picker.move(-rows)
        elif key == curses.KEY_NPAGE:
            picker.move(rows)
        elif filtering:
            if key in ENTER:
                filtering = False
            elif key == "\x1b":
                filtering = False
                picker.set_filter("")
            elif key in BACKSPACE:
                picker.set_filter(picker.filter[:-1])
            elif isinstance(key, str) and key.isprintable():
                picker.set_filter(picker.filter + key)
        elif key == "k":
            picker.move(-1)
        elif key == "j":
            picker.move(1)
        elif key in ("g", curses.KEY_HOME):
            picker.move(-len(shown))
        elif key in ("G", curses.KEY_END):
            picker.move(len(shown))
        elif key == " ":
            item = picker.current()
            if picker.toggle():
                picker.move(1)
            elif item is not None:
                message = f"{item.name} {unusable}"
        elif key == "a":
            picker.pick_all()
        elif key == "/":
            filtering = True
        elif key in ENTER:
            if picker.picked:
                return list(picker.picked)
            message = "nothing picked yet: space picks the file under the cursor"
        elif key == "\x1b" and picker.filter:
            picker.set_filter("")
        elif key in ("q", "\x1b"):
            return None

"""Add ``content=None`` to every ``edit`` that installs a CV2 layout.

Discord rejects an edit that sets ``IS_COMPONENTS_V2`` while the message still
carries text content ("Failing to do this will result in a 400 BAD REQUEST").
discord.py only sends ``content`` when the caller passes it, so an
``msg.edit(view=V2.simple(...))`` on a message that used to be plain text
silently 400s.  Passing ``content=None`` explicitly clears it, which is always
correct for a container message because the text lives in the container.
"""
import ast
import sys
from pathlib import Path

EDIT = {"edit", "edit_message", "edit_original_response"}


def _char_col(line, byte_col):
    return len(line.encode("utf-8")[:byte_col].decode("utf-8", "ignore"))


def offsets(src):
    lines = src.splitlines(keepends=True)
    starts = [0]
    for ln in lines:
        starts.append(starts[-1] + len(ln))
    return starts, lines


def pos(node, ctx):
    starts, lines = ctx
    return starts[node.lineno - 1] + _char_col(lines[node.lineno - 1], node.col_offset)


def main(paths):
    total = 0
    for p in paths:
        src = Path(p).read_text()
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            print(f"SKIP {p}: {e}")
            continue
        ctx = offsets(src)
        edits = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if name not in EDIT:
                continue
            kws = {k.arg: k for k in node.keywords}
            v = kws.get("view")
            if v is None or not ast.unparse(v.value).startswith("V2."):
                continue
            if "content" in kws or node.args:
                continue
            start = pos(f, ctx)
            open_paren = src.index("(", start)
            edits.append(open_paren + 1)
        if not edits:
            continue
        for i in sorted(edits, reverse=True):
            src = src[:i] + "content=None, " + src[i:]
        Path(p).write_text(src)
        print(f"{p}: {len(edits)}")
        total += len(edits)
    print("TOTAL", total)


if __name__ == "__main__":
    main(sys.argv[1:])

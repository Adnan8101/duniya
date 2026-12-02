"""Rewrite V2.embed_to_v2(discord.Embed(title=..., description=..., color=...))
into V2.simple(description, title=..., color=...) when only those kwargs are used.
AST-driven so nested parens / f-strings are handled correctly.
"""
import ast
import io
import sys
import tokenize
from pathlib import Path

ALLOWED = {"title", "description", "color"}


def offsets(src: str):
    lines = src.splitlines(keepends=True)
    starts = [0]
    for ln in lines:
        starts.append(starts[-1] + len(ln))
    return starts


def span(node, starts):
    return (starts[node.lineno - 1] + node.col_offset,
            starts[node.end_lineno - 1] + node.end_col_offset)


def is_embed_call(node):
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    return isinstance(f, ast.Attribute) and f.attr == "Embed" and isinstance(f.value, ast.Name) and f.value.id == "discord"


def is_bridge(node):
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    return (isinstance(f, ast.Attribute) and f.attr == "embed_to_v2"
            and isinstance(f.value, ast.Name) and f.value.id == "V2")


def main(paths):
    total = 0
    for p in paths:
        src = Path(p).read_text()
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            print(f"SKIP {p}: {e}")
            continue
        starts = offsets(src)
        edits = []
        for node in ast.walk(tree):
            if not is_bridge(node) or len(node.args) != 1:
                continue
            inner = node.args[0]
            if not is_embed_call(inner):
                continue
            kws = {k.arg: k for k in inner.keywords}
            if None in kws or not set(kws) <= ALLOWED:
                continue
            desc = kws.get("description")
            if desc is None:
                continue
            # build replacement from source segments
            def seg(k):
                s, e = span(k.value, starts)
                return src[s:e]
            parts = [seg(desc)]
            if "title" in kws:
                parts.append("title=" + seg(kws["title"]))
            if "color" in kws:
                parts.append("color=" + seg(kws["color"]))
            s, e = span(node, starts)
            edits.append((s, e, "V2.simple(" + ", ".join(parts) + ")"))
        if not edits:
            continue
        for s, e, new in sorted(edits, reverse=True):
            src = src[:s] + new + src[e:]
        Path(p).write_text(src)
        print(f"{p}: {len(edits)}")
        total += len(edits)
    print("TOTAL", total)


if __name__ == "__main__":
    main(sys.argv[1:])

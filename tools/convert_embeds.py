"""Rewrite legacy ``embed=`` send/edit call sites into Components V2 ``view=``.

This is a targeted, AST-driven codemod.  It never touches embed *construction*
(that is handled by the V2 bridge at runtime), it only swaps the keyword that is
handed to discord.py's send/edit methods:

    await ctx.send(embed=e)              -> await ctx.send(view=V2.embed_to_v2(e))
    await ctx.send(embed=e, view=v)      -> await ctx.send(view=V2.from_view(e, v))
    await msg.edit(embed=e, view=None)   -> await msg.edit(view=V2.embed_to_v2(e))

Only the affected call expression is re-serialised; the rest of the file keeps
its original formatting.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

SEND_METHODS = {
    "send",
    "reply",
    "edit",
    "edit_message",
    "edit_original_response",
    "respond",
    "send_message",
    "create_dm",
}

IMPORT_LINE = "from core.v2 import V2"


def _call_name(node: ast.Call):
    f = node.func
    if isinstance(f, ast.Attribute):
        return f.attr
    if isinstance(f, ast.Name):
        return f.id
    return None


def _is_none(node) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _expr(src: str) -> ast.expr:
    return ast.parse(src, mode="eval").body


def _abs_offsets(src: str):
    lines = src.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    return offsets


def _has_v2_import(tree: ast.Module) -> bool:
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "core.v2":
            return True
    return False


def _import_insert_offset(tree: ast.Module, src: str, offsets) -> int:
    last = None
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            last = node
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        else:
            break
    if last is None:
        return 0
    end = offsets[last.end_lineno - 1] + last.end_col_offset
    # move to the end of that line
    nl = src.find("\n", end)
    return len(src) if nl == -1 else nl + 1


def transform(src: str, path: str):
    tree = ast.parse(src)
    offsets = _abs_offsets(src)
    edits = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _call_name(node) not in SEND_METHODS:
            continue
        kw = {k.arg: k for k in node.keywords if k.arg}
        if "embed" not in kw:
            continue

        embed_kw = kw["embed"]
        view_kw = kw.get("view")
        embed_expr = embed_kw.value

        new_keywords = []
        for k in node.keywords:
            if k.arg in ("embed", "view"):
                continue
            new_keywords.append(k)

        if _is_none(embed_expr):
            # embed=None is a no-op; keep any real view untouched.
            if view_kw is not None and not _is_none(view_kw.value):
                new_keywords.append(view_kw)
        else:
            if view_kw is not None and not _is_none(view_kw.value):
                view_expr = _expr(f"V2.from_view({ast.unparse(embed_expr)}, {ast.unparse(view_kw.value)})")
            else:
                view_expr = _expr(f"V2.embed_to_v2({ast.unparse(embed_expr)})")
            new_keywords.append(ast.keyword(arg="view", value=view_expr))

        new_call = ast.Call(func=node.func, args=node.args, keywords=new_keywords)
        new_src = ast.unparse(new_call)

        start = offsets[node.lineno - 1] + node.col_offset
        end = offsets[node.end_lineno - 1] + node.end_col_offset
        edits.append((start, end, new_src))

    if not edits:
        return src, 0

    # Drop overlapping edits (nested calls) keeping the outermost.
    edits.sort(key=lambda e: (e[0], -e[1]))
    clean = []
    last_end = -1
    for start, end, text in edits:
        if start < last_end:
            continue
        clean.append((start, end, text))
        last_end = end

    out = src
    for start, end, text in reversed(clean):
        out = out[:start] + text + out[end:]

    if not _has_v2_import(tree):
        insert_at = _import_insert_offset(tree, src, offsets)
        out = out[:insert_at] + IMPORT_LINE + "\n" + out[insert_at:]

    return out, len(clean)


def main(argv):
    targets = [Path(p) for p in argv[1:]]
    total = 0
    for path in targets:
        src = path.read_text(encoding="utf-8")
        try:
            out, n = transform(src, str(path))
        except SyntaxError as exc:
            print(f"SKIP (syntax) {path}: {exc}")
            continue
        if n:
            path.write_text(out, encoding="utf-8")
            print(f"{path}: {n} call sites")
            total += n
        else:
            print(f"{path}: 0")
    print(f"TOTAL {total}")


if __name__ == "__main__":
    main(sys.argv)

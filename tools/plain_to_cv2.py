"""Wrap plain-string send/reply/edit calls in a CV2 container.

``await ctx.reply("You cannot kick a member with a higher or equal role.")``
becomes
``await ctx.reply(view=V2.simple("You cannot kick a member with a higher or equal role."))``

Only the presentation changes: every other keyword (``ephemeral``, ``delete_after``,
``allowed_mentions``, ``mention_author``, ``file``…) is left untouched.
"""
import ast
import re
import sys
from pathlib import Path

SEND = {
    "send", "reply", "respond", "send_message", "edit", "edit_message",
    "edit_original_response", "send_original_response",
}
SKIP_KW = {"view", "embed", "embeds"}
MAX_LEN = 3500


def offsets(src):
    """Return (line_start_char_offsets, lines) for character-based slicing."""
    lines = src.splitlines(keepends=True)
    starts = [0]
    for ln in lines:
        starts.append(starts[-1] + len(ln))
    return starts, lines


def _char_col(line: str, byte_col: int) -> int:
    """ast col_offset/end_col_offset are UTF-8 *byte* offsets -> convert."""
    return len(line.encode("utf-8")[:byte_col].decode("utf-8", "ignore"))


def span(node, ctx):
    starts, lines = ctx
    start_line = lines[node.lineno - 1]
    end_line = lines[node.end_lineno - 1]
    return (starts[node.lineno - 1] + _char_col(start_line, node.col_offset),
            starts[node.end_lineno - 1] + _char_col(end_line, node.end_col_offset))


def literal_len(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return len(node.value)
    return 0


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
            name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
            if name not in SEND:
                continue
            kws = {k.arg: k for k in node.keywords}
            if None in kws or SKIP_KW & set(kws):
                continue

            target = None          # node holding the message text
            drop_kw = None
            if node.args:
                a = node.args[0]
                if isinstance(a, (ast.Constant, ast.JoinedStr)):
                    if isinstance(a, ast.Constant) and not (isinstance(a.value, str) and a.value.strip()):
                        continue
                    if literal_len(a) > MAX_LEN:
                        continue
                    target = a
                else:
                    continue
            elif "content" in kws:
                a = kws["content"].value
                if not isinstance(a, (ast.Constant, ast.JoinedStr)):
                    continue
                if isinstance(a, ast.Constant) and not (isinstance(a.value, str) and a.value.strip()):
                    continue
                if literal_len(a) > MAX_LEN:
                    continue
                target = a
                drop_kw = kws["content"]
            else:
                continue

            s, e = span(target, ctx)
            text = src[s:e]
            # strip redundant u"" / f"" prefixes that add nothing
            new_kw = f"view=V2.simple({text})"

            if drop_kw is not None:
                ks, ke = span(drop_kw, ctx)
                # replace `content=<expr>` with `view=V2.simple(<expr>)`
                edits.append((ks, ke, new_kw))
            else:
                ts, te = span(target, ctx)
                edits.append((ts, te, new_kw))

        if not edits:
            continue
        for s, e, new in sorted(edits, reverse=True):
            src = src[:s] + new + src[e:]
        if "from core.v2 import V2" not in src:
            lines = src.split("\n")
            last = 0
            for i, ln in enumerate(lines[:60]):
                if re.match(r"^(from|import)\s", ln):
                    last = i
            lines.insert(last + 1, "from core.v2 import V2")
            src = "\n".join(lines)
        Path(p).write_text(src)
        print(f"{p}: {len(edits)}")
        total += len(edits)
    print("TOTAL", total)


if __name__ == "__main__":
    main(sys.argv[1:])

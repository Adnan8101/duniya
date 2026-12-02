import ast
from pathlib import Path

SEND = {"send", "reply", "edit", "edit_message", "edit_original_response", "respond", "send_message", "create_dm"}
bad = []
constructions = 0
bridged = 0
for p in Path(".").rglob("*.py"):
    if "__pycache__" in str(p):
        continue
    try:
        tree = ast.parse(p.read_text())
    except SyntaxError as e:
        print("SYNTAX", p, e)
        continue
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
            kws = [k.arg for k in node.keywords]
            if name in SEND and ("embed" in kws or "embeds" in kws):
                bad.append((str(p), node.lineno, name))
            if isinstance(f, ast.Attribute) and f.attr == "Embed":
                constructions += 1
            if isinstance(f, ast.Attribute) and f.attr in ("embed_to_v2", "from_view", "merge"):
                bridged += 1
print("direct embed= send/edit sites:", len(bad))
for b in bad[:20]:
    print("  ", b)
print("Embed constructions:", constructions)
print("bridge calls:", bridged)

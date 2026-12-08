"""verify_loggers_amend3_r2: function-level AST hashes of live/analysis/*.py at the A9r2 commit used by the second
verifier's W/L nulls (622265f, RULES A9r2), at 106ffb8 (RULES A9r3; HEAD 4d3528e already holds A9r4) and in the working tree (A9r4).
Writes results/verify_loggers_amend3_r2_hash.json. Read-only."""
import ast, hashlib, json, os, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ("common.py", "gex_eval.py", "whales_eval.py", "liq_eval.py", "run_all.py")
REVS = {"A9r2_622265f": "622265f", "A9r3_HEAD": "106ffb8", "A9r4_worktree": None}

def src(rev, f):
    if rev is None:
        return open(os.path.join(ROOT, "live", "analysis", f)).read()
    return subprocess.check_output(["git", "show", f"{rev}:trading/live/analysis/{f}"], cwd=ROOT).decode()

def items(text):
    out = {}
    for node in ast.parse(text).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            k = node.name
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            tg = node.targets if isinstance(node, ast.Assign) else [node.target]
            k = "=" + ",".join(ast.unparse(t) for t in tg)
        else:
            continue
        out[k] = hashlib.sha256(ast.dump(node, include_attributes=False).encode()).hexdigest()[:16]
    return out

res = {"files": {}, "changed": {}}
for f in FILES:
    h = {r: items(src(v, f)) for r, v in REVS.items()}
    res["files"][f] = {r: hashlib.sha256(src(v, f).encode()).hexdigest()[:16] for r, v in REVS.items()}
    keys = sorted(set().union(*h.values()))
    for a, b in (("A9r2_622265f", "A9r3_HEAD"), ("A9r3_HEAD", "A9r4_worktree")):
        ch = [k for k in keys if h[a].get(k) != h[b].get(k)]
        res["changed"][f"{f}:{a}->{b}"] = ch
json.dump(res, open(os.path.join(ROOT, "results", "verify_loggers_amend3_r2_hash.json"), "w"), indent=1)
for k, v in res["changed"].items():
    print(k, v)
print(json.dumps(res["files"], indent=0))

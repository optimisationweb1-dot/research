"""verify_loggers_amend3: which statistics code changed between the last commit (HEAD, A9r2 code under which the second
verifier's hl/liq null CSVs were produced) and the working tree (A9r3)? Function-level sha256 via ast.
    cd trading && python3 results/verify_loggers_amend3_hash.py   -> results/verify_loggers_amend3_hash.json"""
import ast, hashlib, json, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); TR = os.path.dirname(HERE)
FILES = ["live/analysis/common.py", "live/analysis/whales_eval.py", "live/analysis/liq_eval.py",
         "live/analysis/gex_eval.py", "live/analysis/run_all.py"]


def units(src):
    tree = ast.parse(src)
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            out[node.name] = hashlib.sha256(ast.dump(node).encode()).hexdigest()[:16]
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            tg = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in tg:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        out["=" + n.id] = hashlib.sha256(ast.dump(node).encode()).hexdigest()[:16]
    return out


res = {}
for f in FILES:
    old = subprocess.run(["git", "show", f"HEAD:trading/{f}"], cwd=TR, capture_output=True, text=True).stdout
    new = open(os.path.join(TR, f)).read()
    a, b = units(old), units(new)
    res[f] = {"file_sha_head": hashlib.sha256(old.encode()).hexdigest(), "file_sha_now": hashlib.sha256(new.encode()).hexdigest(),
              "changed": sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k)), "n_units": len(b)}
json.dump(res, open(os.path.join(HERE, "verify_loggers_amend3_hash.json"), "w"), indent=1)
for f, r in res.items():
    print(f, "same file" if r["file_sha_head"] == r["file_sha_now"] else "CHANGED", r["changed"])

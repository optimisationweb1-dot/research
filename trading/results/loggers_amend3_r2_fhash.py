#!/usr/bin/env python3
"""loggers_amend3_r2: which functions / constants of live/analysis changed between git HEAD (rules A9r3, as verified
in results/verify_loggers_amend3.md) and the working tree (rules A9r4). AST dump per top-level function / class /
assignment, sha256. -> results/loggers_amend3_r2_fhash.json
    cd trading && python3 results/loggers_amend3_r2_fhash.py"""
import ast
import hashlib
import json
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
TRADING = os.path.dirname(HERE)
FILES = ("common.py", "gex_eval.py", "whales_eval.py", "liq_eval.py", "run_all.py")


def units(src):
    out = {}
    for node in ast.parse(src).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            name = node.name
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            tg = node.targets if isinstance(node, ast.Assign) else [node.target]
            name = ",".join(ast.unparse(t) for t in tg)
        else:
            continue
        out[name] = hashlib.sha256(ast.dump(node, include_attributes=False).encode()).hexdigest()[:16]
    return out


def main():
    res = {}
    for f in FILES:
        rel = f"live/analysis/{f}"
        head = subprocess.run(["git", "show", f"HEAD:trading/{rel}"], cwd=TRADING, capture_output=True, text=True,
                              check=True).stdout
        with open(os.path.join(TRADING, rel)) as fh:
            work = fh.read()
        a, b = units(head), units(work)
        res[rel] = {"file_identical": head == work,
                    "changed": sorted(k for k in set(a) & set(b) if a[k] != b[k]),
                    "added": sorted(set(b) - set(a)), "removed": sorted(set(a) - set(b))}
    with open(os.path.join(HERE, "loggers_amend3_r2_fhash.json"), "w") as fh:
        json.dump(res, fh, indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()

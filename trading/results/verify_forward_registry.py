"""verify_forward step 1: independent audit of results/forward_registry.json.

Does NOT import strategies.forward_*. Reads the September result JSONs from the git commit that
closed the research (3cc406d, 2026-10-01) AND from the working tree, and compares every frozen
field with the registry.

    python3 results/verify_forward_registry.py
"""
import glob
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SEP_COMMIT = "3cc406d"
NEED = {"module", "fn", "tf", "selected_params", "load"}


def sep_files():
    out = subprocess.run(["git", "-C", REPO, "ls-tree", "--name-only", SEP_COMMIT, "trading/results/"],
                         capture_output=True, text=True, check=True).stdout.split()
    return [p for p in out if p.endswith(".json")]


def sep_json(path):
    raw = subprocess.run(["git", "-C", REPO, "show", f"{SEP_COMMIT}:{path}"], capture_output=True, check=True).stdout
    return raw


def key(d):
    return json.dumps([d["module"], d["fn"], d["tf"], d["selected_params"], d["load"]], sort_keys=True)


def main():
    reg = json.load(open(os.path.join(HERE, "forward_registry.json")))
    rows = {r["id"]: r for r in reg["configs"]}
    out = {"registry_n": len(rows)}

    # ---- eligible files, counted from the September commit
    elig, changed, not_runner = {}, [], 0
    for p in sep_files():
        stem = os.path.basename(p)[:-5]
        raw = sep_json(p)
        try:
            d = json.loads(raw)
        except Exception:
            continue
        if not (isinstance(d, dict) and NEED <= set(d)):
            not_runner += 1
            continue
        elig[stem] = d
        wt = os.path.join(HERE, stem + ".json")
        if not os.path.exists(wt) or hashlib.sha256(open(wt, "rb").read()).hexdigest() != hashlib.sha256(raw).hexdigest():
            changed.append(stem)
    out["sep_commit_runner_files"] = len(elig)
    out["sep_commit_other_json"] = not_runner
    out["runner_files_changed_since_sep"] = changed
    # runner-format files that exist only in the working tree (created after September)
    wt_only = []
    for p in glob.glob(os.path.join(HERE, "*.json")):
        stem = os.path.basename(p)[:-5]
        if stem in elig or stem.startswith(("forward_", "verify_forward")):
            continue
        try:
            d = json.load(open(p))
        except Exception:
            continue
        if isinstance(d, dict) and NEED <= set(d):
            wt_only.append(stem)
    out["runner_files_only_in_worktree"] = sorted(wt_only)

    # ---- duplicates (same module/fn/tf/params/load)
    seen, dups = {}, []
    for stem in sorted(elig, key=lambda s: (s.startswith("verify_"), s)):
        k = key(elig[stem])
        if k in seen:
            dups.append((stem, seen[k]))
        else:
            seen[k] = stem
    out["unique_configs"] = len(seen)
    out["duplicates"] = dups
    out["missing_in_registry"] = sorted(set(seen.values()) - set(rows))
    out["extra_in_registry"] = sorted(set(rows) - set(seen.values()))
    # duplicates: do the two files agree on the numbers?
    dd = []
    for a, b in dups:
        A, B = elig[a]["selected_OOS"], elig[b]["selected_OOS"]
        dd.append({"dup": a, "orig": b, "dup_OOS": [A.get("n"), A.get("avg_R")], "orig_OOS": [B.get("n"), B.get("avg_R")]})
    out["duplicate_numbers"] = dd

    # ---- field-by-field comparison
    diffs = []
    for stem, r in rows.items():
        d = elig.get(stem)
        if d is None:
            continue
        for f, g in (("module", "module"), ("fn", "fn"), ("tf", "tf"), ("params", "selected_params"), ("load", "load"),
                     ("symbols", "symbols")):
            if r.get(f) != d.get(g):
                diffs.append((stem, f, r.get(f), d.get(g)))
        for blk, src in (("prior_IS", "selected_IS"), ("prior_OOS", "selected_OOS")):
            for k, v in r[blk].items():
                if d[src].get(k) != v:
                    diffs.append((stem, blk + "." + k, v, d[src].get(k)))
        hv = (d.get("selected_OOS_harsh_costs") or {}).get("avg_R")
        if hv != r["prior_OOS_harsh_avg_R"]:
            diffs.append((stem, "harsh", r["prior_OOS_harsh_avg_R"], hv))
    out["field_diffs"] = diffs

    # ---- formal class recomputed
    def fclass(d):
        oos = d["selected_OOS"]
        avg = oos.get("avg_R")
        if avg is None or avg <= 0:
            return "NO_EDGE"
        per = d.get("selected_OOS_per_symbol", {})
        pos = sum(1 for v in per.values() if (v.get("avg_R") or 0) > 0)
        share = (d.get("all_configs_OOS_avgR") or {}).get("share_positive")
        ok = ((oos.get("t_stat") or 0) >= 2 and ((d.get("selected_OOS_harsh_costs") or {}).get("avg_R") or 0) > 0
              and pos >= 6 and share is not None and share >= 0.5)
        return "PROMISING" if ok else "WEAK"
    cls, cdiff = {}, []
    for stem, r in rows.items():
        c = fclass(elig[stem]) if stem in elig else None
        cls[c] = cls.get(c, 0) + 1
        if c != r["formal_class"]:
            cdiff.append((stem, r["formal_class"], c))
    out["formal_class_counts_recomputed"] = cls
    out["formal_class_diffs"] = cdiff
    out["promising"] = [(s, r["fn"], r["tf"], r["params"], r["prior_OOS"]["n"], r["prior_OOS"]["avg_R"], r["prior_OOS"]["t_stat"])
                        for s, r in rows.items() if r["formal_class"] == "PROMISING"]
    out["symbols_non_default"] = sorted({json.dumps(r["symbols"]) for r in rows.values()})
    out["funding_signal_n"] = sum(1 for r in rows.values() if r["funding_signal"])
    out["metrics_n"] = sum(1 for r in rows.values() if r["load"].get("metrics"))
    out["funding_load_n"] = sum(1 for r in rows.values() if r["load"].get("funding"))
    out["by_tf"] = {}
    for r in rows.values():
        out["by_tf"][r["tf"]] = out["by_tf"].get(r["tf"], 0) + 1
    out["primary"] = reg["primary"]
    for pid, c in reg["primary"].items():
        d = elig[c["registry_id"]]
        out[pid + "_orig"] = {"module": d["module"], "fn": d["fn"], "tf": d["tf"], "params": d["selected_params"],
                              "load": d["load"], "symbols": d.get("symbols"), "IS": [d["selected_IS"]["n"], d["selected_IS"]["avg_R"]],
                              "OOS": [d["selected_OOS"]["n"], d["selected_OOS"]["avg_R"], d["selected_OOS"]["t_stat"]]}
    json.dump(out, open(os.path.join(HERE, "verify_forward_registry.json"), "w"), indent=1, default=str)
    for k, v in out.items():
        s = json.dumps(v, default=str)
        print(k, ":", s if len(s) < 1500 else s[:1500] + " ...")


if __name__ == "__main__":
    sys.exit(main())

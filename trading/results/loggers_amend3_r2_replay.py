#!/usr/bin/env python3
"""A9.15 (F13) + A9.23 (F23, MDE) replay of daily reports around the look under rules A9r4, key loggers_amend3_r2
(copy of results/loggers_amend3_replay.py with the MDE checks and the A9.21 calendar line added).

Synthetic state (live.analysis.synth, 124 days, planted strong effects, logger formats v1+v2 like an upgraded server)
and the REAL daily entry point run_all.run(now=...) on selected days around the look of day 120: before the hiding window
(day 109), inside it (110, 116, 122) and after the look is frozen (day 123.5). For every day: which families are hidden,
every estimate key holding a number anywhere in exploratory_results of the hidden families (must be none), and whether
section 4 of the report prints numbers of the hidden families.

    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/loggers_amend3_r2_replay.py OUT_DIR
Writes results/loggers_amend3_r2_replay.json.
"""
import json
import os
import re
import shutil
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from live.analysis import run_all, synth  # noqa: E402

KEYS = set(run_all.HIDE_KEYS) | {"mde"}            # A9.23: MDE hidden too


def est_paths(o, path=""):
    out = []
    if isinstance(o, dict):
        for k, v in o.items():
            p = f"{path}.{k}" if path else str(k)
            if k in KEYS and isinstance(v, (int, float)) and not isinstance(v, bool) and np.isfinite(v):
                out.append(p)
            out += est_paths(v, p)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            out += est_paths(v, f"{path}[{i}]")
    return out


def main():
    root = sys.argv[1]
    shutil.rmtree(root, ignore_errors=True)
    synth.generate(root, days=124, seed=11, effect="strong")
    st, px = os.path.join(root, "state"), "dir:" + os.path.join(root, "prices")
    T0 = pd.Timestamp(synth.START)
    rows = []
    for day in (109.0, 110.0, 116.0, 122.0, 123.5):
        now = T0 + pd.Timedelta(days=day, hours=1)
        res, text = run_all.run(state=st, prices_src=px, secondary=True, quiet=True, now=now)
        js = json.load(open(os.path.join(st, "analysis_report.json")))
        hid = js["hidden_before_look"]
        frozen = {f: set((js["confirmatory"]["families"].get(f) or {}).get("tests") or {}) for f in ("gex", "hl", "liq")}
        leaks = {}
        for fam in hid:
            r = js["exploratory_results"][fam]
            paths = est_paths({"tests": [t for t in r["tests"] if t["id"] not in frozen[fam]],
                               "secondary": [t for t in r.get("secondary", []) if t["id"] not in frozen[fam]],
                               "desc": r.get("desc", {})})
            leaks[fam] = paths[:20]
        sec4 = text.split("## 4.")[1].split("## 5.")[0]
        num_lines = [ln for ln in sec4.splitlines() if re.search(r"t_day [+-]\d|\(t [+-]\d|\d\.\d+%", ln)]
        sec3 = text.split("## 3.")[1].split("## 4.")[0]
        mde_cells = [ln.split("|")[9].strip() for ln in sec3.splitlines() if ln.startswith("| ") and ln.count("|") >= 11
                     and not ln.startswith("| id")]
        cal_line = [ln for ln in sec4.splitlines() if "недельным календарём" in ln]
        rows.append({"day": day, "hidden": hid, "leak_paths": leaks, "n_leak": sum(len(v) for v in leaks.values()),
                     "sec4_number_lines": num_lines[:6], "sec3_hidden_cells": sec3.count(f"| {run_all.HIDDEN_CELL} "),
                     "frozen_tests": {f: sorted(v) for f, v in frozen.items()},
                     "sec3_mde_cells": mde_cells, "sec4_calendar_line": cal_line[:1], "rules": js.get("rules"),
                     "verdict_words_before_look": ("CONFIRMED_STAT" in text or "CANDIDATE" in text) and day < 123})
        print(day, {f: v.get("tests") for f, v in hid.items()}, "leaks", rows[-1]["n_leak"], "sec4 numeric lines",
              len(num_lines), "sec3 hidden cells", rows[-1]["sec3_hidden_cells"], "MDE cells", mde_cells,
              cal_line[:1], flush=True)
    json.dump(rows, open(os.path.join(HERE, "loggers_amend3_r2_replay.json"), "w"), indent=1, default=str)
    shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()

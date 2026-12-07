"""End-to-end run_all on 248-day synthetic states (strong / noise): look at day 124, A9.9 replication at day 248.

    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/loggers_amend2_r2_e2e248.py [WORKDIR]
-> results/loggers_amend2_r2_e2e248.json (reports in WORKDIR, default: a temp folder)
"""
import json, os, shutil, sys, tempfile, time
import pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from live.analysis import run_all, synth, common as C
root = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="e2e248_")
shutil.rmtree(root, ignore_errors=True)
T0 = pd.Timestamp(synth.START)
out = {}
for effect, seed in (("strong", 11), ("noise", 12)):
    t = time.time()
    d = os.path.join(root, effect)
    synth.generate(d, days=248, seed=seed, effect=effect, fmt="v2")
    st, px = os.path.join(d, "state"), "dir:" + os.path.join(d, "prices")
    tg = time.time() - t
    r1, txt1 = run_all.run(state=st, prices_src=px, secondary=True, quiet=True, now=T0 + pd.Timedelta(days=124))
    r2, txt2 = run_all.run(state=st, prices_src=px, secondary=True, quiet=True, now=T0 + pd.Timedelta(days=248))
    fz = json.load(open(os.path.join(st, run_all.FROZEN_NAME)))["families"]
    rows = {tid: (r["verdict"], (r.get("replication") or {}).get("verdict"), r["final"]["verdict"], r["final"]["pending"])
            for f in fz.values() for tid, r in f["tests"].items()}
    out[effect] = {"gen_s": round(tg), "total_s": round(time.time() - t), "rows": rows,
                   "lines": [len(txt1.splitlines()), len(txt2.splitlines())]}
    open(os.path.join(root, f"report_{effect}_d124.md"), "w").write(txt1)
    open(os.path.join(root, f"report_{effect}_d248.md"), "w").write(txt2)
    print(effect, json.dumps(out[effect], ensure_ascii=False), flush=True)
json.dump(out, open(os.path.join(HERE, "loggers_amend2_r2_e2e248.json"), "w"), indent=1, ensure_ascii=False)

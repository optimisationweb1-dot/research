"""verify_loggers_amend3: how much does the LAST VISIBLE day before the A9.12 window (day 109) already tell about the
look of day 120? (A design property of the 10-day window, not a code leak.) REAL evaluate; exploratory pass of day 109
approximated by evaluate(cutoff = T0 + 109 d, placebo off); look = evaluate(cutoff = T0 + 120 d).
GEX: own null worlds (verify_loggers_amend3_lib), hl / liq: second verifier's generators (read-only).
    -> results/verify_loggers_amend3_peek.csv"""
import os, sys
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import verify_loggers_amend3_lib as A  # noqa: E402
import verify_loggers_amend3_null as NA  # noqa: E402
import verify_loggers_amend2_r2_null as N2  # noqa: E402
V, C = A.V, A.C
DAY = pd.Timedelta(days=1)
PATH = os.path.join(HERE, "verify_loggers_amend3_peek.csv")


def main(n=90):
    rows = []
    plans = {"gex": NA.plan()[:: max(len(NA.plan()) // n, 1)][:n], "hl": N2.plan("hl")[::5][:n], "liq": N2.plan("liq")[::5][:n]}
    for fam, plan in plans.items():
        for spec in plan:
            if fam == "gex":
                gm, lm, src, t0 = spec
                sc = 1.0 if src == "BTC" else 20.0
                world = A.g_world(gm, lm, (src, sc), t0, 130, 1)
                al, model = {"BTC": (src, sc)}, f"{gm}/{lm}"
            else:
                model, src, t0 = spec
                world, alias = N2.world_of(fam, model, src, t0)
                al = {k: (v, 1.0) for k, v in alias.items()}
            V.install(fam, world)
            T0 = pd.Timestamp(V.first_record(fam, world))
            prices = V.AliasPrices(al, t0 - 45 * DAY, t0 + 135 * DAY)
            ev = V.make_evaluate(fam, prices, "x", {})
            e109 = {t["id"]: t for t in ev(fam, T0 + 109 * DAY, None, placebo=False)["tests"]}
            look = ev(fam, T0 + 120 * DAY, None)
            for t in look["tests"]:
                s = V.summ(t)
                v = e109[t["id"]]
                rows.append({"fam": fam, "model": model, "src": src, "t0": t0.isoformat(), "test": t["id"],
                             "look_v": s["v"], "look_t": s["t"], "d109_conf_t": C.decision_t(v.get("conf") or {})[0],
                             "d109_full_t": (v.get("full") or {}).get("t_day")})
            print(fam, model, src, f"{t0:%Y-%m-%d}", flush=True)
        pd.DataFrame(rows).to_csv(PATH, index=False)
    d = pd.DataFrame(rows)
    for tid, x in d.groupby("test"):
        x = x.replace([np.inf, -np.inf], np.nan).dropna(subset=["look_t", "d109_conf_t"])
        print(tid, len(x), "corr(look t, day-109 CONF t) %.2f" % np.corrcoef(x.look_t, x.d109_conf_t)[0, 1])


if __name__ == "__main__":
    main()

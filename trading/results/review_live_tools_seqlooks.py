"""Review 2026-12-07: false-positive rate of the analysis verdict when run_all is re-run every day (deploy/jobs.conf:
analysis every=1d) with the sliding 60/40 EXP/CONF split, under the null (no effect).
Model: events/day ~ Poisson(rate), iid N(0,1) outcomes, day-clustered t on CONF; 'hit' = |t_CONF| >= 3 and the
same sign as EXP (the CONFIRMED_STAT t-condition; placebo p and economic size are ignored -> upper bound).
Run: python3 results/review_live_tools_seqlooks.py"""
import numpy as np


def tday(x, d):
    if len(x) < 3:
        return 0.0
    u = np.unique(d)
    if len(u) < 3:
        return 0.0
    s = np.array([x[d == k].sum() for k in u])
    m = x.mean()
    resid = np.array([(x[d == k] - m).sum() for k in u])
    se = np.sqrt((resid ** 2).sum() * len(u) / (len(u) - 1)) / len(x)
    return m / se if se > 0 else 0.0


def main(sims=2000, rate=8.0, first=40, last=120, seed=7):
    rng = np.random.default_rng(seed)
    any_hit, last_hit = 0, 0
    for _ in range(sims):
        n = rng.poisson(rate, last)
        day = np.repeat(np.arange(last), n)
        x = rng.standard_normal(len(day))
        hit = False
        for D in range(first, last + 1):
            cut = int(round(D * 0.6))
            e, c = day < cut, (day >= cut) & (day < D)
            te, tc = tday(x[e], day[e]), tday(x[c], day[c])
            h = abs(tc) >= 3 and np.sign(tc) == np.sign(te)
            hit |= h
            if D == last and h:
                last_hit += 1
        any_hit += hit
    print(f"null, {sims} sims, {rate} events/day: P(hit at the single look day {last}) = {last_hit / sims:.4f}; "
          f"P(hit at ANY daily look days {first}..{last}) = {any_hit / sims:.4f}")


if __name__ == "__main__":
    main()

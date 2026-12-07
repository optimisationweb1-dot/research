#!/usr/bin/env python3
"""One command: evaluate the three loggers with the pre-registered tests and write a short report.

    cd ~/research/trading && python3 -m live.analysis.run_all

Reads   live/state/{gex,hl,liq}/   (missing folders, gaps, partial files and old/new formats are tolerated)
Prices  5m perp candles: data.binance.vision for history + BingX (ccxt) for the last days, cached in
        live/state/analysis_cache/
Writes  live/state/analysis_report.md  (< 150 lines, safe to paste into chat: no keys, no account data)
        live/state/analysis_report.json (all numbers)
Protocol: trading/research/loggers_prereg.md. Nothing here places orders or needs API keys.
"""
import argparse
import json
import math
import os
import sys
import time
import traceback

import numpy as np
import pandas as pd

from . import common as C
from . import gex_eval, liq_eval, whales_eval

MAX_LINES = 150
FAMILIES = (("gex", "GEX"), ("hl", "киты Hyperliquid"), ("liq", "ликвидации"))
PRIMARY = {"gex": ["G1", "G4", "G2", "G3"], "hl": ["W1", "W2"], "liq": ["L1", "L2"]}


def _est(st, unit):
    v = (st or {}).get("est", float("nan"))
    if v is None or not np.isfinite(v):
        return "n/a"
    return f"{100 * v:+.3f}%" if unit.startswith("ret") else f"{v:+.3f}"


def _t(st, key="t_day"):
    v = (st or {}).get(key, float("nan"))
    return "n/a" if v is None or not np.isfinite(v) else f"{v:+.2f}"


def _p(st):
    v = (st or {}).get("p", float("nan"))
    return "n/a" if v is None or not np.isfinite(v) else f"{v:.3f}"


def _n(st):
    st = st or {}
    return str(st.get("n_real", st.get("n_events", st.get("n", 0))) or 0)


def _dt(x):
    try:
        return pd.Timestamp(x).strftime("%Y-%m-%d %H:%M")
    except Exception:  # noqa: BLE001
        return "n/a"


def _mb(b):
    return f"{(b or 0) / 1e6:.1f}"


def crashed(family, e):
    msg = f"analysis error in {family}: {type(e).__name__}: {str(e)[:120]}"
    tests = [{"id": i, "label": i, "primary": True, "family": family, "verdict": "INSUFFICIENT", "why": msg, "n": 0,
              "full": {}, "exp": {}, "conf": {}} for i in PRIMARY[family]]
    tb = traceback.format_exc().strip().splitlines()
    return {"inventory": {}, "tests": tests, "secondary": [], "desc": {},
            "warnings": [msg + " | " + (tb[-3].strip() if len(tb) >= 3 else "")]}


def select_secondary(res):
    """Pre-registered: secondary variants are ranked on EXP only; the 3 best by |t_day| per family are read on CONF."""
    rows = []
    for fam, _ in FAMILIES:
        sec = [s for s in res[fam].get("secondary", []) if np.isfinite((s.get("exp") or {}).get("t_day", np.nan))
               and s.get("verdict") != "INSUFFICIENT"]          # prereg amendment A2
        p = [C.norm_p(s["exp"]["t_day"]) for s in sec]
        q = C.bh_q(p)
        for s, qq in zip(sec, q):
            s["q_exp"] = float(qq)
        sec.sort(key=lambda s: -abs(s["exp"]["t_day"]))
        for i, s in enumerate(sec):
            s["selected"] = i < 3
            rows.append(s)
    return rows


def build_report(res, prices, args, elapsed):
    L = []
    now = C.utcnow()
    L.append(f"# Отчёт по логгерам — {now:%Y-%m-%d %H:%M} UTC")
    L.append("Протокол: `trading/research/loggers_prereg.md`. EXP = первые 60% периода, CONF = последние 40%. "
             f"Подтверждение: |t| ≥ {C.T_STAR} и p плацебо ≤ {C.P_STAR} на CONF. Исследование, не сигнал к торговле.")
    L.append("")
    L.append("## 1. Данные")
    L.append("| логгер | файлов | снимков / строк | первый | последний | дней | покрытие | макс. пропуск, ч | МБ |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for fam, _name in FAMILIES:
        inv = res[fam].get("inventory") or {}
        if not inv.get("n"):
            L.append(f"| {fam} | {inv.get('files', 0)} | 0 | — | — | 0 | — | — | {_mb(inv.get('bytes'))} |")
            continue
        cov = inv.get("coverage")
        L.append(f"| {fam} | {inv.get('files', 0)}{'+' + str(inv['ext_files']) if inv.get('ext_files') else ''} | "
                 f"{inv['n']} | {_dt(inv.get('first'))} | {_dt(inv.get('last'))} | {inv.get('days', 0)} | "
                 f"{'n/a' if cov is None else f'{100 * cov:.0f}%'} | {inv.get('max_gap_h', 'n/a')} | {_mb(inv.get('bytes'))} |")
    g, h, q = (res[f].get("inventory") or {} for f in ("gex", "hl", "liq"))
    if g.get("n"):
        L.append(f"- gex: формат v1 {g.get('v1', 0)} / v2 {g.get('v2', 0)} снимков; без ошибок: Deribit BTC "
                 f"{100 * g.get('deribit_BTC_ok', 0):.0f}%, ETH {100 * g.get('deribit_ETH_ok', 0):.0f}%, "
                 f"IBIT {100 * g.get('ibit_ok', 0):.0f}%; дней с покрытием ≥ 80%: {g.get('good_days', 0)}; "
                 f"битых строк {g.get('bad_lines', 0)}")
    if h.get("n"):
        dsc = res["hl"].get("desc") or {}
        L.append(f"- hl: кошельков {h.get('wallets', 0)} (список v1 {h.get('wallets_av', 0)}, расширенный "
                 f"{h.get('wallets_ext', 0)}); с позициями (медиана на снимок) {h.get('med_wallets_with_pos', 0):.0f}; "
                 f"классы {dsc.get('classes', {})}; дней с покрытием ≥ 80%: {h.get('good_days', 0)}; "
                 f"битых строк {h.get('bad_lines', 0)}")
    if q.get("n"):
        L.append(f"- liq: строк по биржам {q.get('rows_by_exchange', {})}; формат v1 {q.get('rows_v1', 0)} / v2 "
                 f"{q.get('rows_v2', 0)}; покрытие по биржам {q.get('coverage_by_exchange', {})}; "
                 f"строк без USD {q.get('usd_missing_rows', 0)}; битых строк {q.get('bad_lines', 0)}")
    used = ", ".join(f"{k}: {v}" for k, v in sorted(prices.used.items())) or "не загружались"
    L.append(f"- цены 5m: {used}")
    L.append("")
    L.append("## 2. Первичные тесты (8, параметры заморожены)")
    L.append("| id | n | оценка (всё) | t_day | t_week | EXP | CONF | t CONF | p CONF | MDE | вердикт |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|")
    why = []
    for fam, _ in FAMILIES:
        for t in res[fam]["tests"]:
            u = t.get("unit", "ret")
            tc, which = C.decision_t(t.get("conf") or {})
            mde = t.get("mde", float("nan"))
            mde_s = "n/a" if mde is None or not np.isfinite(mde) else (f"{100 * mde:.2f}%" if u.startswith("ret") else f"{mde:.2f}")
            L.append(f"| {t['id']} | {_n(t.get('full'))} | {_est(t.get('full'), u)} | {_t(t.get('full'))} | "
                     f"{_t(t.get('full'), 't_week')} | {_est(t.get('exp'), u)} | {_est(t.get('conf'), u)} | "
                     f"{'n/a' if not np.isfinite(tc) else f'{tc:+.2f} ({which})'} | {_p(t.get('conf'))} | {mde_s} | "
                     f"**{t['verdict']}** |")
            why.append(f"- {t['id']}: {t.get('label', '')}. {t['verdict']}: {t.get('why', '')}")
    L += why
    L.append("Единицы: G1, G4, L1, L2 — разница доходности «событие минус плацебо» (>0 = отскок/разворот); "
             "G2 — коэффициент при «гамма < 0» в ln RV; G3 — добавка к автокорреляции при гамма < 0; "
             "W1, W2 — доходность за 24 ч на 1σ сигнала. MDE — минимальный эффект, который такая выборка "
             "способна обнаружить (|t| ≥ 3, мощность 80%).")
    L.append("")
    L.append("## 3. Описательно (без вердикта)")
    dg, dh, dl = (res[f].get("desc") or {} for f in ("gex", "hl", "liq"))
    if dg:
        L.append(f"- GEX, касания реальных уровней по (корзина/тип): {dg.get('touches_by_level', {})}; "
                 f"плацебо-касаний {dg.get('touches_placebo', 0)}")
        g1 = next((t for t in res["gex"]["tests"] if t["id"] == "G1"), {})
        if g1.get("real_vs0"):
            L.append(f"- GEX стены: «разворот первым» — реальные {C.fmt(g1.get('rev_real'))}, плацебо "
                     f"{C.fmt(g1.get('rev_plac'))}; средняя 1h-доходность реальных касаний против нуля "
                     f"{_est(g1['real_vs0'], 'ret')} (t_day {_t(g1['real_vs0'])})")
        L.append("- GEX: доля снимков с отрицательной гаммой all/0dte/1dte: "
                 + " / ".join(C.fmt(dg.get(f"share_neg_{b}")) for b in ("all", "0dte", "1dte"))
                 + "; медианное расстояние уровней all от цены (call/put/zero): "
                 + " / ".join(C.fmt(dg.get(f"dist_med_all_{t}"), 3) for t in gex_eval.TYPES))
        ib = dg.get("ibit") or {}
        if ib:
            L.append(f"- IBIT против Deribit: IBIT есть в {100 * ib.get('ibit_ok_share', 0):.0f}% снимков, свежих "
                     f"{ib.get('n_fresh', 0)} ({100 * ib.get('fresh_share', 0):.0f}%); совпадение знака гаммы "
                     f"{C.fmt(ib.get('sign_agree'))}; Спирмен уровней {C.fmt(ib.get('spearman_level'))}, 1h-изменений "
                     f"{C.fmt(ib.get('spearman_chg_1h'))}; разрыв стен call/put {C.fmt(ib.get('call_wall_gap_med'), 3)} / "
                     f"{C.fmt(ib.get('put_wall_gap_med'), 3)}; ошибка пересчёта v1 вне торгов США (медиана / p90) "
                     f"{C.fmt(ib.get('stale_wall_err_med'), 3)} / {C.fmt(ib.get('stale_wall_err_p90'), 3)}")
        if dg.get("v2_alt_sign"):
            L.append(f"- GEX v2 (сырые данные): медиана гамма коллов / гамма путов "
                     f"{C.fmt(dg['v2_alt_sign'].get('call_put_gamma_ratio_med'))}; "
                     f"доля отрицательной наивной гаммы {C.fmt(dg['v2_alt_sign'].get('naive_neg_share'))}")
    if dh:
        L.append(f"- Киты: активных кошельков первичной популяции (медиана) {dh.get('med_active_P', 0):.0f}, всех "
                 f"{dh.get('med_active_all', 0):.0f}; доля списка v1 без единой перп-позиции "
                 f"{C.fmt(dh.get('share_av_without_positions'))}; событий ≥ $5 млн: {dh.get('events', 'n/a')}")
        nets = [f"{c} {dh[f'net_now_{c}'] / 1e6:+.1f}/{dh[f'gross_now_{c}'] / 1e6:.1f}"
                for c in C.PRIMARY_COINS if f"net_now_{c}" in dh]
        if nets:
            L.append("- Киты сейчас, нетто/брутто $ млн (первичная популяция): " + "; ".join(nets))
        w1 = next((t for t in res["hl"]["tests"] if t["id"] == "W1"), {})
        if w1.get("follow_full"):
            L.append(f"- Киты W1 «следовать за потоком при |z| ≥ 1»: средняя 24h-доходность "
                     f"{_est(w1['follow_full'], 'ret')} (n {w1['follow_full'].get('n', 0)}, t_day {_t(w1['follow_full'])})")
    if dl:
        L.append(f"- Ликвидации: каскадов {dl.get('cascades', 0)} {dl.get('cascades_by', {})}; с подобранным плацебо "
                 f"{C.fmt(dl.get('matched_share'))}")
        for side, nm in (("long", "лонг-каскады"), ("short", "шорт-каскады")):
            if f"raw_{side}_y1h" in dl:
                L.append(f"- {nm}: доходность в сторону разворота 15m / 1h / 4h "
                         + " / ".join(f"{_est(dl[f'raw_{side}_{c}'], 'ret')} (t {_t(dl[f'raw_{side}_{c}'])})"
                                      for c in ("y15m", "y1h", "y4h")) + f", n {dl[f'raw_{side}_y1h'].get('n', 0)}")
        if dl.get("side_check"):
            L.append("- Проверка сторон (доля USD, где сторона согласуется с движением цены; норма ≥ 0,65): "
                     + "; ".join(f"{k} {v[0]:.2f} (n {v[1]})" for k, v in sorted(dl["side_check"].items())))
        for n in (dl.get("notes") or [])[:3]:
            L.append(f"- {n}")
    L.append("")
    sec = select_secondary(res)
    if sec:
        L.append("## 4. Вторичные варианты (разведка на EXP; по 3 лучших на семейство прочитаны на CONF)")
        L.append("| id | n EXP | EXP | t_day EXP | q (BH) | CONF | t CONF | p CONF | вердикт |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for s in [x for x in sec if x.get("selected")]:
            u = s.get("unit", "ret")
            tc, which = C.decision_t(s.get("conf") or {})
            L.append(f"| {s['id']} | {_n(s.get('exp'))} | {_est(s.get('exp'), u)} | {_t(s.get('exp'))} | "
                     f"{C.fmt(s.get('q_exp'), 3)} | {_est(s.get('conf'), u)} | "
                     f"{'n/a' if not np.isfinite(tc) else f'{tc:+.2f}'} | {_p(s.get('conf'))} | {s['verdict']} |")
        n_all = sum(len(res[f].get("secondary", [])) for f, _ in FAMILIES)
        L.append(f"Всего вторичных вариантов посчитано: {n_all}; с достаточной выборкой: {len(sec)}. Остальные — в JSON.")
        L.append("")
    elif any(res[f].get("secondary") for f, _ in FAMILIES):
        n_all = sum(len(res[f].get("secondary", [])) for f, _ in FAMILIES)
        L.append(f"## 4. Вторичные варианты: посчитано {n_all}, ни у одного нет достаточной выборки (см. JSON)")
        L.append("")
    warn = []
    for fam, _ in FAMILIES:
        warn += res[fam].get("warnings", [])
    warn += prices.notes
    L.append("## 5. Предупреждения о данных")
    L += [f"- {w}" for w in warn[:14]] or ["- нет"]
    if len(warn) > 14:
        L.append(f"- … ещё {len(warn) - 14} (см. JSON)")
    L.append("")
    L.append("## 6. Отклонения от предрегистрации")
    dev = ["цены: история с data.binance.vision, последние дни с BingX (BingX хранит 5m-свечи ~45–60 дней)",
           "вторичный вариант «вход после конца каскада» не реализован",
           "вторичные варианты с альтернативным знаком гаммы ждут данных логгера v2"]
    dev += [w for w in warn if "FLIPPED" in w]
    L += [f"- {d}" for d in dev]
    L.append("")
    L.append("## 7. Что не удалось проверить")
    L += ["- Причинность: все тесты — статистическая связь на одном рыночном режиме периода сбора.",
          "- Полноту ликвидаций: Binance отдаёт не больше одной ликвидации на символ в секунду, Bybit — только "
          "монеты из списка логгера.",
          "- Знак позиции дилеров: GEX посчитан в наивной конвенции (коллы +, путы −).",
          "- Кошельки с хеджем вне Hyperliquid: фильтр видит только позиции на самой бирже."]
    L.append("")
    short = "/".join(os.path.normpath(args.state).split(os.sep)[-2:])       # no home directory in a pasted report
    L.append(f"_Сформировано `python3 -m live.analysis.run_all` за {elapsed:.0f} с; state: {short}; "
             f"подробности: analysis_report.json._")
    if len(L) > MAX_LINES:
        L = L[:MAX_LINES - 1] + [f"_… отчёт обрезан до {MAX_LINES} строк; полные данные в JSON._"]
    return "\n".join(L) + "\n"


def _jsonable(o):
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not math.isfinite(float(o)) else float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp,)):
        return o.isoformat()
    if isinstance(o, np.ndarray):
        return _jsonable(o.tolist())
    return o


def run(state=None, out=None, prices_src="auto", coins=None, secondary=True, only=None, quiet=False):
    t0 = time.time()
    state = state or C.STATE
    only = set(only or ("gex", "hl", "liq"))
    prices = C.Prices(prices_src, cache_dir=os.path.join(state, "analysis_cache"))
    res = {}
    jobs = (("gex", lambda: gex_eval.evaluate(os.path.join(state, "gex"), prices, secondary)),
            ("hl", lambda: whales_eval.evaluate(os.path.join(state, "hl"), prices, coins, secondary)),
            ("liq", lambda: liq_eval.evaluate(os.path.join(state, "liq"), prices, coins, secondary,
                                              allow_network=prices_src not in ("none",) and not prices_src.startswith("dir:"))))
    for fam, job in jobs:
        if fam not in only:
            res[fam] = {"inventory": {}, "tests": [{"id": i, "label": i, "primary": True, "family": fam,
                                                    "verdict": "INSUFFICIENT", "why": "skipped (--only)", "n": 0,
                                                    "full": {}, "exp": {}, "conf": {}} for i in PRIMARY[fam]],
                        "secondary": [], "desc": {}, "warnings": []}
            continue
        try:
            res[fam] = job()
        except Exception as e:  # noqa: BLE001 - one broken folder must not kill the report for the other two
            res[fam] = crashed(fam, e)

    class A:
        pass
    a = A()
    a.state = state
    text = build_report(res, prices, a, time.time() - t0)
    out = out or os.path.join(state, "analysis_report.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        f.write(text)
    slim = {fam: {k: v for k, v in r.items()} for fam, r in res.items()}
    for r in slim.values():                     # matched sets are bulky and not needed in the JSON
        for t in r.get("tests", []) + r.get("secondary", []):
            t.pop("sets", None)
    with open(os.path.splitext(out)[0] + ".json", "w") as f:
        json.dump(_jsonable({"generated": C.utcnow().isoformat(timespec="seconds"), "state": state,
                             "prices_used": prices.used, "price_notes": prices.notes, "results": slim}), f, indent=1)
    if not quiet:
        print(text)
        print(f"[written: {out}]", file=sys.stderr)
    return res, text


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", default=None, help="state folder (default: trading/live/state or $LIVE_STATE_DIR)")
    ap.add_argument("--out", default=None, help="report path (default: <state>/analysis_report.md)")
    ap.add_argument("--prices", default="auto", help="auto | bingx | vision | local | none | dir:<folder with BASE.csv>")
    ap.add_argument("--all-coins", action="store_true", help="also run secondary tests on the other project coins")
    ap.add_argument("--no-secondary", action="store_true")
    ap.add_argument("--only", default=None, help="comma list of gex,hl,liq")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    run(a.state, a.out, a.prices, C.ALL_COINS if a.all_coins else None, not a.no_secondary,
        a.only.split(",") if a.only else None, a.quiet)


if __name__ == "__main__":
    main()

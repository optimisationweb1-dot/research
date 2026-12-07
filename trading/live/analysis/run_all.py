#!/usr/bin/env python3
"""One command: evaluate the three loggers with the pre-registered tests and write a short report.

    cd ~/research/trading && python3 -m live.analysis.run_all

Reads   live/state/{gex,hl,liq}/   (missing folders, gaps, partial files and old/new formats are tolerated)
Prices  5m perp candles: data.binance.vision for history + BingX (ccxt) for the last days, cached in
        live/state/analysis_cache/
Writes  live/state/analysis_report.md  (< 150 lines, safe to paste into chat: no keys, no account data)
        live/state/analysis_report.json (all numbers)
        live/state/analysis_confirmatory.json (final verdicts, written once per scheduled look - amendment A7)
Protocol: trading/research/loggers_prereg.md (with the amendments of 2026-12-07, A3-A9). A test gets ONE confirmatory
verdict, on data up to day 120 of collection (180 / 240 if its minimum is not met earlier); every other number in
the daily report is exploratory and labelled so (A9: no p and no would-be verdict before the look). Each look freezes
the sha256 of the prereg and of the analysis code next to its verdicts. Nothing here places orders or needs API keys.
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


def _digest(hashes):
    """One short fingerprint of several sha256 strings (report line; the full hashes are in the JSON)."""
    import hashlib
    return hashlib.sha256("".join(hashes).encode()).hexdigest()


def crashed(family, e):
    msg = f"analysis error in {family}: {type(e).__name__}: {str(e)[:120]}"
    tests = [{"id": i, "label": i, "primary": True, "family": family, "verdict": "INSUFFICIENT", "why": msg, "n": 0,
              "full": {}, "exp": {}, "conf": {}} for i in PRIMARY[family]]
    tb = traceback.format_exc().strip().splitlines()
    return {"inventory": {}, "tests": tests, "secondary": [], "desc": {}, "technical_fail": msg,
            "warnings": [msg + " | " + (tb[-3].strip() if len(tb) >= 3 else "")]}


def rank_secondary(secondary, exclude=(), k=3):
    """Pre-registered: secondary variants with enough data (A2) are ranked on EXP only by |t_day|; BH q-values on
    EXP. Returns (ranked list, selected ids: the best k not in `exclude`)."""
    sec = [s for s in secondary if np.isfinite((s.get("exp") or {}).get("t_day", np.nan))
           and s.get("verdict") != "INSUFFICIENT"]
    q = C.bh_q([C.norm_p(s["exp"]["t_day"]) for s in sec])
    for s, qq in zip(sec, q):
        s["q_exp"] = float(qq)
    sec.sort(key=lambda s: -abs(s["exp"]["t_day"]))
    chosen = [s["id"] for s in sec if s["id"] not in exclude][:max(k, 0)]
    return sec, chosen


def select_secondary(res):
    """Exploratory view: per family the 3 best secondary variants by |t_day| on EXP (read on CONF, not a result)."""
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


def _day_n(t0, now):
    return int((pd.Timestamp(now) - pd.Timestamp(t0)) / pd.Timedelta(days=1))


def _lag_lines(q):
    lag = q.get("lag") or {}
    parts = []
    for ex, r in sorted(lag.items()):
        bits = []
        if r.get("rows_with_event_ts"):
            dist = r.get("lag_dist") or {}
            bits.append(f"поздних {100 * (r.get('late_row_share') or 0):.0f}% строк / "
                        f"{100 * (r.get('late_usd_share') or 0):.0f}% USD (из {r['rows_with_event_ts']} строк со временем "
                        "биржи); задержки " + " ".join(f"{k} {100 * v:.0f}%" for k, v in dist.items() if v))
        if r.get("untimed_rows"):
            bits.append(f"без времени биржи {r['untimed_rows']} строк (${r['untimed_usd'] / 1e6:.1f} млн) — не используются")
        if bits:
            parts.append(f"{ex}: " + "; ".join(bits))
    if not parts:
        return ["- liq: строк со временем биржи нет (только файлы v1 Bybit/Binance — используются по времени получения)"] \
            if lag else []
    return [f"- liq, поздние публикации (> {liq_eval.LATE_S:.0f} с — исключены, поправка A3): " + "; ".join(parts)]


def build_report(res, conf, prices, args, elapsed, now):
    L = []
    L.append(f"# Отчёт по логгерам — {pd.Timestamp(now):%Y-%m-%d %H:%M} UTC")
    L.append("Протокол: `trading/research/loggers_prereg.md` с поправками от 07.12.2026 (A3–A9). **Вердикт по каждому "
             f"тесту выносится один раз** — по данным до дня {C.LOOK_DAYS[0]} сбора (если данных мало — до дня "
             f"{C.LOOK_DAYS[1]}, затем {C.LOOK_DAYS[2]}); пороги вердикта — только в разделе 2. "
             "Всё остальное в отчёте — **разведка, не результат**. Исследование, не сигнал к торговле.")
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
                 f"классы (по всей выборке, описательно) {dsc.get('classes', {})}; дней с покрытием ≥ 80%: "
                 f"{h.get('good_days', 0)}; битых строк {h.get('bad_lines', 0)}")
    if q.get("n"):
        L.append(f"- liq: строк по биржам {q.get('rows_by_exchange', {})}; формат v1 {q.get('rows_v1', 0)} / v2 "
                 f"{q.get('rows_v2', 0)}; покрытие по биржам {q.get('coverage_by_exchange', {})}; "
                 f"строк без USD {q.get('usd_missing_rows', 0)}; битых строк {q.get('bad_lines', 0)}")
        L += _lag_lines(q)
    used = ", ".join(f"{k}: {v}" for k, v in sorted(prices.used.items())) or "не загружались"
    L.append(f"- цены 5m: {used}")
    L.append("")

    # ---- confirmatory verdicts (final)
    L.append("## 2. Окончательные вердикты (один взгляд на тест)")
    for fam, name in FAMILIES:
        L.append(f"- {fam}: {conf['status'].get(fam, 'нет данных')}")
    fin = [(fam, tid, r) for fam, _ in FAMILIES for tid, r in (conf["frozen"].get("families", {}).get(fam, {})
                                                                 .get("tests", {}).items())]
    if fin:
        L.append("| id | взгляд | n | оценка CONF | t CONF (порог A9) | p плацебо (пол) | MDE | вердикт | повтор |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for fam, tid, r in fin:
            u = r.get("unit", "ret")
            cf = r.get("conf") or {}
            tc, which = C.decision_t(cf)
            t_conf, _t_cand, _g = C.t_crit(cf, which)
            mde = r.get("mde", float("nan"))
            mde_s = "n/a" if mde is None or not np.isfinite(mde) else (f"{100 * mde:.2f}%" if u.startswith("ret") else f"{mde:.2f}")
            rep = r.get("replication") or {}
            rep_s = rep.get("verdict", f"с {rep['due'][:10]}" if rep.get("due") else "—")
            fl = cf.get("p_floor")
            L.append(f"| {tid}{'' if r.get('primary', True) else ' (втор.)'} | день {r['look_day']} (до {r['cutoff'][:10]}) | "
                     f"{_n(cf)} | {_est(cf, u)} | "
                     f"{'n/a' if not np.isfinite(tc) else f'{tc:+.2f} ({which}, ≥ {t_conf:.2f})'} | {_p(cf)}"
                     f"{'' if fl is None or not np.isfinite(fl) else f' ({fl:.4f})'} | {mde_s} | **{r['verdict']}** | {rep_s} |")
        L.append(f"Пороги (A9): CONFIRMED_STAT — |t| ≥ max({C.T_STAR}; t Стьюдента(G−1, 0,9985)), p плацебо ≤ {C.P_STAR} "
                 "(если «пол» плацебо выше 0,003 — p равен полу, решает t), знак EXP = CONF, эффект больше порога издержек; "
                 f"CANDIDATE — |t| ≥ max({C.T_CAND}; t(G−1, 0,975)), p ≤ {C.P_CAND}. CONFIRMED_STAT разрешает только "
                 "замороженную стратегию на бумаге; CANDIDATE — не результат, решает повтор (колонка «повтор»).")
        n_cand = sum(1 for fam, tid, r in fin if r.get("primary", True) and r["verdict"] == "CANDIDATE")
        if n_cand:
            L.append(f"- CANDIDATE среди 8 первичных: {n_cand}. Без всякого эффекта хотя бы один CANDIDATE из 8 бывает в "
                     "~10–25% случаев (A9.6) — это не результат, ждать повтора.")
        g2a = [tid for fam, tid, r in fin if r.get("attribution") and fam == "gex"]
        if g2a:
            L.append(f"- {', '.join(g2a)}: при нулевой модели «гамма < 0, когда цена ниже 7-дневной средней» такой тест "
                     "подтверждается в нескольких процентах окон (A9.7) — сначала сравнить с этим ценовым правилом.")
        attr = [tid for fam, tid, r in fin if r.get("attribution") and fam == "liq"]
        if attr:
            L.append(f"- {', '.join(attr)}: эффект любого знака сверх движения самого бара (плацебо-перестановка "
                     "ликвидаций пройдена, A9); другие черты пути цены (пробой суточного минимума/максимума, часовое "
                     "движение) не контролируются — причина не обязательно ликвидации.")
    else:
        L.append("Окончательных вердиктов пока нет — когда и по каким данным будет взгляд, написано в строках выше. "
                 "Когда появятся: «кандидат» — не результат (без всякого эффекта хотя бы один кандидат из 8 тестов "
                 "бывает в ~10–25% случаев), «подтверждено» — только повод для бумажной проверки (поправка A9.6).")
    hl = []
    now_h = C.code_hashes()
    for fam, _ in FAMILIES:
        for day, lk in sorted((conf["frozen"].get("families", {}).get(fam, {}).get("looks") or {}).items()):
            hs = lk.get("hashes") or {}
            if hs:
                code = [v for k, v in sorted(hs.items()) if k != "loggers_prereg.md"]
                same = hs == now_h
                hl.append(f"{fam} день {day}: prereg {hs.get('loggers_prereg.md', 'n/a')[:12]}, код "
                          f"{_digest(code)[:12]}{'' if same else ' — **код или протокол с тех пор изменён** (A9.5)'}")
    if hl:
        L.append("- Версия при взгляде (sha256, A9.5): " + "; ".join(hl))
    L.append("")

    # ---- exploratory
    L.append("## 3. Разведка по всем данным на сегодня — НЕ результат")
    L.append("Числа пересчитываются каждый день на скользящем делении 60/40. Решения по ним не принимаются: "
             "при ежедневном пересмотре случайный «эффект» появляется в ~5% случаев (поправка A7).")
    L.append("| id | n | оценка (всё) | t_day | t_week | EXP | посл. 40% | t посл. 40% (разведка) | MDE | статус |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    why = []
    for fam, _ in FAMILIES:
        for t in res[fam]["tests"]:
            u = t.get("unit", "ret")
            tc, which = C.decision_t(t.get("conf") or {})
            mde = t.get("mde", float("nan"))
            mde_s = "n/a" if mde is None or not np.isfinite(mde) else (f"{100 * mde:.2f}%" if u.startswith("ret") else f"{mde:.2f}")
            st = "разведка" if t["verdict"] == C.EXPLORATORY else t["verdict"]
            L.append(f"| {t['id']} | {_n(t.get('full'))} | {_est(t.get('full'), u)} | {_t(t.get('full'))} | "
                     f"{_t(t.get('full'), 't_week')} | {_est(t.get('exp'), u)} | {_est(t.get('conf'), u)} | "
                     f"{'n/a' if not np.isfinite(tc) else f'{tc:+.2f} ({which})'} | {mde_s} | {st} |")
            if t["verdict"] == "INSUFFICIENT":
                why.append(f"- {t['id']}: {t.get('label', '')}. {t.get('why', '')}")
            else:
                why.append(f"- {t['id']}: {t.get('label', '')}. разведка, не результат")
    L += why
    L.append("Единицы: G1, G4, L1, L2 — разница доходности «событие минус контроль» (>0 = отскок/разворот); "
             "G2 — коэффициент при «гамма < 0» в ln RV; G3 — добавка к автокорреляции при гамма < 0; "
             "W1, W2 — доходность за 24 ч на 1σ сигнала. MDE — минимальный эффект, который такая выборка "
             "способна обнаружить (|t| ≥ 3, мощность 80%).")
    L.append("")
    L.append("## 4. Описательно (без вердикта)")
    dg, dh, dl = (res[f].get("desc") or {} for f in ("gex", "hl", "liq"))
    if dg:
        L.append(f"- GEX, касания реальных уровней по (корзина/тип): {dg.get('touches_by_level', {})}; "
                 f"плацебо-касаний {dg.get('touches_placebo', 0)}")
        g1 = next((t for t in res["gex"]["tests"] if t["id"] == "G1"), {})
        if g1.get("real_vs0"):
            L.append(f"- GEX стены: «разворот первым» — реальные {C.fmt(g1.get('rev_real'))}, плацебо "
                     f"{C.fmt(g1.get('rev_plac'))}; средняя 1h-доходность реальных касаний против нуля "
                     f"{_est(g1['real_vs0'], 'ret')} (t_day {_t(g1['real_vs0'])})")
        if dg.get("g2_trend_phi") is not None and np.isfinite(dg.get("g2_trend_phi", np.nan)):
            L.append(f"- GEX: связь знака гаммы с «цена ниже 7-дневной средней» (корреляция 0/1 на 4-часовой сетке) "
                     f"{dg['g2_trend_phi']:+.2f}; чем дальше она от нуля, тем меньше G2 говорит о гамме сверх тренда цены (A9.7)")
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
        L.append(f"- Киты: активных кошельков первичной популяции (медиана, классы по прошлому) {dh.get('med_active_P', 0):.0f}, "
                 f"всех {dh.get('med_active_all', 0):.0f}; доля списка v1 без единой перп-позиции "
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
        L.append(f"- Ликвидации: каскадов {dl.get('cascades', 0)} {dl.get('cascades_by', {})}; с парой из прошлого "
                 f"(≥ {liq_eval.MATCH_MIN} контроля) {C.fmt(dl.get('matched_share'))}")
        sens = dl.get("sensitivity_all_rows") or {}
        if sens:
            L.append("- Чувствительность A3 (все строки по времени получения, как до поправки; без вердикта): "
                     + "; ".join(f"{k} {_est(v, 'ret')} (t_day {_t(v)}, n {v.get('n', 0)})" for k, v in sens.items()))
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
        L.append("## 5. Вторичные варианты (разведка: 3 лучших на семейство по EXP, прочитаны на CONF — не результат)")
        L.append("| id | n EXP | EXP | t_day EXP | q (BH) | посл. 40% | t посл. 40% (разведка) |")
        L.append("|---|---|---|---|---|---|---|")
        for s in [x for x in sec if x.get("selected")]:
            u = s.get("unit", "ret")
            tc, which = C.decision_t(s.get("conf") or {})
            L.append(f"| {s['id']} | {_n(s.get('exp'))} | {_est(s.get('exp'), u)} | {_t(s.get('exp'))} | "
                     f"{C.fmt(s.get('q_exp'), 3)} | {_est(s.get('conf'), u)} | "
                     f"{'n/a' if not np.isfinite(tc) else f'{tc:+.2f}'} |")
        n_all = sum(len(res[f].get("secondary", [])) for f, _ in FAMILIES)
        L.append(f"Всего вторичных вариантов посчитано: {n_all}; с достаточной выборкой: {len(sec)}. Остальные — в JSON.")
        L.append("")
    elif any(res[f].get("secondary") for f, _ in FAMILIES):
        n_all = sum(len(res[f].get("secondary", [])) for f, _ in FAMILIES)
        L.append(f"## 5. Вторичные варианты: посчитано {n_all}, ни у одного нет достаточной выборки (см. JSON)")
        L.append("")
    warn = []
    for fam, _ in FAMILIES:
        warn += res[fam].get("warnings", [])
    warn += conf.get("warnings", []) + prices.notes
    L.append("## 6. Предупреждения о данных")
    L += [f"- {w}" for w in warn[:14]] or ["- нет"]
    if len(warn) > 14:
        L.append(f"- … ещё {len(warn) - 14} (см. JSON)")
    L.append("")
    L.append("## 7. Отклонения от предрегистрации")
    dev = ["цены: история с data.binance.vision, последние дни с BingX (BingX хранит 5m-свечи ~45–60 дней)",
           "вторичный вариант «вход после конца каскада» не реализован",
           "вторичные варианты с альтернативным знаком гаммы ждут данных логгера v2"]
    dev += [w for w in warn if "FLIPPED" in w]
    L += [f"- {d}" for d in dev]
    L.append("")
    L.append("## 8. Что не удалось проверить")
    L += ["- Причинность: все тесты — статистическая связь на одном рыночном режиме периода сбора.",
          "- Полноту ликвидаций: Binance отдаёт не больше одной ликвидации на символ в секунду, Bybit — только "
          "монеты из списка логгера; строки OKX без времени биржи (v1) не используются.",
          "- Знак позиции дилеров: GEX посчитан в наивной конвенции (коллы +, путы −).",
          "- Кошельки с хеджем вне Hyperliquid: фильтр видит только позиции на самой бирже."]
    L.append("")
    short = "/".join(os.path.normpath(args.state).split(os.sep)[-2:])       # no home directory in a pasted report
    L.append(f"_Сформировано `python3 -m live.analysis.run_all` за {elapsed:.0f} с; state: {short}; "
             f"подробности: analysis_report.json, окончательные вердикты: analysis_confirmatory.json._")
    if len(L) > MAX_LINES:
        L = L[:MAX_LINES - 1] + [f"_… отчёт обрезан до {MAX_LINES} строк; полные данные в JSON._"]
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ amendment A7: one confirmatory look per test

FROZEN_NAME = "analysis_confirmatory.json"
EXPLORE_WHY = "exploratory - no verdict before the scheduled look (A7)"


class Results(dict):
    """Exploratory results per family; .confirmatory holds the scheduled-look verdicts."""
    confirmatory = None


def _summary(t, look_day, cutoff, kind="look"):
    keep = ("id", "label", "primary", "unit", "family", "verdict", "why", "n", "mde", "matched_share", "q_exp",
            "attribution")
    r = {k: t.get(k) for k in keep if k in t}
    for part in ("full", "exp", "conf"):
        st = t.get(part) or {}
        r[part] = {k: st.get(k) for k in ("n", "est", "t", "t_day", "t_week", "n_days", "n_weeks", "p", "p_floor",
                                          "placebo_t_mean", "n_events", "n_real", "n_plac") if k in st}
    tc, which = C.decision_t(r["conf"])
    t_conf, t_cand, g = C.t_crit(r["conf"], which)
    r["crit"] = {"which": which, "clusters": g, "t_confirm": t_conf, "t_candidate": t_cand}
    r.update(look_day=look_day, cutoff=pd.Timestamp(cutoff).isoformat(), kind=kind,
             computed_at=C.utcnow().isoformat(timespec="seconds"))
    return r


def _load_frozen(path):
    try:
        with open(path) as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("families"), dict):
            return d
    except Exception:  # noqa: BLE001 - missing or unreadable: start empty (verdicts are recomputed deterministically)
        pass
    return {"protocol": "loggers_prereg.md + amendments 2026-12-07 (A7, A9)", "families": {}}


def _save_frozen(path, d):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(_jsonable(d), f, indent=1)
    os.replace(tmp, path)


def _prices_reach(prices, coins, until):
    """True when every available primary coin has 5m candles up to `until` (minus 1 h of tolerance)."""
    ok = False
    for c in coins:
        p = prices.get(c, until - pd.Timedelta(days=1), until)
        if len(p) and p.index[-1] >= until - pd.Timedelta(hours=1):
            ok = True
        elif len(p):
            return False
    return ok


def confirmatory(res, evaluate, state, prices, now, secondary=True):
    """Compute every due scheduled look once, freeze the verdicts, return {frozen, status, warnings}.
    res: exploratory results (for T0 of each folder); evaluate(fam, cutoff, start) -> family result."""
    path = os.path.join(state, FROZEN_NAME)
    frozen = _load_frozen(path)
    status, warns = {}, []
    changed = False
    for fam, _name in FAMILIES:
        if fam not in res:
            continue
        t0 = (res[fam].get("inventory") or {}).get("t0")
        if t0 is None or (isinstance(t0, float) and not np.isfinite(t0)):
            status[fam] = "данных нет — расписание взглядов начнётся с первой записи"
            continue
        t0 = pd.Timestamp(t0)
        fz = frozen["families"].setdefault(fam, {"t0": t0.isoformat(), "tests": {}, "secondary_read": [], "looks": {}})
        if pd.Timestamp(fz["t0"]) != t0:
            warns.append(f"{fam}: T0 changed from {fz['t0'][:16]} to {t0.isoformat()[:16]} (folder edited?) - the frozen "
                         "schedule is kept")
            t0 = pd.Timestamp(fz["t0"])
        sched = C.look_schedule(t0)
        prim_ids = PRIMARY[fam]
        notes = []
        for day, cutoff, after in sched:
            todo = [i for i in prim_ids if i not in fz["tests"]]
            sec_left = (3 - len(fz["secondary_read"])) if secondary else 0
            if not todo and sec_left <= 0:
                break
            key = str(day)
            if key in fz["looks"]:
                continue                                    # this look was computed; its INSUFFICIENT tests moved on
            if now < after:
                notes.append(f"взгляд дня {day}: данные до {cutoff:%Y-%m-%d}, расчёт после {after:%Y-%m-%d}")
                break
            coins = PRICE_COINS[fam]
            if not _prices_reach(prices, coins, cutoff + C.LOOK_SETTLE):
                notes.append(f"взгляд дня {day} (до {cutoff:%Y-%m-%d}) ждёт цен до {cutoff + C.LOOK_SETTLE:%Y-%m-%d}")
                break
            r = evaluate(fam, cutoff, None)
            if r.get("technical_fail"):
                notes.append(f"взгляд дня {day} не посчитан: {r['technical_fail']} (повтор завтра)")
                warns.append(f"{fam}: scheduled look day {day} failed technically ({r['technical_fail']}) - not frozen")
                break
            last = day == C.LOOK_DAYS[-1]
            for t in r["tests"]:
                if t["id"] in todo and (t["verdict"] != "INSUFFICIENT" or last):
                    sm = _summary(t, day, cutoff)
                    if t["verdict"] == "INSUFFICIENT":
                        sm["why"] = f"final: minimum not met by day {day} - {t.get('why', '')}"
                    if sm["verdict"] == "CANDIDATE":
                        sm["replication"] = {"due": (cutoff + pd.Timedelta(days=C.REPLICATION_DAYS) + C.LOOK_SETTLE).isoformat()}
                    fz["tests"][t["id"]] = sm
            if secondary and sec_left > 0:
                _ranked, chosen = rank_secondary(r.get("secondary", []), exclude=fz["secondary_read"], k=sec_left)
                by_id = {x["id"]: x for x in r.get("secondary", [])}
                for sid in chosen:
                    sm = _summary(by_id[sid], day, cutoff)
                    if sm["verdict"] == "CANDIDATE":
                        sm["replication"] = {"due": (cutoff + pd.Timedelta(days=C.REPLICATION_DAYS) + C.LOOK_SETTLE).isoformat()}
                    fz["tests"][sid] = sm
                    fz["secondary_read"].append(sid)
            fz["looks"][key] = {"cutoff": cutoff.isoformat(), "computed_at": C.utcnow().isoformat(timespec="seconds"),
                                "finalized": [i for i in fz["tests"] if fz["tests"][i]["look_day"] == day],
                                "hashes": C.code_hashes()}                         # A9.5 (F6)
            changed = True
        # replication looks for CANDIDATE verdicts (one per original cutoff)
        reps = {}
        for tid, sm in fz["tests"].items():
            rp = sm.get("replication")
            if rp and "verdict" not in rp:
                reps.setdefault(sm["cutoff"], []).append(tid)
        for cut_s, ids in reps.items():
            start = pd.Timestamp(cut_s)
            rcut = start + pd.Timedelta(days=C.REPLICATION_DAYS)
            if now < rcut + C.LOOK_SETTLE or not _prices_reach(prices, PRICE_COINS[fam], rcut + C.LOOK_SETTLE):
                notes.append(f"повтор CANDIDATE {', '.join(ids)}: данные {start:%Y-%m-%d}…{rcut:%Y-%m-%d}, "
                             f"расчёт после {rcut + C.LOOK_SETTLE:%Y-%m-%d}")
                continue
            r = evaluate(fam, rcut, start)
            if r.get("technical_fail"):
                warns.append(f"{fam}: replication look failed technically ({r['technical_fail']}) - not frozen")
                continue
            by_id = {x["id"]: x for x in r["tests"] + r.get("secondary", [])}
            for tid in ids:
                t = by_id.get(tid)
                if t is None:
                    continue
                rs = _summary(t, C.REPLICATION_DAYS, rcut, kind="replication")
                fz["tests"][tid]["replication"] = {"verdict": rs["verdict"], "why": rs.get("why"), "start": start.isoformat(),
                                                   "cutoff": rcut.isoformat(), "conf": rs["conf"], "full": rs["full"],
                                                   "crit": rs["crit"], "attribution": rs.get("attribution"),
                                                   "computed_at": rs["computed_at"], "hashes": C.code_hashes()}
            changed = True
        n_now = _day_n(t0, now)
        done = [i for i in prim_ids if i in fz["tests"]]
        head = f"сбор с {t0:%Y-%m-%d} (T0), сегодня день {n_now}"
        if done:
            head += "; окончательно: " + ", ".join(f"{i} {fz['tests'][i]['verdict']}" for i in done)
        status[fam] = head + ("; " + "; ".join(notes) if notes else "")
    if changed:
        try:
            _save_frozen(path, frozen)
        except OSError as e:
            warns.append(f"cannot write {FROZEN_NAME}: {type(e).__name__} - verdicts will be recomputed next run")
    return {"frozen": frozen, "status": status, "warnings": warns}


PRICE_COINS = {"gex": ["BTC"], "hl": C.PRIMARY_COINS, "liq": C.PRIMARY_COINS}


def _t0_only(fam, state):
    """T0 of a folder without the exploratory pass (power studies)."""
    if fam == "gex":
        df, _s, _i = gex_eval.load(os.path.join(state, "gex"))
        return {"inventory": {"t0": df.index[0]} if len(df) else {}}
    if fam == "hl":
        data, _i = whales_eval.load(os.path.join(state, "hl"), C.PRIMARY_COINS)
        return {"inventory": {"t0": data["ts"][0]} if data else {}}
    df = liq_eval.read_rows(os.path.join(state, "liq"), {})
    if len(df):
        df, _n = liq_eval.normalize(df, os.path.join(state, "liq"), allow_network=False)
        u = liq_eval.usable_mask(df)
        return {"inventory": {"t0": df["t"][u].iloc[0]} if u.any() else {}}
    return {"inventory": {}}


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


def run(state=None, out=None, prices_src="auto", coins=None, secondary=True, only=None, quiet=False, now=None,
        explore=True):
    """Daily entry point. now: the clock used for the look schedule (tests); explore=False skips the exploratory pass
    (power studies: only the scheduled looks are computed)."""
    t_start = time.time()
    state = state or C.STATE
    now = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="UTC")
    if now.tzinfo is None:
        now = now.tz_localize("UTC")
    only = set(only or ("gex", "hl", "liq"))
    prices = C.Prices(prices_src, cache_dir=os.path.join(state, "analysis_cache"))
    net_ok = prices_src not in ("none",) and not prices_src.startswith("dir:")

    def evaluate(fam, cutoff=None, start=None, sec=secondary, placebo=True):
        try:
            if fam == "gex":
                return gex_eval.evaluate(os.path.join(state, "gex"), prices, sec, cutoff=cutoff, start=start)
            if fam == "hl":
                return whales_eval.evaluate(os.path.join(state, "hl"), prices, coins, sec, cutoff=cutoff, start=start)
            return liq_eval.evaluate(os.path.join(state, "liq"), prices, coins, sec, allow_network=net_ok,
                                     cutoff=cutoff, start=start, placebo=placebo)
        except Exception as e:  # noqa: BLE001 - one broken folder must not kill the report for the other two
            return crashed(fam, e)
    res = {}
    for fam, _ in FAMILIES:
        if fam not in only:
            res[fam] = {"inventory": {}, "tests": [{"id": i, "label": i, "primary": True, "family": fam,
                                                    "verdict": "INSUFFICIENT", "why": "skipped (--only)", "n": 0,
                                                    "full": {}, "exp": {}, "conf": {}} for i in PRIMARY[fam]],
                        "secondary": [], "desc": {}, "warnings": []}
            continue
        # exploratory pass: no L shuffle placebo (A9.3: computed only at the looks; p is not printed before them)
        res[fam] = evaluate(fam, placebo=False) if explore else _t0_only(fam, state)
        res[fam].setdefault("tests", [])
        for t in res[fam]["tests"] + res[fam].get("secondary", []):      # A7: never a verdict before the look
            t["verdict"] = C.explore_label(t.get("verdict", "INSUFFICIENT"))
            if t["verdict"] == C.EXPLORATORY:                              # A9.4 (F4): no would-be verdict in the JSON
                t["why"] = EXPLORE_WHY
                t.pop("attribution", None)
    conf = confirmatory({f: r for f, r in res.items() if f in only}, evaluate, state, prices, now, secondary)

    class A:
        pass
    a = A()
    a.state = state
    text = build_report(res, conf, prices, a, time.time() - t_start, now)
    out = out or os.path.join(state, "analysis_report.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        f.write(text)
    slim = {fam: {k: v for k, v in r.items() if k != "tables"} for fam, r in res.items()}
    with open(os.path.splitext(out)[0] + ".json", "w") as f:
        json.dump(_jsonable({"generated": C.utcnow().isoformat(timespec="seconds"), "state": state,
                             "prices_used": prices.used, "price_notes": prices.notes,
                             "exploratory_results": slim, "confirmatory": conf["frozen"],
                             "schedule_status": conf["status"]}), f, indent=1)
    if not quiet:
        print(text)
        print(f"[written: {out}]", file=sys.stderr)
    res = Results(res)
    res.confirmatory = conf             # frozen verdicts + schedule status; iteration over res stays family-only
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

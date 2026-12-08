#!/usr/bin/env python3
"""One command: evaluate the three loggers with the pre-registered tests and write a short report.

    cd ~/research/trading && python3 -m live.analysis.run_all

Reads   live/state/{gex,hl,liq}/   (missing folders, gaps, partial files and old/new formats are tolerated)
Prices  5m perp candles: data.binance.vision for history + BingX (ccxt) for the last days, cached in
        live/state/analysis_cache/
Writes  live/state/analysis_report.md  (< 150 lines, safe to paste into chat: no keys, no account data)
        live/state/analysis_report.json (all numbers)
        live/state/analysis_confirmatory.json (final verdicts, written once per scheduled look - amendment A7)
Protocol: trading/research/loggers_prereg.md (with the amendments of 2026-12-07/08, A3-A9, A9.15-A9.26). A test gets ONE
confirmatory verdict, on data up to day 120 of collection (180 / 240 if its minimum is not met earlier); every other
number in the daily report is exploratory and labelled so (A9: no p and no would-be verdict before the look; A9.12 /
A9.15: from 10 days before the look every estimate / t / p of the open tests and of the family's descriptive block is
removed at any depth of the JSON and replaced by "hidden" in the report; A9.23: MDE too). Each look freezes the sha256 of
the prereg and of the analysis code and the rules marker (A9r4) next to its verdicts; a look frozen without a marker (code
before A9r2) is recomputed (A9.10), a look with another marker stays frozen and is recorded as a deviation (A9.17).
A9.9: a CONFIRMED_STAT / CANDIDATE of the look is final only after one replication look on the next 120 days; until
then final.verdict is PENDING (A9.18). A9.22: an unreadable (or vanished, with a .bak left) frozen-verdict file stops
every look until it is restored - the code never starts the looks again from an empty file.
Nothing here places orders or needs API keys.
"""
import argparse
import json
import math
import os
import shutil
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
    L.append(f"Протокол: `trading/research/loggers_prereg.md` с поправками от 07.12.2026 (A3–A9, правила {C.RULES}). "
             "**Вердикт по каждому "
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
    L.append("## 2. Окончательные вердикты (один взгляд на тест, положительный — только после повтора)")
    base = C.baseline_hashes()
    now_h = C.code_hashes()
    diff = C.hash_diff(now_h, base) if base else ["нет файла A9_BASELINE.sha256"]
    L.append(f"- Правила анализа: **{C.RULES}** (поправка A9 с продолжением A9.15–A9.26); текущий код = база {C.RULES}: "
             + ("да" if not diff else "**нет** (" + ", ".join(d.split("/")[-1] for d in diff) + ")"))
    if conf.get("frozen_error"):                                  # A9.22 (F22)
        L.append(f"- **Файл заморозки `{FROZEN_NAME}` не читается** ({conf['frozen_error']}): окончательные вердикты не "
                 "показаны, взгляды и повторы не считаются (A9.22). Восстановить файл (копия предыдущей записи — "
                 f"`{FROZEN_NAME}.bak`, или резервная копия) тем же кодом; до этого отчёт вердиктов не даёт.")
    for fam, name in FAMILIES:
        L.append(f"- {fam}: {conf['status'].get(fam, 'нет данных')}")
    fams = conf["frozen"].get("families", {})
    fin = [(fam, tid, r) for fam, _ in FAMILIES for tid, r in (fams.get(fam, {}).get("tests", {}).items())]
    if fin:
        L.append("| id | взгляд | n | оценка CONF | t CONF (порог при взгляде) | p плацебо (пол) | MDE | вердикт взгляда | "
                 "повтор | окончательно |")
        L.append("|---|---|---|---|---|---|---|---|---|---|")
        for fam, tid, r in fin:
            u = r.get("unit", "ret")
            cf = r.get("conf") or {}
            cr = r.get("crit") or {}
            tc, which = cr.get("t", C.decision_t(cf)[0]), cr.get("which", C.decision_t(cf)[1])
            t_conf = cr.get("t_confirm")
            t_s = "n/a" if tc is None or not np.isfinite(tc) else (
                f"{tc:+.2f} ({which}" + (f", ≥ {t_conf:.2f})" if t_conf is not None and np.isfinite(t_conf) else ")"))
            mde = r.get("mde", float("nan"))
            mde_s = "n/a" if mde is None or not np.isfinite(mde) else (f"{100 * mde:.2f}%" if u.startswith("ret") else f"{mde:.2f}")
            rep = r.get("replication") or {}
            if "verdict" in rep:
                rcf = rep.get("conf") or {}
                rep_s = f"{rep['verdict']} ({_est(rcf, u)}, t {_t(rcf)}; до {str(rep.get('cutoff'))[:10]})"
            elif rep.get("due"):
                rep_s = f"расчёт после {rep['due'][:10]}"
            else:
                rep_s = "—"
            fv = r.get("final") or {}
            fin_s = "ждёт повтора" if fv.get("pending") else f"**{fv.get('verdict', r['verdict'])}**"
            fl = cf.get("p_floor")
            L.append(f"| {tid}{'' if r.get('primary', True) else ' (втор.)'} | день {r['look_day']} (до {r['cutoff'][:10]}) | "
                     f"{_n(cf)} | {_est(cf, u)} | {t_s} | {_p(cf)}"
                     f"{'' if fl is None or not np.isfinite(fl) else f' ({fl:.4f})'} | {mde_s} | {r['verdict']} | {rep_s} | "
                     f"{fin_s} |")
        L.append(f"Пороги (A9): CONFIRMED_STAT — |t| ≥ max({C.T_STAR}; t Стьюдента(G−1, 0,9985)), p плацебо ≤ {C.P_STAR} "
                 "(если «пол» плацебо выше 0,003 — p равен полу, решает t), знак EXP = CONF, эффект больше порога издержек; "
                 f"CANDIDATE — |t| ≥ max({C.T_CAND}; t(G−1, 0,975)), p ≤ {C.P_CAND}. A9.9: CONFIRMED_STAT и CANDIDATE "
                 "взгляда — не результат, решает повтор на новых 120 днях (CONFIRMED_STAT остаётся, если повтор дал "
                 "CANDIDATE или CONFIRMED_STAT того же знака). Окончательный CONFIRMED_STAT разрешает только "
                 "замороженную стратегию на бумаге.")
        n_cand = sum(1 for fam, tid, r in fin if r.get("primary", True) and (r.get("final") or {}).get("pending"))
        if n_cand:
            L.append(f"- Ждут повтора (CONFIRMED_STAT/CANDIDATE взгляда) среди 8 первичных: {n_cand}. Без всякого эффекта "
                     "хотя бы один CANDIDATE из 8 бывает примерно в 12% случаев (10–25%, A9.11) — это не результат.")
        g2a = [tid for fam, tid, r in fin if r.get("attribution") and fam == "gex"]
        if g2a:
            L.append(f"- {', '.join(g2a)}: эффект гаммы сверх RV за 4 ч, 24 ч и 7 суток, недельного тренда цены и "
                     "недельного календаря с точностью до 4 часов (день недели × 4-часовой блок; A9.8, A9.21); другие "
                     "черты пути цены и календарь внутри 4-часового блока не контролируются, а гамму, почти целиком "
                     "заданную календарём, G2 от календаря не отличает — перед стратегией сравнить с ценовыми правилами.")
        attr = [tid for fam, tid, r in fin if r.get("attribution") and fam == "liq"]
        if attr:
            L.append(f"- {', '.join(attr)}: эффект любого знака сверх движения самого бара (плацебо-перестановка "
                     "ликвидаций пройдена, A9); другие черты пути цены (пробой суточного минимума/максимума, часовое "
                     "движение) не контролируются — причина не обязательно ликвидации.")
    elif not conf.get("frozen_error"):
        L.append("Окончательных вердиктов пока нет — когда и по каким данным будет взгляд, написано в строках выше. "
                 "Когда появятся: «кандидат» — не результат (без всякого эффекта хотя бы один кандидат из 8 тестов "
                 "бывает примерно в 12% случаев, 10–25% в зависимости от рынка), «подтверждено» на взгляде — тоже ещё "
                 "не результат: окончательно — только после повтора на новых 120 днях (A9.9), и даже тогда — только "
                 "повод для бумажной проверки.")
    hl = []
    for fam, _ in FAMILIES:
        fzf = fams.get(fam, {})
        for day, lk in sorted((fzf.get("looks") or {}).items()):
            hs = lk.get("hashes") or {}
            dif = C.hash_diff(hs, base) if base else ["base?"]
            hl.append(f"{fam} день {day}: {lk.get('rules', 'без маркера')}, prereg {hs.get('loggers_prereg.md', 'n/a')[:12]}, "
                      f"код {_digest([v for k, v in sorted(hs.items()) if k != 'loggers_prereg.md'])[:12]}"
                      + ("" if not dif else f" — **код взгляда отличается от базы {C.RULES}** (A9.10; записать в «Отклонения»)"))
        for sp in fzf.get("superseded") or []:
            olds = ", ".join(f"{tid} {r.get('verdict')}" for tid, r in (sp.get("tests") or {}).items())
            L.append(f"- {fam}: взгляд(ы) дня {', '.join(sorted(sp.get('looks') or {}))} посчитаны кодом до A9r2 "
                     f"(без маркера правил: A7/A8 или первый раунд A9) — **не действуют**, пересчитаны текущим кодом на те "
                     f"же срезы (A9.10, A9.17); прежние вердикты: {olds or 'нет'}")
    if hl:
        L.append("- Версия при взгляде (sha256, A9.5/A9.10): " + "; ".join(hl))
    L.append("")

    # ---- exploratory
    L.append("## 3. Разведка по всем данным на сегодня — НЕ результат")
    L.append("Числа пересчитываются каждый день на скользящем делении 60/40. Решения по ним не принимаются: "
             "при ежедневном пересмотре случайный «эффект» появляется в ~5% случаев (поправка A7). За 10 дней до "
             "взгляда оценки, t и p незамороженных тестов (всей выборки, EXP и последних 40%, со вложенными блоками) и "
             "описательные числа исходов их семейства скрыты до его расчёта (A9.12, A9.15).")
    L.append("| id | n | оценка (всё) | t_day | t_week | EXP | посл. 40% | t посл. 40% (разведка) | MDE | статус |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    why = []
    for fam, _ in FAMILIES:
        for t in res[fam]["tests"]:
            u = t.get("unit", "ret")
            tc, which = C.decision_t(t.get("conf") or {})
            mde = t.get("mde", float("nan"))
            mde_s = "n/a" if mde is None or not np.isfinite(mde) else (f"{100 * mde:.2f}%" if u.startswith("ret") else f"{mde:.2f}")
            if t.get("hidden_conf"):                                       # A9.23 (F23): MDE reveals the hidden sd
                mde_s = HIDDEN_CELL
            st = "разведка" if t["verdict"] == C.EXPLORATORY else t["verdict"]
            if t.get("hidden_conf"):                                       # A9.12 (F12): all parts hidden
                cells = [HIDDEN_CELL] * 6
            else:
                cells = [_est(t.get('full'), u), _t(t.get('full')), _t(t.get('full'), 't_week'), _est(t.get('exp'), u),
                         _est(t.get('conf'), u), 'n/a' if not np.isfinite(tc) else f'{tc:+.2f} ({which})']
            L.append(f"| {t['id']} | {_n(t.get('full'))} | " + " | ".join(cells) + f" | {mde_s} | {st} |")
            if t["verdict"] == "INSUFFICIENT":
                why.append(f"- {t['id']}: {t.get('label', '')}. {t.get('why', '')}")
            else:
                why.append(f"- {t['id']}: {t.get('label', '')}. разведка, не результат")
    L += why
    if any(t.get("hidden_conf") for fam, _ in FAMILIES for t in res[fam]["tests"]):
        L.append(f"«{HIDDEN_CELL}» — {HIDDEN}: за 10 дней до взгляда оценки, t и p незамороженных тестов и описательные "
                 "числа исходов их семейства не показываются ни здесь, ни в разделе 4, ни в JSON (A9.15).")
    L.append("Единицы: G1, G4, L1, L2 — разница доходности «событие минус контроль» (>0 = отскок/разворот); "
             "G2 — коэффициент при «гамма < 0» в ln RV; G3 — добавка к автокорреляции при гамма < 0; "
             "W1, W2 — доходность за 24 ч на 1σ сигнала. MDE — минимальный эффект, который такая выборка "
             "способна обнаружить (|t| ≥ 3, мощность 80%).")
    L.append("")
    L.append("## 4. Описательно (без вердикта)")
    dg, dh, dl = (res[f].get("desc") or {} for f in ("gex", "hl", "liq"))
    hid = conf.get("hidden") or {}
    if dg:
        L.append(f"- GEX, касания реальных уровней по (корзина/тип): {dg.get('touches_by_level', {})}; "
                 f"плацебо-касаний {dg.get('touches_placebo', 0)}")
        g1 = next((t for t in res["gex"]["tests"] if t["id"] == "G1"), {})
        if g1.get("hidden_conf"):
            L.append(f"- GEX стены: «разворот первым» и 1h-доходность касаний — {HIDDEN}")
        elif g1.get("real_vs0"):
            L.append(f"- GEX стены: «разворот первым» — реальные {C.fmt(g1.get('rev_real'))}, плацебо "
                     f"{C.fmt(g1.get('rev_plac'))}; средняя 1h-доходность реальных касаний против нуля "
                     f"{_est(g1['real_vs0'], 'ret')} (t_day {_t(g1['real_vs0'])})")
        if dg.get("g2_trend_phi") is not None and np.isfinite(dg.get("g2_trend_phi", np.nan)):
            L.append(f"- GEX: связь знака гаммы с «цена ниже 7-дневной средней» (корреляция 0/1 на 4-часовой сетке) "
                     f"{dg['g2_trend_phi']:+.2f}; чем дальше она от нуля, тем меньше G2 говорит о гамме сверх тренда цены (A9.7)")
        r2c = dg.get("g2_calendar_r2")
        if r2c is not None and np.isfinite(r2c):                   # A9.21 (F18)
            L.append(f"- GEX: связь знака гаммы с недельным календарём (4-часовая сетка G2): доля знака гаммы, заданная "
                     f"ячейками «день недели × 4-часовой блок», R² {r2c:.2f}; наибольший |φ| с одной ячейкой "
                     f"{C.fmt(dg.get('g2_calendar_phi_max'))}; φ с выходными (сб/вс UTC) {C.fmt(dg.get('g2_weekend_phi'))}. "
                     "G2 сравнивает гамму только внутри одной ячейки (A9.21): чем ближе R² к 1, тем меньше G2 может "
                     "отличить гамму от календаря")
        elif dg.get("g2_weekend_phi") is not None and np.isfinite(dg.get("g2_weekend_phi", np.nan)):
            L.append(f"- GEX: связь знака гаммы с выходными (сб/вс UTC, корреляция 0/1 на 4-часовой сетке) "
                     f"{dg['g2_weekend_phi']:+.2f}")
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
        if w1.get("hidden_conf"):
            L.append(f"- Киты W1 «следовать за потоком при |z| ≥ 1»: {HIDDEN}")
        elif w1.get("follow_full"):
            L.append(f"- Киты W1 «следовать за потоком при |z| ≥ 1»: средняя 24h-доходность "
                     f"{_est(w1['follow_full'], 'ret')} (n {w1['follow_full'].get('n', 0)}, t_day {_t(w1['follow_full'])})")
    if dl:
        L.append(f"- Ликвидации: каскадов {dl.get('cascades', 0)} {dl.get('cascades_by', {})}; с парой из прошлого "
                 f"(≥ {liq_eval.MATCH_MIN} контроля) {C.fmt(dl.get('matched_share'))}")
        sens = dl.get("sensitivity_all_rows") or {}
        if "liq" in hid:                                           # A9.15 (F13): outcome numbers of the family hidden
            L.append(f"- Чувствительность A3 (все строки по времени получения) и доходности лонг-/шорт-каскадов — {HIDDEN}"
                     + (f"; каскадов по всем строкам {max(v.get('cascades', 0) for v in sens.values())}" if sens else ""))
        elif sens:
            L.append("- Чувствительность A3 (все строки по времени получения, как до поправки; без вердикта): "
                     + "; ".join(f"{k} {_est(v, 'ret')} (t_day {_t(v)}, n {v.get('n', 0)})" for k, v in sens.items()))
        for side, nm in (("long", "лонг-каскады"), ("short", "шорт-каскады")):
            if "liq" in hid:
                break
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
    n_hid = sum(1 for f, _ in FAMILIES for x in res[f].get("secondary", []) if x.get("hidden_conf"))
    if n_hid:
        L.append(f"## 5. Вторичные варианты: {n_hid} скрыты до взгляда (A9.12)" + (
            "; остальные — в JSON" if sec else ""))
        L.append("")
    elif sec:
        L.append("## 5. Вторичные варианты (разведка: 3 лучших на семейство по EXP, прочитаны на CONF — не результат)")
        L.append("| id | n EXP | EXP | t_day EXP | q (BH) | посл. 40% | t посл. 40% (разведка) |")
        L.append("|---|---|---|---|---|---|---|")
        for s in [x for x in sec if x.get("selected")]:
            u = s.get("unit", "ret")
            tc, which = C.decision_t(s.get("conf") or {})
            hid = s.get("hidden_conf")
            L.append(f"| {s['id']} | {_n(s.get('exp'))} | {HIDDEN_CELL if hid else _est(s.get('exp'), u)} | "
                     f"{HIDDEN_CELL if hid else _t(s.get('exp'))} | {C.fmt(s.get('q_exp'), 3)} | "
                     f"{HIDDEN_CELL if hid else _est(s.get('conf'), u)} | "
                     f"{HIDDEN_CELL if hid else ('n/a' if not np.isfinite(tc) else f'{tc:+.2f}')} |")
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
    for fam, _ in FAMILIES:                                       # A9.17 (F15): looks kept frozen under older rules
        for dv in (conf["frozen"].get("families", {}).get(fam, {}).get("deviations") or []):
            dev.append(f"{fam}: взгляд дня {dv.get('look')} посчитан правилами {dv.get('rules')}, код сейчас "
                       f"{dv.get('current')} — вердикт оставлен замороженным, не пересчитан (A9.17; отмечено "
                       f"{str(dv.get('noted_at'))[:10]})")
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
    r["crit"] = {"which": which, "clusters": g, "t_confirm": t_conf, "t_candidate": t_cand, "t": tc}
    r.update(look_day=look_day, cutoff=pd.Timestamp(cutoff).isoformat(), kind=kind, rules=C.RULES,
             computed_at=C.utcnow().isoformat(timespec="seconds"))
    return r


def _empty_frozen():
    return {"protocol": "loggers_prereg.md + amendments 2026-12-07 (A7, A9)", "families": {}}


def _load_frozen_checked(path):
    """A9.22 (F22): (frozen dict, error). error is None for a readable file and for a true first run (neither the file
    nor its .bak exists); otherwise a short reason - the file exists but cannot be read / parsed, or it vanished while
    its .bak copy is there. With an error the caller computes no look (never restart the looks from an empty file)."""
    if not os.path.exists(path):
        if os.path.exists(path + ".bak"):
            return _empty_frozen(), f"файла нет, но есть {os.path.basename(path)}.bak (файл удалён или перемещён?)"
        return _empty_frozen(), None
    try:
        with open(path) as f:
            d = json.load(f)
    except Exception as e:  # noqa: BLE001
        return _empty_frozen(), f"не разбирается: {type(e).__name__}"
    if not (isinstance(d, dict) and isinstance(d.get("families"), dict)):
        return _empty_frozen(), "не тот формат (нет словаря families)"
    return d, None


def _load_frozen(path):
    """Frozen verdicts, or an empty structure when the file is missing / unreadable (callers that must not start from
    an empty file use _load_frozen_checked; kept for old scripts)."""
    return _load_frozen_checked(path)[0]


def _save_frozen(path, d):
    """Write atomically; A9.22 (F22): the previous version is kept as <file>.bak."""
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(_jsonable(d), f, indent=1)
    if os.path.exists(path):
        shutil.copy2(path, path + ".bak")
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


def _rep_due(cutoff, rep_day):
    return (pd.Timestamp(cutoff) + pd.Timedelta(days=rep_day) + C.LOOK_SETTLE).isoformat()


# A9.21 (F18), switch decided before the null check: when on, G2 and the gamma -> RV variants cannot become a final
# CONFIRMED_STAT at a fallback look (day 180 / 240) - at most CANDIDATE. Set from the A9.26 result (see the prereg).
RV_FALLBACK_CAP = False


def _rv_test(tid):
    return tid == "G2" or str(tid).startswith("g.rv.")


def _set_final(sm):
    """A9.9: (re)compute the final verdict of a frozen test summary from its look and replication."""
    rp = sm.get("replication") or {}
    rep = (rp["verdict"], (rp.get("conf") or {}).get("est")) if "verdict" in rp else None
    v, why, pending = C.final_verdict((sm["verdict"], (sm.get("conf") or {}).get("est")), rep)
    if RV_FALLBACK_CAP and v == "CONFIRMED_STAT" and _rv_test(sm.get("id")) and int(sm.get("look_day") or 0) > C.LOOK_DAYS[0]:
        v, why = "CANDIDATE", f"{why}; capped at CANDIDATE: gamma -> RV at a fallback look (day {sm.get('look_day')}, A9.21)"
    sm["final"] = {"verdict": v, "why": why, "pending": pending, "look_verdict": sm["verdict"]}   # A9.18: PENDING
    if pending:
        sm["final"]["due"] = rp.get("due")
    return sm


def _pre_a9r2(rules):
    """A9.17 (F15): a look frozen by code before rules A9r2 (no marker, or a label from C.PRE_A9R2_RULES)."""
    return rules in (None, "") or rules in C.PRE_A9R2_RULES


def _supersede(fz, now, warns, fam):
    """A9.10 / A9.17 (F15): looks frozen by code before A9r2 (no rules marker) are not looks under this protocol - keep
    them under 'superseded' (printed, not used) and let the current code recompute every due look on the same cutoffs.
    A look frozen under any OTHER marker than the current one (e.g. A9r2 or A9r3 under A9r4) stays frozen: its verdicts are not
    recomputed; a warning is printed and the deviation is recorded once in fz['deviations']. Returns True if fz changed."""
    looks = fz.get("looks") or {}
    changed = False
    for k in sorted(looks):
        r = looks[k].get("rules")
        if _pre_a9r2(r) or r == C.RULES:
            continue
        warns.append(f"{fam}: look day {k} was frozen under rules {r}, current code {C.RULES} - kept frozen, not "
                     "recomputed (A9.17); recorded under 'Отклонения от предрегистрации'")
        devs = fz.setdefault("deviations", [])
        if not any(d.get("look") == k and d.get("rules") == r and d.get("current") == C.RULES for d in devs):
            devs.append({"look": k, "rules": r, "current": C.RULES, "noted_at": pd.Timestamp(now).isoformat(),
                         "rule": "A9.17"})
            changed = True
    old = {k: lk for k, lk in looks.items() if _pre_a9r2(lk.get("rules"))}
    if not old:
        return changed
    fz.setdefault("superseded", []).append({"moved_at": pd.Timestamp(now).isoformat(), "looks": fz.get("looks", {}),
                                            "tests": fz.get("tests", {}),
                                            "secondary_read": fz.get("secondary_read", [])})
    fz["looks"], fz["tests"], fz["secondary_read"] = {}, {}, []
    warns.append(f"{fam}: look(s) {', '.join(sorted(old))} were frozen by code before rules A9r2 (no marker) - superseded "
                 "and recomputed on the same cutoffs (A9.10, A9.17)")
    return True


def confirmatory(res, evaluate, state, prices, now, secondary=True):
    """Compute every due scheduled look and replication once, freeze the verdicts, return {frozen, status, warnings}.
    res: exploratory results (for T0 of each folder); evaluate(fam, cutoff, start) -> family result.
    A9.9: every CONFIRMED_STAT / CANDIDATE of a look gets one replication look on (cutoff, cutoff + 120 d] (180 / 240 if
    its minimum is not met); the final verdict is in sm['final']. A9.10: looks without the rules marker are superseded."""
    path = os.path.join(state, FROZEN_NAME)
    frozen, err = _load_frozen_checked(path)
    status, warns = {}, []
    if err:                                                    # A9.22 (F22): no look from an empty file
        for fam, _name in FAMILIES:
            if fam not in res:
                continue
            t0 = (res[fam].get("inventory") or {}).get("t0")
            if t0 is not None and not (isinstance(t0, float) and not np.isfinite(t0)):
                frozen["families"][fam] = {"t0": pd.Timestamp(t0).isoformat(), "tests": {}, "secondary_read": [],
                                           "looks": {}}                       # only for the A9.12 hiding window
            status[fam] = f"взгляды не считаются: файл заморозки {FROZEN_NAME} {err} (A9.22)"
        warns.append(f"{FROZEN_NAME}: {err} - no look or replication computed, the file is not overwritten (A9.22); "
                     f"restore it (previous write: {FROZEN_NAME}.bak) with the same code")
        return {"frozen": frozen, "status": status, "warnings": warns, "frozen_error": err}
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
        changed |= _supersede(fz, now, warns, fam)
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
            new = []
            for t in r["tests"]:
                if t["id"] in todo and (t["verdict"] != "INSUFFICIENT" or last):
                    sm = _summary(t, day, cutoff)
                    if t["verdict"] == "INSUFFICIENT":
                        sm["why"] = f"final: minimum not met by day {day} - {t.get('why', '')}"
                    fz["tests"][t["id"]] = sm
                    new.append(sm)
            if secondary and sec_left > 0:
                _ranked, chosen = rank_secondary(r.get("secondary", []), exclude=fz["secondary_read"], k=sec_left)
                by_id = {x["id"]: x for x in r.get("secondary", [])}
                for sid in chosen:
                    sm = _summary(by_id[sid], day, cutoff)
                    fz["tests"][sid] = sm
                    fz["secondary_read"].append(sid)
                    new.append(sm)
            for sm in new:                                   # A9.9: CONFIRMED_STAT and CANDIDATE are replicated
                if sm["verdict"] in ("CONFIRMED_STAT", "CANDIDATE"):
                    sm["replication"] = {"due": _rep_due(cutoff, C.REP_DAYS[0]), "rep_day": C.REP_DAYS[0]}
                _set_final(sm)
            fz["looks"][key] = {"cutoff": cutoff.isoformat(), "computed_at": C.utcnow().isoformat(timespec="seconds"),
                                "finalized": [i for i in fz["tests"] if fz["tests"][i]["look_day"] == day],
                                "hashes": C.code_hashes(), "rules": C.RULES}      # A9.5 (F6), A9.10
            changed = True
        # replication looks (A9.9): one evaluation per (original cutoff, replication length)
        reps = {}
        for tid, sm in fz["tests"].items():
            rp = sm.get("replication")
            if rp and "verdict" not in rp:
                reps.setdefault((sm["cutoff"], int(rp.get("rep_day", C.REP_DAYS[0]))), []).append(tid)
        for (cut_s, rday), ids in sorted(reps.items()):
            start = pd.Timestamp(cut_s)
            rcut = start + pd.Timedelta(days=rday)
            if now < rcut + C.LOOK_SETTLE or not _prices_reach(prices, PRICE_COINS[fam], rcut + C.LOOK_SETTLE):
                notes.append(f"повтор {', '.join(ids)}: данные {start:%Y-%m-%d}…{rcut:%Y-%m-%d}, "
                             f"расчёт после {rcut + C.LOOK_SETTLE:%Y-%m-%d}")
                continue
            r = evaluate(fam, rcut, start)
            if r.get("technical_fail"):
                warns.append(f"{fam}: replication look failed technically ({r['technical_fail']}) - not frozen")
                continue
            by_id = {x["id"]: x for x in r["tests"] + r.get("secondary", [])}
            for tid in ids:
                t = by_id.get(tid)
                if t is None:                 # e.g. a secondary while this run has --no-secondary: stays pending
                    continue
                rs = _summary(t, rday, rcut, kind="replication")
                rp = fz["tests"][tid]["replication"]
                if rs["verdict"] == "INSUFFICIENT" and rday != C.REP_DAYS[-1]:
                    nxt = C.REP_DAYS[C.REP_DAYS.index(rday) + 1]
                    rp.setdefault("tries", {})[str(rday)] = rs.get("why")
                    rp.update(rep_day=nxt, due=_rep_due(cut_s, nxt))
                else:
                    rp.update({"verdict": rs["verdict"], "why": rs.get("why"), "start": start.isoformat(),
                               "cutoff": rcut.isoformat(), "rep_day": rday, "conf": rs["conf"], "full": rs["full"],
                               "crit": rs["crit"], "attribution": rs.get("attribution"),
                               "computed_at": rs["computed_at"], "hashes": C.code_hashes(), "rules": C.RULES})
                _set_final(fz["tests"][tid])
            changed = True
        n_now = _day_n(t0, now)
        done = [i for i in prim_ids if i in fz["tests"]]
        head = f"сбор с {t0:%Y-%m-%d} (T0), сегодня день {n_now}"
        fin = [i for i in done if not (fz["tests"][i].get("final") or {}).get("pending")]
        wait = [i for i in done if (fz["tests"][i].get("final") or {}).get("pending")]
        if fin:
            head += "; окончательно: " + ", ".join(f"{i} {_final_v(fz['tests'][i])}" for i in fin)
        if wait:
            head += "; ждут повтора (A9.9, пока не результат): " + ", ".join(
                f"{i} {fz['tests'][i]['verdict']} (расчёт после {str((fz['tests'][i].get('final') or {}).get('due'))[:10]})"
                for i in wait)
        status[fam] = head + ("; " + "; ".join(notes) if notes else "")
    if changed:
        try:
            _save_frozen(path, frozen)
        except OSError as e:
            warns.append(f"cannot write {FROZEN_NAME}: {type(e).__name__} - verdicts will be recomputed next run")
    return {"frozen": frozen, "status": status, "warnings": warns}


def _final_v(sm):
    """Final verdict of a frozen summary (A9.9); looks frozen before A9.9 fall back to the look verdict."""
    return (sm.get("final") or {}).get("verdict", sm.get("verdict"))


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


HIDDEN = "скрыто до взгляда (A9.12)"
HIDDEN_CELL = "скрыто"
# A9.12 / A9.15 (F13): every estimate, t and p of the open tests (all parts and EVERY nested block, e.g. whales 'follow',
# liquidations 'raw') and of the family's descriptive block (liquidations 'sensitivity_all_rows', 'raw_*'): CONF could be
# approximated from the full sample, EXP or a side statistic of the same outcomes
HIDE_KEYS = ("est", "t", "t_day", "t_week", "p", "p_floor", "placebo_t_mean", "sd")
CONF_HIDE = HIDE_KEYS                                   # name used by A9r2 code and tests
HIDE_PARTS = ("full", "exp", "conf")
HIDE_EXTRA = ("real_vs0", "follow_full", "rev_real", "rev_plac", "q_exp", "mde")   # A9.23 (F23): + MDE


def _strip(o, keys=HIDE_KEYS):
    """A9.15 (F13): remove `keys` at any depth of nested dicts / lists (in place). Returns the number removed."""
    n = 0
    if isinstance(o, dict):
        for k in keys:
            if k in o:
                del o[k]
                n += 1
        for v in o.values():
            n += _strip(v, keys)
    elif isinstance(o, (list, tuple)):
        for v in o:
            n += _strip(v, keys)
    return n


def hide_before_look(res, conf, now, secondary=True):
    """A9.12 (F12) / A9.15 (F13): from day D - 10 after T0 until the look of day D is frozen (D = the family's next look
    with tests still open), the exploratory pass shows no estimate / t / p of the tests not yet frozen - at any depth of
    their dicts - and none in the family's descriptive block (JSON and report)."""
    hidden = {}
    for fam, _ in FAMILIES:
        fz = conf["frozen"].get("families", {}).get(fam)
        if fam not in res or not fz or not fz.get("t0"):
            continue
        done = set(fz.get("tests") or {})
        open_prim = [i for i in PRIMARY[fam] if i not in done]
        nxt = [d for d in C.LOOK_DAYS if str(d) not in (fz.get("looks") or {})]
        if not nxt or not (open_prim or (secondary and len(fz.get("secondary_read") or []) < 3)):
            continue
        if _day_n(fz["t0"], now) < nxt[0] - C.HIDE_DAYS:
            continue
        n = 0
        for t in res[fam].get("tests", []) + res[fam].get("secondary", []):
            if t.get("id") in done or not isinstance(t.get("conf"), dict):
                continue
            for k in HIDE_EXTRA:
                t.pop(k, None)
            _strip(t)                                            # A9.15: every part and every nested block
            t["hidden_conf"] = True
            n += 1
        n_desc = _strip(res[fam].get("desc") or {})              # A9.15: e.g. liq sensitivity_all_rows, raw_*
        hidden[fam] = {"look_day": nxt[0], "tests": n, "desc_keys_removed": n_desc}
    return hidden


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
    conf["hidden"] = hide_before_look(res, conf, now, secondary) if explore else {}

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
                             "schedule_status": conf["status"], "rules": C.RULES,
                             "hidden_before_look": conf.get("hidden", {})}), f, indent=1)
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

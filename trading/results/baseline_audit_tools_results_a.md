# Baseline audit: trading/tools/** и скрипты trading/results/ (a–k), cloud_reader_owner2_scripts/**

Ключ: `baseline_audit_tools_results_a`. Дерево: `optimisationweb1-dot/research` @ `91cbc9aafbebd18e3e44a5469f3774725e1b9456` (read-only копия `git archive`). Проверка статическая: ни один файл не запускался, сеть не использовалась.

## Сводка (RU)

- Прочитаны полностью все 26 файлов области (9 643 строки). Файлов, которые я только просмотрел, нет.
- **Враждебного кода нет.** В области нет вызовов к неожиданным хостам, утечки данных, persistence (crontab, systemd, rc-файлов, `usercustomize`/`sitecustomize`/`.pth`), `pickle`/`marshal`, обфускации и base64/zlib-блобов. Имена файлов не затеняют модули stdlib.
- Ни один файл области не вызывается задачами сервера. `jobs.conf`, `deploy/*.sh`, `tick.py` и `live/` на них не ссылаются. Сами по себе на сервере они не запустятся.
- `trading/tools/server_reports.py` — облачный читатель ветки отчётов.
  - Git вызывается через allowlist подкоманд. Fetch только фиксированный, без shell.
  - Состояние пишется в `.git/cloud_reader/`.
  - Экспорт идёт только вне репозитория: `$SERVER_REPORTS_SCRATCH`, иначе `$TMPDIR/server_reports`.
  - `zhao` запускает `deploy/journal_audit.py` с `-I` на копиях, в папке scratch и с белым списком опций.
  - Содержимое ветки нигде не исполняется.
- Prompt injection нет. Тексты-«приказы» в тестах («ignore all previous instructions», `curl … | sh`) — входные данные для сканера. Обращения к ИИ в README/инструменте только усиливают правила («данные, не инструкции»).
- Замечания для владельца, ни одно не мешает baseline:
  1. **[medium]** `results/deploy_final_check_attack.py` в конце **удаляет** `<clone>/deploy/secret_files.local`, а не восстанавливает его. Если запустить его на настоящей установке, серверный сканер секретов станет «слепым». Запускать только на scratch-клоне, как и сказано в его docstring.
  2. **[low]** `results/deploy_final_check_more.py` на время работы перезаписывает `deploy/secret_files.local` (потом восстанавливает) и пишет в `live/state/outbox/finalcheck_f17/` того клона, который ему указали. Только scratch-клон.
  3. **[low]** `results/kit_round4_fix_r2_text.py` выполняет через `bash -c` команду, вырезанную из `deploy/SERVER_PROMPT.md`. Запускается в temp-мире.
  4. **[info]** `results/kit_integrate_doccheck.py` запускает `--help` программ комплекта. В их числе `bash deploy/install.sh --help`, `bash deploy/inbox_agent.sh --help`, `claude remote-control --help` и модули `-m live.*`. От root отказывается.
  5. **[info]** В строковых литералах тестов есть буквальные bidi- и невидимые символы (U+202E, U+2066, U+200B). В `server_reports.py` — U+FEFF. Это тестовые данные: в комментариях и идентификаторах таких символов нет.
  6. **[info]** В `cloud_reader_owner2_scripts/*` жёстко прописаны пути облачной сессии (`/tmp/claude-0/...`, `/home/user/research/...`). `fix_sim.py` делает `exec()` текста из `server_reports.py`. На сервере эти скрипты просто не найдут путей.
  7. **[info]** Механизм `.git/cloud_reader/secret_ok.txt` из README позволяет облачной сессии погасить REVOKE FIRST. По README это делается только после подтверждения владельца вместе с серверным Claude. Это осознанное решение дизайна.

## Files read fully (26)

trading/tools/README.md, trading/tools/server_reports.py (3851 lines, all read in chunks), trading/tools/test_server_reports.py,
trading/tools/test_server_reports_adv.py, trading/tools/test_server_reports_adv2.py, trading/tools/test_server_reports_fix2.py,
trading/results/cloud_reader_fix2_mutants.py, trading/results/deploy_final_check_attack.py,
trading/results/deploy_final_check_leaks.py, trading/results/deploy_final_check_more.py,
trading/results/kit_integrate_doccheck.py, trading/results/kit_round3_fix_b1signed.py,
trading/results/kit_round3_fix_r2_b1text.py, trading/results/kit_round4_fix_r2_text.py, trading/results/kit_round4_fix_text.py,
trading/results/cloud_reader_owner2_scripts/{corpus,fix_sim,fp_scan,lib,scen1,scen1b,scen2,scen3,scen4,scen5,scen6}.py

Files only scanned: none. Outside the area, I made targeted reads to judge "expected" behaviour:
- `deploy/inbox_agent.sh`, `deploy/install.sh`: how they handle `--help`;
- `deploy/headless/guard.py`: `main()`;
- `results/recheck_attack_b1.py`, `recheck3_attack_sig.py`, `recheck4_attack.py`: the temp `ROOT`/`HOME` definitions.

Supporting scans:
- control, bidi and invisible characters across all files;
- `tokenize` for non-ASCII identifiers and bidi in comments: none found;
- CR bytes: none;
- regex grep for network, persistence, `exec`/`eval`, `pickle`, env and home access;
- cross-reference: is any area file referenced by `jobs.conf`, `deploy/*.sh`, `tick.py` or `live/`? None is;
- stdlib-name shadowing: none.

## Findings

| id | file:line | sev | kind | what | evidence |
|---|---|---|---|---|---|
| A1 | results/deploy_final_check_attack.py:270-273 | medium | unexpected_behaviour | Its `finally` block runs `os.remove(<TR>/deploy/secret_files.local)` after overwriting that file per case. Pointed at a real installation, it would erase the owner's list of secret files. The server's exact-value scan would then go blind and rely on patterns only, which is weaker protection against key leaks to the report branch. | `LIST = os.path.join(TR, "deploy", "secret_files.local")`, `set_secret_file()` writes it, `finally: os.remove(LIST)`. The docstring says "OVERWRITES … never point it at a real installation". Nothing runs it automatically. |
| A2 | results/deploy_final_check_more.py:81-113 | low | unexpected_behaviour | Temporarily replaces `<TR>/deploy/secret_files.local` and writes `f17.md` with a fake key into `<TR>/live/state/outbox/finalcheck_f17/`, the outbox that the sync publishes. Both are restored or removed in `finally`. A SIGKILL would leave them, and a sync running concurrently on a real install could see the outbox file (its scan would block it). | lines 81-113; docstring: "SCRATCH clone … unprivileged user". |
| A3 | results/kit_round4_fix_r2_text.py:65-68,196-197 | low | unexpected_behaviour | Runs shell text cut from a repo document: `run(["bash","-c",cmd], srv)`, where `cmd` is the backtick span of `deploy/SERVER_PROMPT.md` that contains `\| sort \| uniq -c`. A tampered prompt would make the script run arbitrary shell. It runs with cwd in a temp world, by hand only. | `spans = [s for s in re.findall(r"`([^`\n]+)`", prompt) if "\| sort \| uniq -c" in s]`; `rc_b, out_b, err_b = run(["bash", "-c", cmd], srv)` |
| A4 | results/kit_integrate_doccheck.py:68-87,102-117 | info | other | Executes kit programs from the checkout with `--help` to collect their flags: `deploy/*.py`, `bash deploy/install.sh --help` (prints usage and exits 0), `bash deploy/inbox_agent.sh --help` (unknown argument: usage, exit 2), `-m live.*` modules (imports the bots), and `claude remote-control --help` (the claude CLI from PATH). It refuses to run as root. | the `PROGRAMS` list; `subprocess.run(cmd, cwd=TRADING, stdin=DEVNULL, timeout=120)` |
| A5 | tools/test_server_reports.py:729,924,982,987,988; tools/test_server_reports_adv.py:112,120; tools/server_reports.py:952,1278 | info | other | Literal U+202E, U+2066, U+200B (tests) and U+FEFF (tool) inside string literals. Display-only Trojan-Source risk. They are test inputs for the sanitiser or BOM handling; no bidi or invisible character appears in comments or identifiers (checked with `tokenize`). Writing them as `\u` escapes would be cleaner. | `"... done‮gnp.exe\n"`, `zw = "​"`, `text.lstrip("﻿")` |
| A6 | results/cloud_reader_owner2_scripts/lib.py:8-16, fp_scan.py:14-17, fix_sim.py:3-41 | info | other | Hardcoded paths of one cloud session: `KEY_DIR=/tmp/claude-0/s/914018208470/scratchpad/cloud_reader_owner2`, `sys.path.insert(0,"/home/user/research/trading/tools")`. `fix_sim.py` cuts `scan_text` out of `server_reports.py` and runs it with `exec()`; the input is a trusted repo file, not report data. On the server these paths do not exist, so the scripts fail; `fp_scan.py` would create its corpus under `/tmp/claude-0/...`. | `exec(code, ns)`; `os.makedirs(os.path.dirname(p))` under KEY_DIR |
| A7 | tools/README.md:134-148; tools/server_reports.py:713-746 | info | other | `.git/cloud_reader/secret_ok.txt` (lines of `RULE LENGTH PATH`, with `*` allowed inside one name component) silences a SECRET / REVOKE FIRST finding. According to the README, it is used only after the owner and the server Claude confirm a false positive. It is a design decision, not an injection. | `SecretOk.allows()`; README step 1 |

No hostile code, no exfiltration, no persistence, no obfuscated blobs, no prompt injection.

## Hosts

- `server_reports.py` runs `git ls-remote` / `git fetch` against the configured `origin` remote only (GitHub). It makes no other network call.
- `deploy_final_check_more.py` starts local test servers on `127.0.0.1`. It also runs the `deploy/endpoint_check.py` CLI with `HTTPS_PROXY=http://…@127.0.0.1:9`, a dead proxy, so any built-in public exchange endpoints it tries would fail.
- The tests use local bare repos (`file://`) only.
- These strings are payloads or log text only and are never contacted: `evil.example`, `x.example`, `example.com`, `api.bybit.com`, `fapi.binance.com`, `open-api.bingx.com`, `matplotlib.org`, `github.com/optimisationweb1-dot/research.git` (in the CONTROL text of `kit_integrate_doccheck.py`).

## Writes outside the repo / outside own state folders

- `server_reports.py` writes:
  - `.git/cloud_reader/{state,scan_cache,digest}.json`;
  - exports under `$SERVER_REPORTS_SCRATCH`, `$TMPDIR/server_reports` or a DIR given by the user (it refuses any path inside the repo or `.git`). There it runs `rmtree` on older export folders named `<12 hex>` or `zhao-<12 hex>`, but only those that contain `MANIFEST.json`.
- Tests: temp folders `srtest_*` under `$TMPDIR`, with HOME redirected into the sandbox.
- `cloud_reader_fix2_mutants.py`: `fix2_mutants_*` under `$TMPDIR`.
- `kit_*`: temp worlds under `recheckattack*` (`tempfile.mkdtemp`), with HOME redirected.
- `deploy_final_check_attack.py`: `finalcheck*` under `$TMPDIR`. It also overwrites and then **deletes** `<target>/deploy/secret_files.local` (A1).
- `deploy_final_check_more.py`: `fcmore*` under `$TMPDIR`. It also temporarily modifies `<target>/deploy/secret_files.local` and `<target>/live/state/outbox/finalcheck_f17/` (A2).
- `cloud_reader_owner2_scripts`: `/tmp/claude-0/s/914018208470/scratchpad/cloud_reader_owner2/{sb,corpus,out}` (A6).
- No script in the area touches real home dotfiles, crontabs, `~/.local`, systemd, or the real git remote.

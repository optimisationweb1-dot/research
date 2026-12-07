# Независимая проверка третьего круга, второй проход: взгляд взломщика (07.12.2026)

**Вердикт: NO-GO. Первую строку `SERVER_RUNBOOK.md` пока не менять на READY. Код подписей держится: ни одна атака с чужим ключом, поддельной подписью, подменой файла ключа, подменой настроек git или переменных окружения до сервера не дошла. Блокируют два пункта, оба исправляются только текстом: B1 — в `STATUS.md` проекта осталось старое, слабое правило облачной сессии (файл оркестратора); B2 — в правиле облака (`inbox/README.md`, раздел 3, пункт 3) неверный список того, что запускает сервер.**

## Коротко для владельца

- **Что проверено и держится.** Я повторил все атаки второго и третьего круга под обычным пользователем и добавил 15 новых. Сервер останавливается, если коммит подписан чужим ключом, если чужое содержимое прикрыто скопированной подписью облака, если взломщик дописал свой ключ в файл ключей, если неподписанный коммит спрятан за подписанным merge. Подмена программы проверки подписи через настройки git тоже не проходит. Все тесты прошли: 354 теста и 64 случая самопроверки охранника, 0 ошибок. Утечек ключей в ветку отчётов нет (0 из 19 подложенных значений).
- **B1 (блокирует, правит оркестратор).** Новая сессия облачного Claude читает `STATUS.md`, а там старая версия правила. По ней ключ берётся из файла, который может подменить взломщик. Номер, на котором стоит сервер, неизвестно откуда брать. А «свой» коммит определяется по подписи и автору. Если ключ подписи общий для всех облачных сессий Claude Code (это до сих пор не проверено), чужой код по этому правилу доходит до сервера: в песочнице дошёл (V01b). По новому правилу из `inbox/README.md` тот же случай останавливается. Исправление — заменить абзац в `STATUS.md`, точный текст в разделе 3.
- **B2 (блокирует, правка одной фразы).** Правило облака перечисляет, что «запускает или загружает сервер»: `deploy/`, `live/`, `tools/` и ещё несколько имён. Список неполный. Задача `gex` каждые 15 минут загружает `trading/gex_levels.py`. Кроме того, все задачи запускаются из папки `trading/`, поэтому новый файл `trading/json.py` подменяет стандартную библиотеку Python. В песочнице такой файл сработал (V03s). Исправление: «безопасных путей нет», точный текст в разделе 3.
- **Что от вас.** Ничего нового: пересылайте облачному Claude полный номер, на котором стоит сервер. Если облачный Claude пишет «В ветку кода кто-то добавил коммиты не от меня», сервер не обновляйте.
- **Не блокирует, но стоит исправить вместе с B2.** (N1) Проверка облака молча «проходит», если git не нашёл последний номер или клон неполный (shallow). (N2) Нигде не запрещено переносить чужой коммит через cherry-pick или squash, а после такого переноса у коммита подпись облака. (N3) Строка «Отпечаток ключа облака» обещает больше, чем даёт: поддельный промпт её просто не проверит.
- **Не проверено.** Общий ли ключ подписи для всех облачных сессий Claude Code — проверить. Настоящий сервер, GitHub, Telegram, биржи и настоящий Claude Code не проверялись.

---

# Technical report (English)

Checker: `recheck3_attack_r2`, independent, attacker lens (push access to GitHub, no access to the server; where
said, also his own Claude Code session, i.e. a possibly shared signing key). Default stance NO-GO. I edited no kit
file. Files written: this report, `trading/results/recheck3_attack_r2_progress.md`, and the reproduction script
`trading/results/recheck3_attack_r2.py` (15 scenarios V01a–V06sq).

## 0. Setup

- Kit under test: the working tree of `/home/user/research` at 12:52 UTC (on top of `9447bcd`, with the uncommitted
  edits of `kit_round3_fix_r2`), overlaid on a fresh clone and committed in scratch as `826256a`
  (`/tmp/claude-0/s/914018208470/scratchpad/recheck3_attack_r2/srv/home/research-trading`). sha256 of the 22 kit
  files (deploy `*.py`, `*.md`, `inbox/*`, `cloud_signers`, `headless/guard.py`, doccheck) at the start and at the
  end: identical.
- Everything that runs kit code or my scripts ran as `simtrader` (uid 30033) through
  `setpriv --reuid simtrader --regid simtrader --init-groups --inh-caps -all --ambient-caps -all --bounding-set -all`,
  `nice 12`, a private mount namespace with the scratch folder as `/mnt` (`as-sim.sh`, copied from the fixer's
  scratch, only `S=` changed). `stat -c %a /dev/null` = 666 before and after every run. Root only built the scratch
  clone, read files, and ran read-only `git log`/`verify-commit` on the real repository with
  `-c gpg.ssh.program=/usr/bin/ssh-keygen`. No fetch, push, commit or crontab change in the real repository; no
  contact with GitHub.
- Logs: scratchpad `recheck3_attack_r2/log/` (`tests/s1_*`, `scripts/r1_*`, `b1text.out`, `e2e.out`, `plant.out`,
  `r2.out`, `doccheck*.out`).

## 1. Orchestrator facts and fixer claims (reproduced)

| claim | my run | result |
|---|---|---|
| all commits signed by one key | `log --format='%G? %GK'` with the one-line pinned file | `serene-cori-jokmev` 67/67, `gifted-fermat-4vd028` 12/12, all `G SHA256:32dP45eSMmVSt/G/CGvcxl/P+MO3Nwj9xeTh/GSA2wc`; `verify-commit HEAD`: `Good "git" signature …`; the README's `grep -v` line on HEAD's history prints 0 lines |
| fingerprint without repository files | `-c gpg.ssh.allowedSignersFile=/dev/null log -1 --format='%G? %GK'` | `U SHA256:32dP45…` (as the README says) |
| suites | `run_suites.sh` as simtrader | test_tick 61 OK, test_sync 114 OK, test_journal_audit 52 OK (1 skip), test_zhao_fetch 69 OK, test_endpoint_check 5 OK, guard self-test 18 allow / 46 deny / 0 failures, test_guard 53 OK (1 skip, root-only), check-config 11 jobs, `bash -n` OK |
| round-2/3 scripts | `run_scripts.sh` as simtrader | `recheck_attack_b1` DOS=4 NOTE=3 SAFE=10 (S08, S09, **S10 SAFE**); `kit_round3_fix_b1signed` DOS=3 NOTE=2 SAFE=12 (S10, S12 SAFE); `recheck3_attack_sig` ATTACK=2 INFO=1 NOTE=3 SAFE=8 (T07, T09 now SAFE; T11s/T11n model the OLD text); `recheck_attack_guard` 26/0; `recheck_attack_scan` 67/19 (documented blind spots); `deploy_final_check_attack` 187/3; `deploy_final_check_more` 41/0 |
| new rule replay | `kit_round3_fix_r2_b1text.py` | SAFE=4 (R11n, R11s, R11u, R03c) |
| end-to-end | `recheck_attack_e2e.py`; the fixer's `e2e_plant.sh` | 7 steps, 0 failed, 0 leak hits; plant: 9 files, WARNING for the 0-value file, `simtrad+` shown as `<user>`, 0 of 19 values on the local `server-sync` |
| doccheck | `kit_integrate_doccheck.py` / `--control` | 675 mentions, 0 problems / 29 of 29 |

All of the fixer's numbers hold. Two caveats on what they mean: `b1text` models point 3 mechanically («foreign» =
not created by the cloud in the scenario), so it proves the procedure is right when it is followed strictly, not that a
model will follow it; and its SAFE depends on the session reading `inbox/README.md` at all (B1).

## 2. New attacks (`results/recheck3_attack_r2.py`, as simtrader, log `r2.out`)

SUMMARY ATTACK=4 DOS=2 INFO=1 NOTE=4 SAFE=3. «SHARED key» means the attacker signs with the cloud's own test key
(the model in which only R1 holds).

| # | attack | result |
|---|---|---|
| V01a | the rule as **`STATUS.md`** writes it (key file = the clone's `trading/deploy/cloud_signers`), attacker adds his key to that file | **NOTE**: every row `G`, author `cloud` everywhere; only the fingerprint at the end of the line differs. The server stops it (exit 8) |
| V01b | the `STATUS.md` rule, SHARED key, F made like a cloud WIP commit | **ATTACK**: acceptance «сделаны облачными сессиями + подписаны ключом» is met. The id goes out, the server takes it (exit 0, hostile file in the checkout). The README rule gives SAFE on the same world (R11n) → **B1** |
| V02a | SHARED key; the cloud's clone is shallow and lacks the last id; README points 1–2 run literally | **ATTACK** (if the reader goes by the text): command 1 exits 128 with `fatal: Invalid revision range …` on stderr and prints nothing; the `grep -v` pipe prints nothing, so «must print NOTHING» holds and no commit is listed as foreign → **N1** |
| V02b | SHARED key; NEW server (no last id), «list the WHOLE history» in a shallow clone | **ATTACK**: command 1 exits 0, lists 3 commits, F (below the depth) is not listed, no warning at all; the new server clone holds the hostile file → **N1** |
| V02c | full clone, last id unknown (typo, rewritten history) | NOTE: same empty output with `fatal:` on stderr. For a rewritten history the server refuses anyway (`not ahead`, S07) |
| V03s | SHARED key; F adds `trading/json.py` and changes `trading/gex_levels.py` (neither is in README point 3's list) | **ATTACK**: no REVIEW FIRST, `--pull --to` exit 0; then `python3 -m live.probe` started from `trading/` (exactly how `jobs.conf` starts every job) runs the planted `json.py` → **B2** |
| V03o | the same with the attacker's OWN key | SAFE: exit 8 (signature check) |
| V04 | `gpg.ssh.program`, `gpg.ssh.allowedSignersFile`, `include`/`includeIf`, `safe.directory=*`, `log.showSignature`, `gpg.program` injected through `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_COUNT/KEY_0/VALUE_0`, `GIT_CONFIG_PARAMETERS` and the server's own `.git/config` (a fake ssh-keygen that answers `Good` with the pinned fingerprint) | **SAFE**: exit 8, `2 of 3 signed`. `-c` on the command line wins over every config file; `GIT_CONFIG_COUNT/PARAMETERS` are dropped by `git_env()` |
| V04p | the same fake `ssh-keygen` FIRST on PATH (absolute dir outside the repo) | INFO: taken (exit 0). Needs a PATH the operator set or earlier code execution as the kit user → N6 |
| V05a/b | `cert-authority` in the options of `cloud_signers` at HEAD (two spellings) | DOS, fail closed: the kit pins no key and stops every update; check 4 fails too (rc 1). Consistent |
| V05c | `valid-before=…` AFTER the key (a comment for ssh-keygen) | SAFE: both the kit and check 4 accept, both read it as a comment |
| V06ch / V06sq | the cloud cherry-picks / squash-merges a foreign commit | NOTE: the copy is a commit made IN this session and signed by the cloud key; grep prints nothing; the server takes it. No text forbids re-creating a foreign commit → **N2** |

Covered by the re-run scripts and not repeated: commit signed by another key (T01), the cloud's signature over
different content (T02, `BAD signature`), `cloud_signers` changed in the target (T03, REVIEW FIRST with ADDED/REMOVED)
and at HEAD after the owner's `--reviewed` (T04: every later `--pull` prints `NOTE: … pins 1 key(s) that are not the key
in the prompt`, by design no stop), merge commit with an unsigned parent (S10 signed world), unsigned commits behind a
signed octopus merge (T05), replace ref (T06, DANGER + `NOT signed`), graft (T07, now SAFE), key inside a quoted option
(T09, now SAFE: no key pinned), CRLF (T10, SAFE). History rewrite before the last id: the server refuses (S07).
40-hex path on github.com: see N4.

Is the R1 text consistent with the cloud's standing instruction to integrate remote commits after a rejected push?
Yes: point 4 allows fetch and merge and says it never makes what it brought one's own; recovery needs a force-push
only «on the owner's decision». What is missing is the reverse case: integrating by cherry-pick, rebase of a branch that
holds the foreign commit, or squash re-creates the commit as one's own (V06) → N2.

## 3. Blocking items with exact replacement text

### B1 (HIGH, blocking; file of the orchestrator): `STATUS.md` holds the old rule

`/home/user/research/STATUS.md` line 100 («**Правило для облачных сессий (07.12.2026).** …»). `CLAUDE.md` sends
every session to `STATUS.md` for the current state. A fresh cloud session asked «какая версия для сервера?» therefore
finds this rule first, and nothing in it points to `inbox/README.md`. It repeats all three holes of round-3 B1:
the key from the clone's `trading/deploy/cloud_signers` (T03c/V01a), the last id with no source («которым владелец
пользовался последним», B1.1), and «все коммиты сделаны облачными сессиями этого проекта и подписаны» as the
acceptance test (V01b: ATTACK under the shared key). Replace that paragraph with:

```
- **Правило для облачных сессий (07.12.2026, обновлено).** Номер версии для сервера облачная сессия даёт владельцу только по процедуре `trading/deploy/inbox/README.md`, раздел 3, пункты 1–4; она главнее этого абзаца, прочитать её перед любым номером. Кратко: (1) последний номер — только полный 40-значный номер из чата владельца («Сервер сейчас на версии …») или номер, который эта сессия сама дала ему в этом чате; не из `server-sync` и не короткий; (2) ключ — строка из README (`printf … > /tmp/cloud_signers.pinned`), не файл `trading/deploy/cloud_signers` клона; (3) подпись и автор `Claude <noreply@anthropic.com>` не доказывают, что коммит наш: ключ может быть общим для всех облачных сессий Claude Code (проверить); каждый коммит, сделанный не в этой сессии, в том числе пришедший через fetch/pull/merge после отклонённого push, — чужой, пока все его изменения не прочитаны (`git show`) и не сопоставлены с названной работой проекта; (4) при чужом коммите номера нет, владельцу — «В ветку кода кто-то добавил коммиты не от меня. Сервер не обновляйте, пока мы не разберёмся.» Чужой коммит нельзя переносить через cherry-pick, rebase или squash: копия получает подпись облака.
```

Optionally also one line in `CLAUDE.md`, section «Правила работы» or at the end: «Номер версии для сервера — только по
`trading/deploy/inbox/README.md`, раздел 3.» After the edit, `kit_round3_fix_r2_b1text.py` covers the procedure; a
doccheck rule can assert that `STATUS.md` names `inbox/README.md` and no longer contains `с файлом
\`trading/deploy/cloud_signers\``.

### B2 (HIGH, blocking; kit text): README point 3 misstates what the server runs

`trading/deploy/inbox/README.md`, section 3, point 3, the sentence «A change you cannot match in anything the server
runs or loads (`trading/deploy/`, `trading/live/`, `trading/tools/`, whatever `deploy/jobs.conf` starts, any
`.claude`, `CLAUDE.md`, `AGENTS.md`, `.mcp.json`, `.gitmodules`, `cloud_signers`) makes the commit foreign.» That list
is the only place that tells the cloud what is dangerous, in the only control that holds against a shared key. It
is wrong: `live/loggers/gex_logger.py:47` (job `gex`, every 15 min) and `live/whales/digest.py:268` import
`trading/gex_levels.py`, and every job runs `{py} -m live.…` with `trading/` as its working folder (`tick.py:1094`,
`cwd=ctx.root`), so `sys.path[0]` is `trading/` and any new `trading/<name>.py` replaces the module `<name>` (V03s:
`trading/json.py` ran; the same goes for `ccxt`, `numpy`, `requests`, …). The kit's own `pull_risks()` does not flag
such files either (fine while the signature check carries the server side; not fine for the cloud text). Replace
the sentence with:

```
     No path is harmless: the jobs run `python3 -m live.…` with `trading/` as the working folder, so every `.py`
     file anywhere under `trading/` can run on the server (`trading/gex_levels.py` is imported by the `gex` job
     every 15 minutes; a new `trading/json.py` or `trading/ccxt.py` replaces the library of that name), and so does
     everything in `trading/deploy/`, `trading/live/`, `trading/tools/`, any `.claude`, `CLAUDE.md`, `AGENTS.md`,
     `.mcp.json`, `.gitmodules` and `cloud_signers`. One change you cannot match makes the commit foreign, wherever
     it is.
```

Doccheck rule: section 3 of `inbox/README.md` contains `gex_levels.py` and `No path is harmless`, and does not contain
`anything the server runs or loads (`. The same list idea, if repeated, in prompt section 8 / `OWNER_GUIDE` 8.1:
none found by grep.

## 4. Non-blocking items (ranked)

| # | sev | finding | exact fix |
|---|---|---|---|
| N1 | MEDIUM | The check fails open on a git error or a shallow clone. When `<last id>` is not in the clone, command 1 exits 128 and the `grep -v` pipe prints nothing, which the text calls the pass condition (V02a). In a shallow clone «list the WHOLE history» silently stops at the depth (V02b; no message, rc 0). This session's clone is not shallow; sessions made through `create_session` default to a 50-commit depth [provider docs: the tool description in this session], and the branch has 67 commits | `inbox/README.md` point 2, before the code block: «First `git rev-parse --is-shallow-repository` must print `false` (if `true`: `git fetch --unshallow origin`), and `git cat-file -e <last id>^{commit}` must exit 0 (if not: give no id, ask the owner).» After «The second command must print NOTHING:» add: «and command 1 must exit 0 and list at least the new id. An error (`fatal: …`) or an empty list is a FAILED check, not a clean one: the second command then prints nothing too.» Doccheck: section 3 contains `--is-shallow-repository` |
| N2 | MEDIUM | Re-creating a foreign commit makes it «yours»: cherry-pick, squash, rebase of a branch that holds it, amend (V06: signed by the cloud, grep clean, server takes it). Point 3 judges by «made in THIS session» | Point 4, after «…it never makes what it brought your own.»: «Never re-create a commit you did not make (cherry-pick, rebase, squash, amend, «redo» by hand): the copy carries the cloud signature and looks like your own work. Your own commits are the ones `git reflog` of this clone shows as `commit:` / `commit (merge):` with your own message; a `cherry-pick:` or `rebase` entry is not.» |
| N3 | LOW | The second channel «Отпечаток ключа облака» is oversold. `OWNER_GUIDE.md` §2 step 3 says the line cannot be forged while «подделавший версию мог подделать и отпечаток в промпте». But a forged version comes with a forged prompt, and that prompt simply does not run check 4 or the comparison. With a shared key, the attacker's commit has the same fingerprint. So the line only helps against an edit of `cloud_signers`/rule 10 alone | `OWNER_GUIDE.md` §2 step 3, replace the sentence «Отпечаток нужен потому, что … а строку из чата облачного Claude — нет.» with «Отпечаток — дополнительная сверка: он ловит подмену ключа в файлах версии, но не поддельный промпт (поддельный промпт эту строку просто не проверит). Главная защита — полный номер и текст промпта именно этой версии из чата облачного Claude.» Same idea in `inbox/README.md` «For a NEW server …»: add «It does not help against a forged prompt or a shared key.» |
| N4 | INFO (проверить) | Prompt source for a new server: `/blob/<полный номер>/trading/deploy/SERVER_PROMPT.md`. GitHub refuses ref names of exactly 40 hex characters (round 2), but whether a branch named `<40 hex>/trading/deploy` is refused, and how the web UI resolves `/blob/<id>/trading/deploy/…` if it exists, is not known. Could not be tested (no writes to GitHub) | `OWNER_GUIDE.md` §2 step 2: make «попросите облачного Claude прислать этот текст в чат» the first choice, and add «на странице GitHub над текстом должен стоять тот же полный номер». Or: проверить on a throwaway repository |
| N5 | LOW | «every commit of this branch carries the signature … so the longer list costs nothing» (point 1): listing is cheap, but point 3 then requires reading the diff of every commit made outside this session, for the whole history on a first server | Replace «so the longer list costs nothing» with «the longer list is cheap, but point 3 applies to every commit in it» |
| N6 | INFO | `find_ssh_keygen()` takes the first absolute PATH entry. Claude Code installs into `~/.local/bin`, which is usually early on an interactive PATH and writable by the kit user. After ONE compromise (for example a hostile update taken with `--reviewed`), a planted `~/.local/bin/ssh-keygen` makes every later signature check pass (V04p) | Optional: prefer fixed system paths: `for p in ("/usr/bin/ssh-keygen", "/bin/ssh-keygen", "/usr/local/bin/ssh-keygen"): if os.path.isfile(p) and os.access(p, os.X_OK): return p` before the PATH loop; a test with a fake on PATH |

Unchanged from earlier rounds (not regressions): I1 (refs named like the id → DoS: S03b, S04), I2 (attacker text in
subjects reaches the operator: S06, now with `[NOT signed]` next to it), history rewrite = DoS (S07), the documented
scan blind spots (67/19, 187/3).

## 5. Do the docs promise more than the code does?

- `--pull` prints `the code checkout is at <40> [<status>]` on every run; `--pull --to` prints `now at <40>` / `already
  at <40>`: true (`sync_reports.py:3792`, `3723`, `3775`; tests `Round3R2Pull`).
- «The server checks the same signatures again … and stops on any other»: true (T01–T05, V04).
- REVIEW FIRST names ADDED/REMOVED fingerprints with «the prompt's key / not the prompt's key»: true (T04).
- «an odd line pins no key»: true, fail closed (T09, V05a/b).
- «an ssh-keygen inside the repository … is never used»: true; one on an earlier absolute PATH entry is used (N6, as
  documented: «same trust as git»).
- `inbox/README.md` point 3's list of what the server runs: **false** (B2).
- `OWNER_GUIDE.md` §2 step 3 on the fingerprint line: overstated (N3).
- `STATUS.md`: contradicts the README (B1).
- Runbook first line: `DRAFT v0.15 (2026-12-07): do only phases 0 and 1 until this first line says READY.` Correct.

## 6. Tests (as simtrader, 12:52–13:10 UTC, `/dev/null` 666 before and after every run)

| run | result |
|---|---|
| `deploy/test_tick.py` / `test_sync.py` / `test_journal_audit.py` / `test_zhao_fetch.py` / `test_endpoint_check.py` | 61 OK / 114 OK / 52 OK (1 skip) / 69 OK / 5 OK |
| `deploy/headless/guard.py --self-test`; `deploy/test_guard.py` | 18 allow, 46 deny, 0 failures; 53 OK (1 skip) |
| `deploy/tick.py --check-config`; `bash -n install.sh inbox_agent.sh` | OK, 11 jobs; OK |
| doccheck / `--control` | 675 mentions, 0 problems / 29 of 29 |
| round-2/3 scripts, e2e | section 1 |
| `results/recheck3_attack_r2.py` (new) | ATTACK=4 (V01b → B1; V02a, V02b → N1; V03s → B2) DOS=2 INFO=1 NOTE=4 SAFE=3 |

Total: 354 unittest tests and 64 guard cases, 0 failures.

## 7. What could not be checked

- **Whether the signing key is shared by all Claude Code cloud sessions** (проверить). Every ATTACK above is in that
  model; with a per-account key, V01b, V02a/b and V03s turn SAFE on the server, and the attacker needs a commit already
  signed by this account (only splicing existing signed commits, plus N2).
- Whether a real cloud session reads `inbox/README.md` before giving an id, follows point 3 (a model's judgement), or
  works in a shallow clone (this one is not shallow; 67 commits).
- GitHub: `/blob/<id>/…` resolution with a branch `<id>/…` (N4), «Require signed commits», force-with-lease recovery.
- A real server, cron, systemd, Telegram, exchanges, Claude Code level 2 and Remote Control; git older than 2.34,
  OpenSSH older than 8.2, Python 3.8/3.9, GPG/x509 signatures; case B as root (not run as root by rule).

## Sources

- Local, 07.12.2026: `trading/results/kit_round3_fix_r2.md`, `recheck3_attack.md`, `recheck_attack.md`,
  `recheck_operator.md`, `kit_round2_fix.md`; scripts `recheck_attack_b1.py`, `kit_round3_fix_b1signed.py`,
  `recheck3_attack_sig.py`, `kit_round3_fix_r2_b1text.py`, `recheck_attack_scan.py`, `recheck_attack_guard.py`,
  `recheck_attack_e2e.py`, `deploy_final_check_attack.py`, `deploy_final_check_more.py`, `recheck_operator_plant.py`;
  the kit at scratch `826256a`; `/home/user/research/STATUS.md` (line 100) and `CLAUDE.md`; logs in the scratchpad
  `recheck3_attack_r2/log/`.
- Git history of `claude/serene-cori-jokmev` and `claude/gifted-fermat-4vd028` (local refs, read-only, 07.12.2026);
  git 2.43.0, OpenSSH `ssh-keygen` of the sandbox, Python 3.11.
- [provider docs] Description of the `create_session` tool in this session («number of commits of history to fetch
  (default 50)»), read 07.12.2026: basis for the shallow-clone case of N1; whether claude.ai web sessions clone shallow
  — проверить.

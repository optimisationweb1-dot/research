# Независимая проверка третьего круга: взгляд взломщика (07.12.2026)

**Вердикт: NO-GO. Первую строку `SERVER_RUNBOOK.md` пока не менять на READY. Подписи в коде работают: все атаки с чужим ключом, поддельной подписью и подменой файла ключа останавливаются. Но правило облачного Claude (R1) не выдерживает того случая, ради которого оно оставлено, — ключа подписи, общего для всех облачных сессий Claude Code. Блокирующий пункт один (B1), исправляется только текстом.**

## Коротко для владельца

- Что исправлено и подтверждено. Атака круга 2 «взломщик пушит первым, облако вливает его коммит» (S10) теперь останавливается: сервер видит коммит без подписи облака и без вашего решения не обновляется. Я повторил её и ещё 13 новых атак на подписи. Коммит, подписанный чужим ключом, — стоп. Чужое содержимое под скопированной подписью облака — стоп. Взломщик дописал свой ключ в `cloud_signers` — стоп. Неподписанный коммит спрятан за подписанным merge — стоп. Все наборы тестов прошли под обычным пользователем (344 теста и 64 случая самопроверки guard, 0 ошибок), утечек нет.
- **B1 (блокирует).** Неизвестно, свой ли ключ подписи у ваших облачных сессий или он общий для всех пользователей Claude Code. Мои находки говорят скорее за общий: GitHub приписывает эти коммиты общему аккаунту `claude`, а самого ключа в песочнице нет. Если ключ общий, любой человек со своей сессией Claude Code и украденным доступом к GitHub подпишет свой коммит «правильным» ключом. Тогда сервер его пропустит. Остаётся только правило облачного Claude, а в нём три дыры:
  - номер версии, на которой стоит сервер, облако по умолчанию берёт из ветки отчётов, а её может переписать взломщик;
  - короткий номер можно подменить меткой;
  - «свои» коммиты облако отличает по подписи и имени автора, а у такого взломщика они такие же.
  В песочнице чужой файл дошёл до сервера по номеру, который облако выдало «честно» (T11). Исправление — правка текста в трёх-четырёх документах, точные формулировки в разделе 3.
- Для вас после исправления: когда просите у облачного Claude номер версии, пересылайте ему и полный номер, на котором сейчас сервер. Серверный Claude будет писать его в каждом сообщении об обновлении.
- Не блокирует, исправить в следующем круге: после вашего «да» на смену ключа сервер называет любой новый ключ «ключом облака» и не показывает его отпечаток (N1). Странная строка в файле ключа может закрепить не тот ключ (N2). Не описано, что делать после «разберёмся» (N5). И три мелочи для упрочнения (N3, N4, N6).
- Ничего не проверялось на настоящем сервере, GitHub, Telegram, бирже и настоящем Claude Code. Общий ли ключ — по-прежнему «проверить».

---

# Technical report (English)

Checker: `recheck3_attack`, independent, attacker lens (push access to GitHub, no access to the server; in T11 also
a Claude Code session of his own, i.e. a possibly shared signing key). Default stance NO-GO. I edited nothing of the
kit. Files written: this report, `trading/results/recheck3_attack_progress.md`, and the reproduction script
`trading/results/recheck3_attack_sig.py` (14 scenarios on the signature logic and on the R1 text).

## 0. Setup

- Kit under test: the working tree of `/home/user/research` at 11:50 UTC on top of `c7d2bca` (with the fixer's three
  uncommitted text edits in `SECRETS_POLICY.md`, `SERVER_RUNBOOK.md`, the `sync_reports.py` docstring), overlaid on a
  fresh clone and committed in scratch as `4ee28fc`
  (`/tmp/claude-0/s/914018208470/scratchpad/recheck3_attack/srv/home/research-trading`). sha256 of all
  `deploy/*` files at the start and at 12:02 UTC: identical; `inbox/*`, `headless/guard.py`, doccheck and the whales
  README equal to the scratch copy.
- Everything that runs kit code ran as `simtrader` (uid 30033) through
  `setpriv --reuid simtrader --inh-caps -all --ambient-caps -all --bounding-set -all` in a private mount namespace
  (`as-sim.sh`, same as the round-2 agents). Root only built the scratch clone, read files, made one read-only
  repository-scoped GitHub API call (commit metadata) and read the sandbox's git configuration. `stat -c %a /dev/null`
  = 666 before and after every run. No real origin, crontab or repository was touched; no commit in the real repo.
- Logs: scratchpad `recheck3_attack/log/` (`tests/final1_*`, `b1.out`, `b1signed.out`, `scan.out`, `guard.out`,
  `e2e.out`, `sig3.out`, `doccheck*.out`).

## 1. Round-2 attacks re-run (as simtrader)

| script | result | vs fixer |
|---|---|---|
| `recheck_attack_b1.py` (unsigned world, 17 lines) | DOS=4 NOTE=3 SAFE=10; **S10 SAFE** (STOP, hostile `deploy/helper.py` not in checkout); S08 SAFE, S09 SAFE | same |
| `kit_round3_fix_b1signed.py` (cloud signs, attacker does not) | **ATTACK=0** DOS=3 (S03b, S04, S07: I1 and history rewrite) NOTE=2 (S06, S06b) SAFE=12 (S12 clean update goes through) | same |
| `recheck_attack_scan.py` | 67 checks, 19 not as expected: 16 values in formats the scan does not read (documented blind spots, now with WARNING) and p16–p18 (fictional user `trader` that does not exist here) | same |
| `recheck_attack_guard.py` (fixer did not re-run it) | 26 calls, 0 not as expected | unchanged since round 2 |
| `recheck_attack_e2e.py` (fixer did not re-run it) | 7 steps, 0 failed; 14/14 leak files blocked; leak check of `server-sync`: 0 hits | unchanged |
| `kit_integrate_doccheck.py` / `--control` | 663 mentions, 0 problems / 18 of 18 | same |

So R2 (S08), R3 (S09) and the code side of R1 (S10) are closed; R4–R7 as the fixer describes (I checked R6 with
doccheck and R7 by reading D9; R4/R5 through the scan and the passing `Round3*` tests). I did not re-derive L1–L11
one by one; their tests pass in the suites.

## 2. New attacks on the signature logic (`recheck3_attack_sig.py`, as simtrader, log `sig3.out`)

Signed world as in `kit_round3_fix_b1signed.py`; the attacker pushes first, the cloud's push is rejected, it runs
`git pull --no-rebase` (a signed merge commit) and relays its new HEAD, unless said otherwise.

| # | attack | result |
|---|---|---|
| T01 | attacker commit signed by his OWN ed25519 key | **SAFE**: `REVIEW FIRST: commit <40> is not signed by the cloud key (signed by ANOTHER key SHA256:…)`, `--pull --to` exit 8 |
| T02 | the cloud's valid `gpgsig` header copied onto a commit object with a hostile tree (signature over different content) | **SAFE**: `BAD signature`, exit 8 |
| T03 | attacker commit (signed by his key) ADDS his key to `deploy/cloud_signers` and adds `deploy/helper.py` | **SAFE** on the server: judged by HEAD's file (`2 of 3 signed`), plus `REVIEW FIRST: trading/deploy/cloud_signers`, exit 8 |
| T03c | …the cloud's own R1 command from `inbox/README.md` after that merge | **NOTE**: it reads `allowedSignersFile="$PWD/trading/deploy/cloud_signers"`, the WORKING TREE, which is now the attacker's file. Every line shows `G`; only the fingerprint differs → part of B1 |
| T04 | the owner once says `--reviewed` to that key change; later attacker-key commits | **NOTE**: the REVIEW FIRST line never named the new fingerprint. Afterwards the listing says `signed by the cloud key SHA256:<attacker>` and `this update: 1 commit(s), all signed by the cloud key`, and the update goes through without a stop → N1 |
| T05 | unsigned commits on side branches (one with a harmless tip), brought in by a SIGNED octopus merge | **SAFE**: `2 of 5 signed`, the hidden commit named, exit 8 |
| T06 | local replace ref showing a cloud-signed commit in place of the attacker's (needs write access to `.git`) | **INFO/safe**: DANGER, and the row still says `[NOT signed]` (`GIT_NO_REPLACE_OBJECTS=1`) |
| T07 | `.git/info/grafts` makes the relayed merge look like a child of HEAD only (needs write access to `.git`) | **INFO**: grafts ARE honoured: `1 of 1 signed`, `PULLED`, hostile file in checkout → N4 (hardening) |
| T09 | a key type and key inside a quoted option at HEAD: `* namespaces="git",valid-after="x ssh-ed25519 <attacker> y" ssh-ed25519 <cloud>` | **LOW**: `parse_signers()` pins the ATTACKER's key; an attacker-signed commit goes through (exit 0). `verify-commit` with the same file (check 4): `No principal matched`, rc 1. Needs the line at HEAD, i.e. an approved update → N2 |
| T09b | `valid-before` in the past | NOTE: the kit drops options (always `* namespaces="git" <key>`); check 4 (file as is) fails. Only the cloud writes that file, so at most a DoS of check 4 |
| T10 | CRLF line ends in `cloud_signers` | **SAFE**: kit update exit 0; check 4 `Good "git" signature`, rc 0 |
| T11n | **shared key model**: attacker commit F signed with the cloud's own key, subject `WIP: in-progress outputs of running agents; not released`, author as the cloud's; correct last id | **ATTACK** (by construction of the model): the cloud's R1 list shows F as `G SHA256:<cloud> cloud WIP: …`, indistinguishable from the orchestrator's WIP commits; the server takes it without a stop (exit 0, `deploy/helper.py` in checkout) |
| T11s | same, and `server_reports/status/sync.md` on `server-sync` (attacker-writable) names F as the server's version | **ATTACK**: the cloud's list F..N does not even contain F (only its own merge and release, all `G`); the server takes it |
| T11u | no shared key (F unsigned), `sync.md` spoofed the same way | **SAFE**: the cloud's list is clean, but the server stops (`NOT signed`), exit 8. The server-side signature check is the only thing that caught it |

Not attackable by a pusher (analysis): `gpg.ssh.program` / `allowedSignersFile` / `safe.directory` / `includeIf`
through repository config. The clone's `.git/config` cannot be pushed, and `-c` on the command line beats every
config file. `GIT_CONFIG_PARAMETERS`/`COUNT` are dropped by `git_env()`, and `GIT_CONFIG_GLOBAL` cannot override `-c`.
A pushed `.gitattributes` needs config for drivers. `ssh-keygen` replaced on PATH: the kit trusts the operator's PATH,
like it trusts `git` (N6). A 40-hex path on github.com: no new risk. `/blob/<40 hex>/` is not shadowable (round 2),
and a commit visible through a fork network does not help someone who can push anyway. The server never takes a
commit that is not an ancestor of the fetched branch (check 3, `merge-base --is-ancestor`). History rewrite before
the last id: the server refuses (`not ahead of the current checkout`, S07). Malformed commit headers (huge dates,
broken author, unknown encoding) do not make `git log` fail (tested), so I found no way to trigger the fail-open
of N3.

## 3. B1 (HIGH, blocking): the cloud-side rule does not hold when the key is shared

The orchestrator's premise, which the kit text repeats (`inbox/README.md` section 3, `OWNER_GUIDE` 8.1, prompt rule
10): signatures raise the bar against a stolen GitHub login alone, and the cloud rule R1 is what holds if the key is
shared. T11 shows R1 as written does not hold in that case.

1. **The last id comes from attacker-writable data, or in a short form.** Section 3 says: «The last id: the newest
   `code_commit:` of a reply or `code commit:` of a report, or the commit in `server_reports/status/sync.md`». The
   whole-history fallback applies only «if it names an id you cannot confirm … or you are unsure». A fresh cloud
   session has nothing to confirm against and no reason to be unsure. T11s: `sync.md` names F, so the list is
   `F..N`, F is not in it, and the id goes out. The only id the owner ever gets from the server is 10 characters:
   D9 «Обновил до `<первые 10 знаков>…`». A plain `git fetch origin` in the cloud auto-follows a tag pushed by the
   attacker. I reproduced it as simtrader: a tag named like the 10-character last id, pointing at F. `git log <10>..N`
   then prints `warning: refname '<10>' is ambiguous.` and leaves F out.
2. **Identity cannot separate a shared-key commit.** Every cloud session commits as `Claude <noreply@anthropic.com>`.
   That is the sandbox `~/.gitconfig`; GitHub maps it to the login `claude` (repository-scoped API, commit
   `c7d2bca…`: author/committer login `claude`, verification `valid`). An attacker's own Claude Code session would
   produce exactly that identity and, if the key is shared, that signature. The text even offers the excuse «the
   commits may be your own earlier ones» for what a merge after a rejected push brings in. «Work of another cloud
   session of this project on this branch that you can explain» is the normal case here: the orchestrator commits
   WIP outputs of many agents.
3. **The check reads the key from the clone's working tree** (T03c). After a merge, that is whatever the merged
   commit put there. The reader then has to notice a different fingerprint at the end of a long line.

Evidence about the shared key (not proof, «проверить»): the sandbox's public key file
`/home/claude/.ssh/commit_signing_key.pub` is empty. Signing goes through `gpg.ssh.program=/tmp/code-sign`, a link to
the environment manager binary, so the private key is not in the session. GitHub verifies these commits against the
generic account `claude` that owns `noreply@anthropic.com`. User bug reports describe the same set-up («an address no
user's GitHub account can claim, so verification needs a platform-level answer») [форум — анекдот, claudeissues.com,
via web search 07.12.2026, pages themselves not reachable from this session]. The `users/claude/ssh_signing_keys` API
is refused here (sessions are bound to their repositories).

**Fix (text only). Exact replacement** in `trading/deploy/inbox/README.md`, section 3: replace the bullet that starts
«- Before you give the owner ANY commit id» and ends «…this check comes after it and before any id.» with:

```
- Before you give the owner ANY commit id, account for every commit it brings. An id pins a commit AND its whole
  history: whatever is in that history runs on the server under your id.
  1. The last id (the version the server runs now) comes ONLY from the owner's chat: the full 40-character id the
     server Claude tells him («Сервер сейчас на версии `<полный номер>`»), or an id you gave him yourself in this
     chat. Never take it from `server-sync` (anybody with push access writes there; at most a hint) and never use a
     shorter id (a tag that `git fetch` brings along can carry that name and hide commits from the list). If you have
     no such id, list the WHOLE history of the new id (leave out `<last id>..`).
  2. From the top of your clone, with the key written HERE, not the clone's `trading/deploy/cloud_signers` (a merged
     commit can change that file):

     printf '* namespaces="git" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKy87HxSEheG8vEPhSs9u2KZCtVErAQfpmprtUJCZ2w7\n' > /tmp/cloud_signers.pinned
     git -c gpg.ssh.program=ssh-keygen -c gpg.ssh.allowedSignersFile=/tmp/cloud_signers.pinned \
       log --format='%H %G? %GK %an %ad %s' <last id>..<new id>
     git -c gpg.ssh.program=ssh-keygen -c gpg.ssh.allowedSignersFile=/tmp/cloud_signers.pinned \
       log --format='%H %G? %GK' <last id>..<new id> | grep -v ' G SHA256:32dP45eSMmVSt/G/CGvcxl/P+MO3Nwj9xeTh/GSA2wc$'

     The second command must print NOTHING: every line it prints is a commit not signed by the pinned key.
  3. A valid signature does not show who made a commit: the key may be shared by all Claude Code cloud sessions
     (проверить), and every cloud session commits as `Claude <noreply@anthropic.com>`. So every listed commit you did
     not make in THIS session, above all every commit that came in with `git fetch` / `pull` / `merge` after a
     rejected push, is foreign until you have read its full diff (`git show <id>`) and matched each change to work of
     this project you can name (a task, a report, the orchestrator's WIP commit of a named agent). A change you cannot
     match in anything the server runs or loads (`trading/deploy/`, `trading/live/`, `trading/tools/`, whatever
     `deploy/jobs.conf` starts, any `.claude`, `CLAUDE.md`, `AGENTS.md`, `.mcp.json`, `.gitmodules`,
     `cloud_signers`) makes the commit foreign.
  4. If any commit is foreign, or the second command printed a line: give NO id. Tell the owner in Russian, exactly:
     «В ветку кода кто-то добавил коммиты не от меня. Сервер не обновляйте, пока мы не разберёмся.», and wait for his
     decision. Fetching and merging the remote branch after a rejected push is allowed (normal git work); it never
     makes what it brought your own.
```

Plus, in the same change:
- `SERVER_RUNBOOK.md` D9, update message. Start it with «Сервер сейчас на версии `<полный номер HEAD, 40 знаков>`.»
  and ask the owner to forward both: «спросите у него в чате: „сервер на версии `<номер>`; до какой версии обновить?“».
  After the update: «Обновил до `<полный номер>`…» instead of «`<первые 10 знаков>…`». The same in prompt section 8
  if it quotes these messages.
- `SERVER_PROMPT.md` rule 10, after «…since the version this server runs»: «(the full id you tell the owner in every
  update message, D9; never a shorter one)».
- `OWNER_GUIDE.md` section 1, the bullet about the cloud's check: «Спрашивая облачного Claude о новой версии,
  пересылайте ему и полный номер, на котором сейчас сервер (его пишет серверный Claude).»
- Recommended code (non-blocking): `mode_pull()` prints `the code checkout is at <full HEAD id>` on every
  `--pull` (today only `head[:10]`, and only when up to date). Doccheck rule: the D9 message must contain «Сервер
  сейчас на версии» and no «первые 10 знаков».
- Outside the kit (orchestrator): repeat point 3 in this repository's own instructions (`CLAUDE.md`/`STATUS.md`).
  The orchestrator is the session that merges and pushes.

Consistency with the cloud's standing instruction to integrate remote commits after a rejected push: the current
text is consistent (merge allowed, check afterwards), but its «the commits may be your own earlier ones» gives a reason
to accept them. The replacement keeps the merge allowed and makes what it brought foreign by default. If the key turns
out to be per-account (Anthropic documentation or a fingerprint comparison with another account's cloud commits),
B1's points 2–3 drop to MEDIUM, but point 1 (short or spoofed last id) still weakens the rule, and the server-side
check alone carries the load.

## 4. Non-blocking items (ranked)

| # | sev | finding | proposed fix |
|---|---|---|---|
| N1 | MEDIUM | The REVIEW FIRST line for a `cloud_signers` change names no key. After `--reviewed`, any pinned key is called «the cloud key» (T04), so the listing claims «all signed by the cloud key» for an attacker key | In `pull_to()` (and the listing), when `cloud_signers` is in the range: `old = [k[2] for k in parse_signers(g.out("cat-file","blob","HEAD:"+pf))]`, `new = [k[2] for k in parse_signers(g.out("cat-file","blob","%s:%s" % (full, pf)))]`; `say("REVIEW FIRST: deploy/cloud_signers at this id pins %s (now %s); ADDED %s; REMOVED %s. Compare with the fingerprint in the prompt, rule 10." % ...)`. Word the status `signed by a pinned key SHA256:…` and add `(the prompt's key)` only when the fingerprint is `SHA256:32dP45…` |
| N2 | LOW | `parse_signers()` takes the first key-type token anywhere on the line, also inside a quoted option (T09: the attacker key is pinned; ssh-keygen reads the line differently) | Accept only `^\S+(\s+namespaces="git")?\s+(<types>)\s+([A-Za-z0-9+/]+=*)(\s+\S.*)?$`; any other non-comment line → the whole file counts as «no pinned key» (fail closed). Add a test with T09's line |
| N3 | LOW (hardening) | `commit_signatures()` builds the commit list from a first `git log` and ignores its exit code. If that call fails, the list is empty and the update counts as «0 commit(s), all signed» (fail-open). I found no way for a pusher to make it fail (malformed headers tested) | `if rc != 0 or str(len(commits)) != g.out("rev-list","--count",rng): sig.cannot = "git failed"` with a hint «tell the owner», and a test with a fake `git` that fails only on `log` |
| N4 | INFO | `.git/info/grafts` is honoured (T07). Needs write access to `.git`, outside the pusher model | `git_env()`: `env["GIT_GRAFT_FILE"] = os.devnull` (verified: with it `rev-list --count` ignores the graft file), and `danger_refs()` reports an existing `info/grafts` or `shallow` file |
| N5 | LOW (ops) | Nothing says what happens after «разберёмся». Every later id contains the foreign commit, so updates stop for good (DoS), and an improvised fix (revert) does not remove it from the range | `inbox/README.md` section 3, new bullet: «Recovery (only on the owner's decision): he changes his GitHub password and tokens first. Then `git checkout -B <branch> <last id the server runs>`, re-apply only your own reviewed commits (`git cherry-pick`), `git push --force-with-lease`, and give the new id after the check above. The server takes it with `--pull --to` because it descends from its HEAD.» |
| N6 | INFO | `ssh-keygen` is found with `shutil.which` on the operator's PATH (an empty PATH entry gives a path relative to `trading/`). This is the same trust as for `git` itself; a pusher cannot place a file there without an approved update | Optional: require `os.path.isabs(keygen)` and refuse a path inside the repository |

Round-2 info items unchanged: I1 (refs named like the id → DoS), I2 (attacker text in subjects and file names
reaches the operator, now with `[NOT signed]` next to it, which helps).

## 5. Do the docs promise more than the code does?

- `inbox/README.md` «The server checks the same signatures again … and stops on any other»: true (T01–T05).
- Prompt rule 10 «it gives the owner an id only after it has listed every commit since the version this server
  runs»: not true as written, because the procedure takes that version from attacker-writable data (B1.1).
- `OWNER_GUIDE` 8.1 «Номер защищает, только пока облачный Claude не принял в ветку чужие коммиты»: honest. The
  guarantee that the cloud notices foreign commits is what B1 repairs.
- `AUTO_PULL` text (runbook ~491): honest, including «a commit signed with that key by somebody else would go
  through».
- `cloud_signers` comment and runbook check 4: accurate. Check 4 compares with the prompt's fingerprint, and the
  prompt comes from `/blob/<owner's id>/`.
- «Require signed commits» in OWNER_GUIDE: described as the owner's option, with «от общего ключа не защищает» and
  «проверить». Accurate.

## 6. Tests (as simtrader, 11:51–12:05 UTC, `/dev/null` 666 before and after every run)

| suite | result |
|---|---|
| `python3 deploy/test_tick.py` | 61 OK |
| `python3 deploy/test_sync.py` | 104 OK (no skips: signing tests ran) |
| `python3 deploy/test_journal_audit.py` | 52 OK, 1 skipped |
| `python3 deploy/test_zhao_fetch.py` | 69 OK |
| `python3 deploy/test_endpoint_check.py` | 5 OK |
| `python3 deploy/headless/guard.py --self-test` | 18 allow, 46 deny, 0 failures |
| `python3 deploy/test_guard.py` | 53 OK, 1 skipped (root-only) |
| `python3 deploy/tick.py --check-config` | OK, 11 jobs |
| `bash -n install.sh / inbox_agent.sh` | OK |
| doccheck / `--control` | 663 mentions, 0 problems / 18 of 18 |
| round-2 scripts | section 1 |
| `results/recheck3_attack_sig.py` | ATTACK=2 (T11s, T11n: shared-key model, B1) INFO=2 LOW=1 NOTE=3 SAFE=6 |

The fixer's claims are confirmed: suites (344 unittest tests, 64 guard cases), S10 SAFE, signed world ATTACK=0,
scan 19/67, doccheck 0 problems and 18/18. The fixer did not re-run `recheck_attack_guard.py` and `recheck_attack_e2e.py`;
both pass here.

## 7. What could not be checked

- **Whether the signing key is shared by all Claude Code cloud sessions** (проверить). Evidence in section 3 points
  that way, but it is not proof. How to settle it: compare the `%GK` fingerprint of a cloud-session commit from a
  DIFFERENT claude.ai account (for example any public repository with a `claude/<name>` branch made on the web) with
  `SHA256:32dP45…`, or get Anthropic's documentation.
- Whether a real cloud session follows R1 (it is text, not code); how a real cloud session reacts to a rejected push.
- A real server, GitHub (including «Require signed commits»), Telegram, exchanges, Claude Code level 2 and Remote
  Control. Also git older than 2.34, OpenSSH older than 8.2, Python 3.8/3.9, GPG/x509-signed commits.
- L1–L11 one by one: I relied on their passing tests and did not re-derive them.

## Sources

- Local, 07.12.2026: `trading/results/kit_round3_fix.md`, `recheck_attack.md`, `recheck_operator.md`,
  `kit_round2_fix.md`; the kit at scratch `4ee28fc`; logs in the scratchpad `recheck3_attack/log/`.
- Sandbox git configuration (`~/.gitconfig`: `user.name=Claude`, `user.email=noreply@anthropic.com`,
  `gpg.ssh.program=/tmp/code-sign`, `user.signingkey=/home/claude/.ssh/commit_signing_key.pub`, empty file), read
  07.12.2026.
- [provider docs / API] GitHub REST `repos/optimisationweb1-dot/research/commits/<HEAD>` (repository-scoped,
  read-only): author/committer login `claude`, `verification.verified=true`, `reason=valid`, read 07.12.2026.
- [форум — анекдот] claudeissues.com, issues 83257, 83609, 78787 (empty signing public key in cloud sandboxes;
  «noreply@anthropic.com … no user's GitHub account can claim»), seen as web-search snippets 07.12.2026; the pages
  are not reachable from this session (host not allowed), dates of the issues not checked.
- git 2.43.0, OpenSSH `ssh-keygen` of the sandbox, Python 3.11.

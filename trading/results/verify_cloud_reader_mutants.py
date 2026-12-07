# Mutation check of the defences added by review verify_cloud_reader (2026-12-07). Run from anywhere:
#   python3 trading/results/verify_cloud_reader_mutants.py [name ...]
# Writes each mutant to the scratch folder below and runs its targeted test of test_server_reports_adv.py.
import os, subprocess, sys
SRC = "/home/user/research/trading/tools/server_reports.py"
ADV = "/home/user/research/trading/tools/test_server_reports_adv.py"
OUT = "/tmp/claude-0/s/914018208470/scratchpad/exp/mutants"
os.makedirs(OUT, exist_ok=True)
src = open(SRC, encoding="utf-8").read()
A = "Adversarial."
M = [
 ("osc-per-line", [(r'\x1b\][^\x07\x1b\n]*', r'\x1b\][^\x07\x1b]*')], "test_unterminated_osc_does_not_hide_the_rest_of_a_file"),
 ("cr-lines+belt", [('.replace("\\r\\n", "\\n").replace("\\r", "\\n")\n    return t.split', '.replace("\\r\\n", "\\n")\n    return t.split'),
                    ('i in redact or (e.withheld and bool(find_secrets(normalize(line))))', 'i in redact')], "test_lone_carriage_returns_cannot_shift_the_redacted_lines"),
 ("line_of-count", [("        return bisect.bisect_left(ends, off) + 1\n", "        return norm.count(\"\\n\", 0, off) + 1\n")], "test_pathological_text_is_scanned_in_bounded_time"),
 ("folder_of-raw", [('return clean_line(parts[1], 80) + "/" if', 'return parts[1] + "/" if')], "test_folder_names_never_reach_the_terminal_raw"),
 ("shell_arg-off", [('    return path if SHELL_SAFE_RE.match(path or "") and ".." not in path.split("/") else ""', '    return path')], "test_reply_file_name_cannot_smuggle_a_shell_command"),
 ("refused-name-banner", [('            f.add("integrity", code, e.shown, detail + " (refused: not read, not printed, not exported)",\n                  banner=name_order)',
                           '            f.add("integrity", code, e.shown, detail + " (refused: not read, not printed, not exported)")'),
                          ('        name_order = name_flags(ctx, e.path, e.shown)          # every name, refused ones too: they are printed\n',
                           '        name_order = (not e.refused) and name_flags(ctx, e.path, e.shown)\n')], "test_orders_in_names_of_refused_files_raise_the_banner_and_stay_out_of_the_digest"),
 ("kept-banner", [('"banner": k.get("banner") is True,', '"banner": False,')], "test_orders_in_names_of_refused_files_raise_the_banner_and_stay_out_of_the_digest"),
 ("author-scan", [('                who_order = bool(r["inj"] or r["soft"] or r["ctl"])\n                if r["inj"]', '                who_order = False\n                if False and r["inj"]')], "test_orders_in_the_author_field_raise_the_banner"),
 ("disambiguate", [('            rc, out, _, _ = self.run("rev-parse", "--disambiguate=" + rev, cap=1024 * 1024)\n            cands = [x for x in out.decode("ascii", "replace").split() if HEX_ID_RE.match(x)][:50] if rc == 0 else []',
                    '            cands = [self.out("rev-parse", "--verify", "-q", rev + "^{commit}")]')], "test_short_id_is_not_resolved_through_a_tag_with_a_hex_name"),
 ("remote-branch", [('    if any(r.startswith("refs/remotes/") and r != REF for r in refs):\n        return "remote-branch", full', '    if any(r.startswith("refs/remotes/") and r != REF for r in refs):\n        return "code", full')], "test_commit_only_on_a_pushed_side_branch_is_not_a_code_commit"),
 ("digest-id", [('                said.append("код на сервере: версия из истории HEAD%s" % (', '                said.append("код на сервере: версия " + sn["code_commit"] + "%s" % (')], "test_digest_never_hands_the_owner_a_commit_id_from_a_report"),
 ("kept-trim", [('    if len(kept) > KEPT_MAX:\n', '    del kept[:-KEPT_MAX]\n    if False:\n')], "test_kept_secret_alert_survives_a_flood_of_integrity_alerts"),
 ("state-reset", [('        if self.state_problem:                   # kept in the new state until a look has reported it\n', '        if False:\n')], "test_state_file_survives_hostile_branch_content"),
 ("refmap", [('"--refmap=", "--no-prune", "--no-prune-tags"]', '"--no-prune"]'), ('{"--no-tags", "--refmap=", "--no-prune"}', '{"--no-tags"}')], "test_fetch_never_touches_local_refs_whatever_the_remote_config"),
 ("sched-failed", [('            if sn["scheduler_failed"]:\n                f.add("server"', '            if False:\n                f.add("server"')], "test_failing_scheduler_status_on_the_server_is_a_server_problem"),
 ("stale-tick", [('if gen is None or sch["age_hours"] > SILENT_HOURS or (lag is not None and lag > STATUS_LAG_HOURS):', 'if False:')], "test_stale_scheduler_status_is_a_server_problem"),
 ("oversize-hist", [('                elif why.startswith("larger than"):', '                elif False:')], "test_oversized_blob_in_history_is_not_streamed_every_look"),
 ("fsck-markers", [('"possible repository corruption", ', '')], "test_tree_entry_of_the_wrong_object_type_is_integrity_not_network"),
 ("fsck-all-new", [(''',
                "possible repository corruption", "but is not a blob", "is a tree, not a", "is a blob, not a",
                "is a commit, not a", "did not send all necessary objects", "missing blob", "missing tree")''', ")")], "test_tree_entry_of_the_wrong_object_type_is_integrity_not_network"),
 ("line_of-count+nocap", [("        return bisect.bisect_left(ends, off) + 1\n", "        return norm.count(\"\\n\", 0, off) + 1\n"),
                          ("MAX_MATCHES_PER_RULE = 2000 ", "MAX_MATCHES_PER_RULE = 2000000 "), ("MAX_SECRET_SPANS = 5000", "MAX_SECRET_SPANS = 5000000")], "test_pathological_text_is_scanned_in_bounded_time"),
 ("nfkc-cap", [('        if len(folded) <= 2 * len(t) + 4096:\n            t = folded', '        t = folded')], "test_text_that_expands_under_nfkc_is_scanned_quickly_and_flagged"),
 ("latest-atomic", [('        os.replace(tmp_latest, os.path.join(root, "LATEST"))', '        os.unlink(tmp_latest)\n        open(os.path.join(root, "LATEST"), "w").write(commit[:12])')], "test_export_replaces_a_planted_latest_link_instead_of_writing_through_it"),
 ("digest-names", [('    if DIGEST_NAME_RE.match(name) and not reads_like_order(name):\n        return prefix + name + suffix\n    return HIDDEN_NAME_RU', '    return s')], "test_digest_carries_no_free_report_text"),
 ("underscore-view", [('views = {"inj": (flat, flat.replace("_", " ")), "soft": (flat,)}', 'views = {"inj": (flat,), "soft": (flat,)}')], "test_orders_joined_by_underscores_or_slashes_are_caught"),
]
only = sys.argv[1:]
res = []
for name, subs, test in M:
    if only and name not in only:
        continue
    s = src
    ok = True
    for old, new in subs:
        if s.count(old) != 1:
            print("MUTATION DID NOT APPLY", name, s.count(old), repr(old[:60])); ok = False; break
        s = s.replace(old, new)
    if not ok:
        res.append((name, "not applied")); continue
    path = os.path.join(OUT, name + ".py")
    open(path, "w", encoding="utf-8").write(s)
    env = dict(os.environ, SERVER_REPORTS_TOOL_UNDER_TEST=path)
    try:
        p = subprocess.run([sys.executable, ADV, A + test], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
        out = p.stdout.decode("utf-8", "replace")
        verdict = "CAUGHT" if p.returncode != 0 else "SURVIVED"
    except subprocess.TimeoutExpired:
        verdict = "CAUGHT (timeout)"
    print(name, verdict, flush=True)
    res.append((name, verdict))
print(sum(1 for _, v in res if v.startswith("CAUGHT")), "of", len(res), "caught")

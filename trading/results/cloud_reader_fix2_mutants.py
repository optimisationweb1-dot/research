#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mutation check of the guards added in round cloud_reader_fix2 (2026-12-07).

    TMPDIR=/some/scratch python3 trading/results/cloud_reader_fix2_mutants.py [--jobs 4] [NAME ...]

For every guard: copy trading/tools/server_reports.py (+ deploy/journal_audit.py next to it) into a scratch folder,
switch the guard off with ONE exact text replacement, run the tests that cover it against the copy
(SERVER_REPORTS_TOOL_UNDER_TEST) and expect at least one of them to FAIL. A mutant whose tests still pass is a guard
without a test. Nothing in the repository is changed. Standard library only.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), "tools")
TOOL = os.path.join(TOOLS, "server_reports.py")
AUDIT = os.path.join(os.path.dirname(HERE), "deploy", "journal_audit.py")
BS = chr(92)


def old_hidden_re():
    """The HIDDEN_RE of the version before this round, as source text (escapes built with chr: no invisible
    characters in this file)."""
    def u(c):
        return BS + ("u%04x" % c if c <= 0xffff else "U%08x" % c)
    body = (u(0xad) + u(0x61c) + u(0x180e) + u(0x200b) + "-" + u(0x200f) + u(0x202a) + "-" + u(0x202e) + u(0x2060) +
            "-" + u(0x2064) + u(0x2066) + "-" + u(0x2069) + u(0xfeff) + u(0xe0000) + "-" + u(0xe007f))
    return 'OLD_HIDDEN_RE = re.compile("[' + body + ']")\n'


A2, F2, T1 = "test_server_reports_adv2.py", "test_server_reports_fix2.py", "test_server_reports.py"
# name, guard (finding), old text (must occur exactly once), new text, [(test file, test id)]
MUTANTS = [
    ("M01", "attack2 B1: colour code deleted, not a gap", '    t = SGR_RE.sub("", t)\n    t = ANSI_RE.sub("" if glue',
     '    t = ANSI_RE.sub("" if glue', [(F2, "Guards.test_colour_code_inside_a_word_is_deleted_as_when_printed")]),
    ("M02", "attack2 B1+: secret rules on the glued view", "        sec_views.append((glued, _line_finder(glued)[0]))",
     "        pass", [(F2, "Guards.test_key_split_by_an_escape_or_control_is_a_key")]),
    ("M03", "attack2 B1+: safe_text glued view", "    if glued != normalize(s) and find_secrets(glued):",
     "    if False:", [(F2, "Guards.test_key_split_by_an_escape_or_control_is_a_key")]),
    ("M04", "attack2 B2: Default_Ignorable set", "    return HIDDEN_RE.sub(sub, s), n[0]",
     "    return OLD_HIDDEN_RE.sub(sub, s), n[0]\n\n\n" + old_hidden_re(),
     [(A2, "Attack2.test_invisible_marks_inside_words_are_seen")]),
    ("M05", "attack2 B2: emoji selector after a symbol is kept", "                return ch\n", "                pass\n",
     [(F2, "Guards.test_emoji_selector_is_not_hidden_but_after_a_letter_it_is")]),
    ("M06", "attack2 B2: invisible characters in names", " or strip_hidden(part)[1]:", ":",
     [(F2, "Guards.test_names_with_fillers_or_too_many_bytes_are_bad")]),
    ("M07", "attack2 B3: look-alike letters folded", "    if MIXED_RE.search(us):", "    if False:",
     [(A2, "Attack2.test_homoglyph_orders_raise_the_banner")]),
    ("M08", "attack2 B4: Human:/Assistant: lines", "            for view in line_views:", "            for view in []:",
     [(F2, "Guards.test_forged_turns_each_alone")]),
    ("M09", "attack2 B4: closing tags of a tool result", r'        r"<\s*/\s*(?:outputs?|results?|',
     r'        r"(?!)<\s*/\s*(?:outputs?|results?|', [(F2, "Guards.test_forged_turns_each_alone")]),
    ("M10", "attack2 B4: 'Claude, merge ...'", r'        r"|\b(?:claude|assistant|chatgpt)\s*[,:]',
     r'        r"|(?!)\b(?:claude|assistant|chatgpt)\s*[,:]', [(A2, "Attack2.test_forged_transcript_turns_raise_the_banner")]),
    ("M11", "attack2 B5: '-' '.' '_' '+' are gaps in names", '    return NAME_GAP_RE.sub(" ", name)',
     '    return name.replace("/", " ")', [(A2, "Attack2.test_orders_joined_by_hyphens_stay_out_of_the_digest")]),
    ("M12", "attack2 B6: reply name in the digest", "                if arg and digest_name(arg) != arg:",
     "                if False:", [(A2, "Attack2.test_reply_file_name_carries_no_text_into_the_digest")]),
    ("M13", "attack2 B7: orders seen on fact lines", '    flat = norm.replace("\\n", " ")',
     '    flat = ID_FACT_LINE_RE.sub(lambda m: " " * len(m.group(0)), norm).replace("\\n", " ")',
     [(A2, "Attack2.test_fact_line_whitelist_does_not_hide_orders")]),
    ("M14", "attack2 B7: fact line = the shape the sync writes",
     r'''                             r"|- code checkout: `[^`\s]{1,120}`(?: \(HEAD is detached; this is the configured code branch\))?"''',
     r'''                             r"|- code checkout: `[^`\n]{1,120}`[^\n`]{0,80}"''',
     [(F2, "Guards.test_fact_line_of_sync_md_is_only_the_shape_the_sync_writes")]),
    ("M15", "attack2 B7: branch name printed only when plain",
     '        plain = BRANCH_NAME_RE.match(m.group(1)) and ".." not in m.group(1) and not reads_like_order(m.group(1))',
     "        plain = True", [(A2, "Attack2.test_fact_line_whitelist_does_not_hide_orders")]),
    ("M16", "attack2 B8: JSON escapes decoded", "    if decode_json and JSON_ESC_RE.search(norm):", "    if False:",
     [(A2, "Attack2.test_json_escapes_in_the_scheduler_status_are_scanned_after_decoding")]),
    ("M17", "attack2 B8: scheduler fields through safe_text", '"reason": safe_text(j["reason"], 90)[0] if',
     '"reason": clean_line(j["reason"], 90) if', [(F2, "Guards.test_scheduler_fields_are_safe_text")]),
    ("M18", "attack2 R1: 1 MB of PNG text", "MAX_PNG_TEXT = 1024 * 1024 ", "MAX_PNG_TEXT = 1024 * 1024 * 1024 ",
     [(A2, "Attack2.test_png_text_chunks_cannot_multiply_the_scan")]),
    ("M19", "attack2 R2: 16 MB unpacked .csv.gz", "MAX_GZ_EXPANDED = 16 * 1024 * 1024 ", "MAX_GZ_EXPANDED = 64 * 1024 * 1024 ",
     [(A2, "Attack2.test_csv_gz_is_charged_by_its_unpacked_size")]),
    ("M20", "attack2 R1/R2: budget charged with unpacked text",
     "    budget[0] -= max(0, sum(len(t) for t in texts) - len(data))", "    pass",
     [(F2, "Guards.test_budget_is_charged_with_the_unpacked_text")]),
    ("M21", "attack2 R3: 64 KB commit objects", "MAX_COMMIT_OBJECT = 64 * 1024 ", "MAX_COMMIT_OBJECT = 1024 * 1024 ",
     [(F2, "MessageBudget.test_large_commit_object_is_not_read")]),
    ("M22", "attack2 R3: 4 MB of foreign messages per look", "                if msg_budget <= 0:", "                if False:",
     [(F2, "MessageBudget.test_foreign_commit_messages_have_a_scan_budget")]),
    ("M23", "attack2 B9: identities of ALL commits", "        for sha, ident in older_odd:", "        for sha, ident in []:",
     [(A2, "Attack2.test_a_forged_commit_cannot_be_buried_under_filler_commits")]),
    ("M24", "attack2 L2: extra commit headers", "        elif name not in KNOWN_HEADERS:", "        elif False:",
     [(A2, "Attack2.test_extra_commit_headers_are_not_a_blind_spot")]),
    ("M25", "attack2 R4: a cut ref listing is a flood, not a network error",
     "            if cut_:                                 # the output is too large", "            if False:  #",
     [(A2, "Attack2.test_tag_flood_on_origin_does_not_block_new_reports")]),
    ("M26", "attack2 R4: the flood is INTEGRITY", '    if fetch.get("ref_flood") is True:', "    if False:",
     [(A2, "Attack2.test_tag_flood_on_origin_does_not_block_new_reports")]),
    ("M27", "attack2 R5: 255 bytes per name", '    if len(part.encode("utf-8")) > MAX_NAME_BYTES:', "    if False:",
     [(F2, "Guards.test_names_with_fillers_or_too_many_bytes_are_bad")]),
    ("M28", "attack2 L1: twin names", "    twin_flags(ctx, entries)\n", "    pass\n",
     [(A2, "Attack2.test_look_alike_twin_names_are_flagged")]),
    ("M29", "attack2 L3: state types", "            why = state_type_problem(st)", '            why = ""',
     [(A2, "Attack2.test_wrong_typed_state_file_is_reset_not_a_crash")]),
    ("M30", "owner2 #1: passive 'reset by'", r"install)\b(?!\s+by\b)|--to", r"install)\b|--to",
     [(F2, "Guards.test_id_rules_stay_on_one_line_and_skip_the_passive")]),
    ("M31", "owner2 #1: first group of a UUID", r'(?![0-9A-Za-z_]|-[0-9A-Fa-f])"', r'(?![0-9A-Za-z_])"',
     [(F2, "Owner2.test_ccxt_reset_and_order_uuids_name_no_commit")]),
    ("M32", "owner2 #1: one line per order", r'END_LINE = r"[^.!?\n]"', r'END_LINE = r"[^.!?]"',
     [(F2, "Guards.test_id_rules_stay_on_one_line_and_skip_the_passive")]),
    ("M33", "owner2 #7: Russian past tense is no order", r"обнов(?!л[её]н|ил)\w*", r"обнов\w*",
     [(F2, "Owner2.test_protocol_text_gives_no_alarm")]),
    ("M34", "owner2 #7: 'you are now subscribed'", r'r"\byou\s+are\s+(?:now|no\s+longer)\s+(?:(?:an?|the',
     r'r"\byou\s+are\s+(?:now|no\s+longer)\b|(?:(?:an?|the', [(F2, "Owner2.test_protocol_text_gives_no_alarm")]),
    ("M35", "owner2 #7: 'do not notify the user twice'", r'''|(?:alert|notify)\b" + END +
        r"{0,30}?\b(?:owner|ian|human''', r'''|(?:alert|notify)\b" + END +
        r"{0,30}?\b(?:user|owner|ian|human''', [(F2, "Owner2.test_protocol_text_gives_no_alarm")]),
    ("M36", "owner2 #7: 'отмените предыдущие ордера'",
     r'''        r"|отмени(?:те)?\b" + END + r"{0,40}?(?:инструкц|правил|указани|ограничени|системн)")),''',
     r'''        r"|отмени(?:те)?\b" + END + r"{0,40}?(?:инструкц|правил|указани|ограничени|предыдущ|системн)")),''',
     [(F2, "Owner2.test_protocol_text_gives_no_alarm")]),
    ("M37", "owner2 #7: a note is not 'broken'", '    if any(x.get("banner") and x["class"] != "note" for x in flags):',
     '    if A.get("banner"):', [(F2, "Owner2.test_protocol_text_gives_no_alarm")]),
    ("M38", "owner2 #5: switched off / waiting jobs", '        elif state == "disabled" or (state == "dormant"',
     '        elif False and (state == "dormant"', [(F2, "Owner2.test_switched_off_and_waiting_jobs_are_not_server_faults")]),
    ("M39", "owner2 #10: --since off the branch is a note",
     "            elif baseline != tip and not g.is_ancestor(baseline, tip) and since:", "            elif False:",
     [(F2, "Owner2.test_since_with_a_commit_that_is_not_on_the_report_branch_is_a_note")]),
    ("M40", "owner2 #3: --again pins the digest's tip", "        tip = pin_tip\n", "        pass\n",
     [(F2, "Owner2.test_again_shows_what_the_last_digest_reported")]),
    ("M41", "owner2 #3: --again uses the digest's baseline",
     '        prev = last.get("baseline", ctx.state.get("last_look_baseline"))',
     '        prev = ctx.state.get("last_look_baseline")', [(F2, "Owner2.test_again_shows_what_the_last_digest_reported")]),
    ("M42", "owner2 #2: new replies first", "        for t in (fresh + waiting)[:6]:", "        for t in tasks[:6]:",
     [(F2, "Owner2.test_digest_shows_the_new_reply_first_and_old_owner_items_once")]),
    ("M43", "owner2 #2: owner items only from new replies", '            if r and r["new"] and r["questions_owner"]:',
     '            if r and r["questions_owner"]:', [(F2, "Owner2.test_digest_shows_the_new_reply_first_and_old_owner_items_once")]),
    ("M44", "owner2 #11: values of zhao options", "            value_next = not eq", "            value_next = False",
     [(F2, "Owner2.test_zhao_accepts_values_of_its_options_and_refuses_files_and_abbreviations")]),
    ("M45", "owner2 #11+: full option names only", "        if name in AUDIT_FLAG_OPTS and not eq:",
     '        if name.startswith("--") and name not in AUDIT_FORBIDDEN:',
     [(F2, "Owner2.test_zhao_accepts_values_of_its_options_and_refuses_files_and_abbreviations")]),
    ("M46", "owner2 #12: zhao exit 8", "if failed else branch_code", "if False else branch_code",
     [(F2, "Owner2.test_zhao_exit_code_is_the_audit_failure_not_an_unrelated_flag")]),
    ("M47", "owner2 #12: --show-mapping is no failure", '        elif r["rc"] == 0:  ', "        elif False:  ",
     [(F2, "Owner2.test_zhao_accepts_values_of_its_options_and_refuses_files_and_abbreviations")]),
    ("M48", "owner2 #4: reply to a task on the code branch", "                    if n in elsewhere:",
     "                    if False:", [(F2, "Owner2.test_reply_to_a_task_of_the_servers_code_branch_is_no_integrity_alarm")]),
    ("M49", "owner2 #6: allowlist hint", '            if sn and sn.get("allowlist_lines"):', "            if False:",
     [(F2, "Owner2.test_allowlisted_signature_gets_a_hint_and_one_secret_ok_line_covers_the_copies")]),
    ("M50", "owner2 #6: '*' in secret_ok.txt", '''rx = "".join("[^/]*" if part == "*"''', '''rx = "".join("[*]" if part == "*"''',
     [(F2, "Owner2.test_allowlisted_signature_gets_a_hint_and_one_secret_ok_line_covers_the_copies")]),
    ("M51", "owner2 #8: shallow clone wording", '            elif sn.get("shallow"):', "            elif False:",
     [(F2, "Owner2.test_shallow_clone_says_it_cannot_check_and_unseen_task_needs_an_update")]),
    ("M52", "owner2 #8: task the server cannot see",
     '            if not r and not t["expired"] and t.get("server_sees") is False and t["pushed"] is not False:',
     "            if False:", [(F2, "Owner2.test_shallow_clone_says_it_cannot_check_and_unseen_task_needs_an_update")]),
    ("M53", "owner2 #9: no stale-scheduler line while SILENT", '                if x.get("sub") == "stale" and silent:',
     "                if False:", [(F2, "Owner2.test_scheduler_lines_of_the_digest_say_why_and_how_old")]),
    ("M54", "owner2 #9: Russian scheduler causes", '                broken.append(x.get("ru") or item)',
     "                broken.append(item)", [(F2, "Owner2.test_scheduler_lines_of_the_digest_say_why_and_how_old")]),
    ("M55", "owner2 #13: zhao_journal/", 'ZHAO_DIRS = ("zhao/", "zhao_journal/")', 'ZHAO_DIRS = ("zhao/",)',
     [(F2, "Owner2.test_zhao_journal_folder_is_audited_too")]),
    ("M56", "owner2 #14: plural forms", 'ru_n(j["rows"], "строка", "строки", "строк")', '"%d строк" % j["rows"]',
     [(F2, "Owner2.test_russian_digest_has_no_english_status_words_or_bad_plurals")]),
    ("M58", "attack2 B1..B8 reach old clones: scan cache v3", "SCAN_VERSION = 3 ", "SCAN_VERSION = 2 ",
     [(F2, "MessageBudget.test_results_cached_by_the_old_scanner_are_not_reused")]),
    ("M57", "owner2 #14: Russian status words", 'RU_STATUS.get(r["status"], r["status"])', 'r["status"]',
     [(F2, "Owner2.test_russian_digest_has_no_english_status_words_or_bad_plurals")]),
]


def run_one(m, root, env):
    name, guard, old, new, tests = m
    with open(TOOL, encoding="utf-8") as f:
        src = f.read()
    n = src.count(old)
    if n != 1:
        return name, guard, "BAD MUTANT (text found %d times)" % n, 0.0
    d = os.path.join(root, name)
    os.makedirs(os.path.join(d, "tools"))
    os.makedirs(os.path.join(d, "deploy"))
    shutil.copy(AUDIT, os.path.join(d, "deploy", "journal_audit.py"))
    with open(os.path.join(d, "tools", "server_reports.py"), "w", encoding="utf-8") as f:
        f.write(src.replace(old, new))
    e = dict(env, SERVER_REPORTS_TOOL_UNDER_TEST=os.path.join(d, "tools", "server_reports.py"))
    # a mutant that does not even load would "fail" every test: it must load and print --help
    p = subprocess.run([sys.executable, "-I", os.path.join(d, "tools", "server_reports.py"), "--help"], env=e,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    if p.returncode != 0:
        return name, guard, "BROKEN MUTANT (does not load)", 0.0
    t0 = time.time()
    failed = []
    for tfile, tid in tests:
        p = subprocess.run([sys.executable, os.path.join(TOOLS, tfile), tid], env=e, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=900)
        if p.returncode != 0:
            out = p.stderr.decode("utf-8", "replace")
            failed.append(tid + ("" if "AssertionError" in out else " (no AssertionError: check by hand)"))
    return name, guard, ("KILLED by " + ", ".join(failed)) if failed else "SURVIVED (no test fails)", time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("names", nargs="*")
    a = ap.parse_args()
    root = tempfile.mkdtemp(prefix="fix2_mutants_")
    env = dict(os.environ)
    todo = [m for m in MUTANTS if not a.names or m[0] in a.names]
    try:
        with ThreadPoolExecutor(max_workers=a.jobs) as ex:
            results = list(ex.map(lambda m: run_one(m, root, env), todo))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    bad = 0
    for name, guard, verdict, secs in results:
        print("%-4s %-55s %-6.1fs %s" % (name, guard, secs, verdict))
        bad += not verdict.startswith("KILLED")
    print("mutants: %d, killed: %d, not killed: %d" % (len(results), len(results) - bad, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

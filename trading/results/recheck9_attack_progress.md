# recheck9_attack — прогресс

- 07.12.2026: старт. Прочитаны recheck8_attack.md, kit_round9_fix.md. Дальше: recheck8_operator, kit_round8_fix, diff кода.
- 22:44–22:52: под simtrader повторены наборы (437 OK, guard 18/46/0, 11 jobs, bash -n), doccheck 854/0, control 246/246, recheck8_attack SAFE11, kit_round8_fix_text RESIDUAL1 SAFE8, старые скрипты = база. /dev/null 666 до и после.
- Написан results/recheck9_attack.py (H01–H09). Финальный прогон 22:54: SAFE=4 NOTE=4 RESIDUAL=1 (лог log/h_final.txt).
- Failing-first исполнителя подтверждён: 14 тестов Round9* на HEAD — 13 FAIL, на новом — 14 OK.
- Находки (не блокируют): N1-r9 путь > 4096 байт — код 1 с фразой «not about the branch»; N2-r9 свои имена 247–255 байт — INTERNAL ERROR (было и раньше); N3-r9 handed-over в outbox_sent считается доставкой (только workbench); N4-r9 ответ с неотправляемым именем — QUEUED навсегда.
- Файлы комплекта, STATUS.md, CLAUDE.md не менялись (kit_sha_start = kit_sha_end). Отчёт: recheck9_attack.md. Вердикт GO.

#!/bin/bash
# after run4.sh (PID $1) ends: leak-strength study (A9.12 hiding window), then the author's test suite (fast run)
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
while kill -0 "$1" 2>/dev/null; do sleep 30; done
nice -n 15 python3 results/verify_loggers_amend2_r2_leak.py 200 64 > "$2/leak.log" 2>&1
nice -n 15 python3 -m live.analysis.test_analysis > "$2/author_tests.log" 2>&1; echo "rc=$?" >> "$2/author_tests.log"

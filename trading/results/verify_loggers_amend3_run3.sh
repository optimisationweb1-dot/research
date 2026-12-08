#!/bin/bash
# verify_loggers_amend3 chain 3 (after chain 1 ends): power study
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
S=/tmp/claude-0/s/914018208470/scratchpad/va3

nice -n 15 python3 results/verify_loggers_amend3_power.py > $S/power.log 2>&1
nice -n 15 python3 results/verify_loggers_amend3_peek.py > $S/peek.log 2>&1
nice -n 15 python3 -m live.analysis.test_analysis > $S/author_tests.log 2>&1; echo "rc=$?" >> $S/author_tests.log

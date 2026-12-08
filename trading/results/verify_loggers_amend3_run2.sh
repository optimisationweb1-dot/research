#!/bin/bash
# verify_loggers_amend3 chain 2 (resumable): truncation, daily replay, GEX null 1/2
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
S=/tmp/claude-0/s/914018208470/scratchpad/va3
while pgrep -f verify_loggers_amend3_ident.py >/dev/null; do sleep 20; done
[ -s results/verify_loggers_amend3_trunc.json ] || nice -n 15 python3 results/verify_loggers_amend3_trunc.py > $S/trunc.log 2>&1
nice -n 15 python3 results/verify_loggers_amend3_replay.py $S/replay 136 > $S/replay.log 2>&1
nice -n 15 python3 results/verify_loggers_amend3_null.py 1 2 1 > $S/null1.log 2>&1
nice -n 15 python3 results/verify_loggers_amend3_liqx.py > $S/liqx.log 2>&1
nice -n 15 python3 results/verify_loggers_amend3_calx.py > $S/calx.log 2>&1

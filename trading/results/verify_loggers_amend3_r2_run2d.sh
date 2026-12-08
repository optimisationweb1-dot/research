#!/bin/bash
# verify_loggers_amend3_r2 chain 2d (resumable, ONE worker): waits for lnull -> lnull resume -> trunc -> l1win -> power -> GEX null (claims)
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
S=/tmp/claude-0/s/914018208470/scratchpad/v3r2
while pgrep -f verify_loggers_amend3_r2_lnull.py >/dev/null; do sleep 20; done
nice -n 15 python3 results/verify_loggers_amend3_r2_lnull.py 0 1 >> $S/lnull.log 2>&1
[ -s results/verify_loggers_amend3_r2_trunc.json ] || nice -n 15 python3 results/verify_loggers_amend3_r2_trunc.py >> $S/trunc.log 2>&1
nice -n 15 python3 results/verify_loggers_amend3_r2_l1win.py >> $S/l1win.log 2>&1
nice -n 15 python3 results/verify_loggers_amend3_r2_power.py >> $S/power.log 2>&1
nice -n 15 python3 results/verify_loggers_amend3_r2_gnull.py 1 2 >> $S/gnull1.log 2>&1

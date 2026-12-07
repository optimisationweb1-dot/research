#!/bin/bash
# phase 2 of verify_loggers_amend2_r2 (resumable). usage: run3.sh 1|2 PID_TO_WAIT WORKDIR
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
while kill -0 "$2" 2>/dev/null; do sleep 30; done
if [ "$1" = "1" ]; then
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py hl 0 1 2
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py hl 0 1 3
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py liq 0 2 2
  nice -n 15 python3 results/verify_loggers_amend2_r2_replay.py "$3/replay" 136
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py gex 0 2 2
else
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py liq 1 2 3
  nice -n 15 python3 results/verify_loggers_amend2_r2_trunc.py
  nice -n 15 python3 results/verify_loggers_amend2_r2_power.py 0 1
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py gex 1 2 3
fi

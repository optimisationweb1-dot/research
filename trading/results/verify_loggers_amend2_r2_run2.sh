#!/bin/bash
# phase 2 of verify_loggers_amend2_r2 (resumable): waits for phase-1 worker PID $2, then extra seeds. usage: run2.sh 1|2 PID
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
while kill -0 "$2" 2>/dev/null; do sleep 30; done
if [ "$1" = "1" ]; then
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py hl 0 1 2
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py hl 0 1 3
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py gex 0 2 2
else
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py liq 0 1 2
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py gex 1 2 2
fi

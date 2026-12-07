#!/bin/bash
# worker driver of verify_loggers_amend2_r2 (resumable). usage: run.sh 1|2
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
if [ "$1" = "1" ]; then
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py hl 0 1
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py gex 0 2
else
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py liq 0 1
  nice -n 15 python3 results/verify_loggers_amend2_r2_null.py gex 1 2
fi

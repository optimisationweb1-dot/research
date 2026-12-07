#!/bin/bash
# worker 1 tail: after run3.sh 1 (PID $1), power from the other end (dedup by re-check of the CSV)
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
while kill -0 "$1" 2>/dev/null; do sleep 30; done
nice -n 15 python3 results/verify_loggers_amend2_r2_power.py 0 1 rev

#!/bin/bash
# loggers_amend3 phase 2: after the chain PID $3 ends, exploratory calendar variants (resumable). usage: WORKER NWORKERS PID
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
while kill -0 "$3" 2>/dev/null; do sleep 15; done
nice -n 15 python3 -W ignore results/loggers_amend3_calx.py "$1" "$2"

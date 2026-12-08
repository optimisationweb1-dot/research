#!/bin/bash
# loggers_amend3_r2: G2 null study (A9r3 vs A9r4, forced looks 120/180/240) then power. Resumable.
# usage: loggers_amend3_r2_run.sh WORKER NWORKERS
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
nice -n 15 python3 -W ignore results/loggers_amend3_r2_g2null.py "$1" "$2" null
nice -n 15 python3 -W ignore results/loggers_amend3_r2_g2null.py "$1" "$2" power

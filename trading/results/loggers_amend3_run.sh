#!/bin/bash
# loggers_amend3: G2 null study then power (resumable). usage: loggers_amend3_run.sh WORKER NWORKERS
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
nice -n 15 python3 -W ignore results/loggers_amend3_g2null.py "$1" "$2" null
nice -n 15 python3 -W ignore results/loggers_amend3_g2null.py "$1" "$2" power

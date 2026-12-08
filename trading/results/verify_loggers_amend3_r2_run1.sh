#!/bin/bash
# verify_loggers_amend3_r2 chain 1 (resumable): GEX null worker $1 of 2
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
nice -n 15 python3 results/verify_loggers_amend3_r2_gnull.py $1 2 >> /tmp/claude-0/s/914018208470/scratchpad/v3r2/gnull$1.log 2>&1

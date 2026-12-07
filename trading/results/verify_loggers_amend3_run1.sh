#!/bin/bash
# verify_loggers_amend3 chain 1 (resumable): GEX null worker 0/2
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
nice -n 15 python3 results/verify_loggers_amend3_null.py 0 2 1 > /tmp/claude-0/s/914018208470/scratchpad/a3/null0.log 2>&1

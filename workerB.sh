#!/bin/bash
# W, G nulls and G/W power (resumable). rerun this script after an outage.
cd /home/user/research/trading
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1
N="nice -n 15 python3 results/loggers_amend2_r2_null.py"
$N --fam w --days 120 --step 2 --offset 1
$N --fam g23 --days 120 --step 2 --offset 1
$N --fam g14 --days 120 --step 4 --offset 1
$N --fam w --days 180 --step 4 --offset 1
$N --fam w --days 240 --step 4 --offset 1
$N --power g,w --step 6 --offset 1
$N --fam g23 --days 180 --step 6 --offset 1
$N --fam g23 --days 240 --step 6 --offset 1
$N --fam g14 --days 180 --step 8 --offset 1
echo ALL_B_DONE

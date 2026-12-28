#!/bin/sh
# Reproduces every reported number. Expect it to take a while: about 19,000 simulated shifts.
set -e
cd "$(dirname "$0")"; export PYTHONPATH=src
python -m interlock.experiment --seeds 2000 2200 --out results/main.csv > results/main.txt
python -m interlock.experiment --seeds 2000 2100 --ablations --out results/ablations.csv > results/ablations.txt
for m in 1.5 2 3; do
  python -m interlock.experiment --seeds 2000 2100 --mismatch $m --protections priority-shield interlock \
    --attacks calm drain adaptive tailored --out results/mismatch-$m.csv > results/mismatch-$m.txt
done
python demo/build_results.py > /dev/null

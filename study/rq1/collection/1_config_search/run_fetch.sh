#!/bin/sh
# Runs fetch.py in N parallel shards and waits for all of them.
RAW=$1; N=${2:-6}
i=0
while [ $i -lt $N ]; do
  python3 -I fetch.py . "$RAW" $i $N > fetch.$i.log 2>&1 &
  i=$((i+1))
done
wait
echo all shards finished

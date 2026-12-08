#!/bin/sh
set -eu
awk '{sum += $1} END {print sum}' /app/input.txt > /app/output.txt

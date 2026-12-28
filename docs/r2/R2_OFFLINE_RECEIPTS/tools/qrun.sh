#!/bin/bash
# usage: qrun.sh LABEL CMD...   runs CMD from the current directory, keeping command, timing, exit code and output as receipts under $RECEIPTS/LABEL/
set -u
label="$1"; shift
d="$RECEIPTS/$label"; mkdir -p "$d"
printf '%s\n' "$*" > "$d/command.txt"
date -u +%FT%TZ > "$d/started_at.txt"
/usr/bin/time -v -o "$d/time.txt" "$@" > "$d/stdout.txt" 2> "$d/stderr.txt"
echo $? > "$d/exit_code.txt"
date -u +%FT%TZ > "$d/finished_at.txt"
echo "$label: exit $(cat $d/exit_code.txt), $(grep 'Elapsed' $d/time.txt | sed 's/.*: //')"

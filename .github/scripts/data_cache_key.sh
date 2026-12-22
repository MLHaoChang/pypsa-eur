#!/usr/bin/env bash
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
#
# Print the key under which the Integration job saves a data folder, or nothing if it
# must not be saved.
#
#   data_cache_key.sh <folder> <key> <restored key> <job status> <marker file> <suffix>
#
# <key> names a complete folder, and only a green job saves one. A failed job saves the
# files it downloaded as "<key>-partial-<suffix>", so that the next run need not download
# them again. <marker file> was written after the folder was restored. Nothing is saved:
#
# - when <key> itself was restored, or an older folder: old data never gets a new key;
# - after a failed job that downloaded nothing new;
# - after a failed job with an unfinished output that is listed by an absolute path or
#   one with "..", as this script cannot tell whether it is in <folder>.
#
# A failed job may leave half-written files. Snakemake lists the outputs of every job that
# it did not see finish in .snakemake/incomplete, so this script first DELETES those in
# <folder>. Some may be complete: when a download fails, Snakemake stops without checking
# the jobs that were still running.
set -euo pipefail

folder=$1 key=$2 restored=$3 status=$4 marker=$5 suffix=$6

[[ -z $restored || $restored == "$key"-partial-* ]] || exit 0
if [[ $status == success ]]; then
  echo "$key"
elif [[ $status == failure && -d $folder ]]; then
  if [[ -d .snakemake/incomplete ]]; then
    # An entry's name is the output's path in URL-safe base64. A long one is split into
    # folders that start with "@".
    entries=$(cd .snakemake/incomplete && find . -type f)
    while IFS= read -r entry; do
      [[ -n $entry ]] || continue
      output=$(printf %s "${entry#./}" | tr -d '@/' | tr '_-' '/+' | base64 --decode)
      [[ $output != /* && /$output/ != */../* ]] || exit 0 # it may be in <folder>
      [[ $output == "$folder"/* ]] || continue
      rm -rf -- "$output"
    done <<<"$entries"
  fi
  if [[ -n $(find "$folder" -type f -cnewer "$marker") ]]; then
    echo "$key-partial-$suffix"
  fi
fi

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
# - after a failed job that left a job in .snakemake/incomplete. Snakemake deletes the
#   files of a job that fails. One that was killed leaves half-written files, and an
#   entry there.
set -euo pipefail

folder=$1 key=$2 restored=$3 status=$4 marker=$5 suffix=$6

[[ -z $restored || $restored == "$key"-partial-* ]] || exit 0
if [[ $status == success ]]; then
  echo "$key"
elif [[ $status == failure && -d $folder && -z $(find .snakemake/incomplete -type f 2>/dev/null) ]] \
  && [[ -n $(find "$folder" -type f -cnewer "$marker") ]]; then
  echo "$key-partial-$suffix"
fi

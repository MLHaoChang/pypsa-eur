#!/bin/bash
# tests the design pages: logic (every page, template, handler, hole, equal figures); with "pages" also the browser checks and pictures (v7/run7.sh), with "mouse" the click through
T=$(cd "$(dirname "$0")" && pwd); cd "$T"; for i in 0 1 2 3; do timeout 170 node v7/check.js $i/4 & done; wait
[ "$1" = pages ] && bash v7/run7.sh; [ "$1" = mouse ] && NODE_PATH=$(npm root -g) node v7/mouse.js; true

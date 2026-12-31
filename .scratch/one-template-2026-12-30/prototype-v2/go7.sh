#!/bin/bash
# builds the clickable design pages from T/v7 into canvas/project (one app in Main.dc.html, every other page opens it with its own start state)
T=$(cd "$(dirname "$0")" && pwd); cd "$T" && python3 -W ignore v7/build.py "$T/canvas/project"

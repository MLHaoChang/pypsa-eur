#!/bin/bash
curl -s --noproxy '*' --max-time ${T:-110} --data-binary @- localhost:9333

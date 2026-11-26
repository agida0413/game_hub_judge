#!/bin/sh
# usage: [FAST=1] [CASE=..] [SPOTS=..] [ARG=..] sh walk2.sh <tag> <role> <outdir-name>
S="C:/Users/yongj/AppData/Local/Temp/claude/41fb5d513339baf7/76f43168-279e-40e0-98ba-986e41c6e534/scratchpad/jqa"
W=$(cd /c/AI_JUDGE/wt_n_judge_r2 && pwd -W)
CASE=${CASE:-geisha-coffee}
SPOTS=${SPOTS:-/jqa/prod/geisha_spots.json}
docker network inspect jqa2-net >/dev/null 2>&1 || docker network create jqa2-net >/dev/null
docker rm -f jqa2-srv >/dev/null 2>&1
MSYS_NO_PATHCONV=1 docker run -d --rm --name jqa2-srv --network jqa2-net -v "$W:/wt:ro" -v "$S:/jqa" \
  -e LLM_PROVIDER=mock -e STORE_BACKEND=memory -e AUTH_JWT_SECRET=jqa-local-only-secret-0123456789abcdef0123 -e AUTH_REQUIRED=true \
  -e AUTH_SERVICE_URL= -e JUDGE_SIDE_EVIDENCE=on -e JUDGE_CROSS_CHALLENGE=on -e JUDGE_CLOSURE=record -e GAME_EVENTS=false -e PORT=4001 -e LOG_LEVEL=WARNING \
  jqa-py:1 sh /jqa/run.sh python /jqa/server.py >/dev/null
sleep 12
OUTD="/c/AI_JUDGE/reports/${3:-judge_r2_shots}"
mkdir -p "$OUTD"
MSYS_NO_PATHCONV=1 docker run --rm --name jqa2-pw --network jqa2-net -v "$S:/jqa" -v "$S/fe2:/out:ro" -v "$(cd "$OUTD" && pwd -W):/shots" \
  -e GAME=http://jqa2-srv:4001 -e FAST -e CASE="$CASE" -e SPOTS="$SPOTS" -e ARG mcr.microsoft.com/playwright/python:v1.49.0-jammy sh -c "pip install -q playwright==1.49.0 >/dev/null 2>&1; python3 /jqa/walk2.py $1 ${2:-defense}"
docker logs jqa2-srv 2>&1 | grep -iE "error|traceback" | head -10
docker rm -f jqa2-srv >/dev/null 2>&1

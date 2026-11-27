#!/bin/bash
# Grades the agent's /app against the hidden tests. Writes reward.json,
# grade.json, final.diff and per-group pytest logs to /logs/verifier.
mkdir -p /logs/verifier
python3 /tests/grade.py --agent-repo /app --pristine /pristine --out /logs/verifier

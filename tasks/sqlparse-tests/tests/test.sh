#!/bin/bash
# Grade the agent's tests/ (from /app, uploaded as an artifact).
python3 /tests/grade.py --agent-repo /app --out /logs/verifier

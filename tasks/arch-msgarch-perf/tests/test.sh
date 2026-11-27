#!/bin/bash
# Grade the agent's /app (uploaded as an artifact) against the starting repo.
python3 /tests/grade.py --agent-repo /app --pristine /pristine --out /logs/verifier

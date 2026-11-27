#!/bin/bash
# Reference solution: overlay the solution's sqlparse/ package files onto /app.
set -euo pipefail
cp -R /solution/sqlparse/. /app/sqlparse/

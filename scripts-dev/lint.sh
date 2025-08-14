#!/usr/bin/env bash
# Runs linting scripts and type checking
# ruff - lints, finds mistakes, and sorts import statements
# mypy - checks type annotations

set -e

files=(
  "shard"
  "tests"
)

# Print out the commands being run
set -x

# Catch any common programming mistakes in Python code.
# --quiet suppresses the update check.
ruff check --quiet --fix "${files[@]}"

# Reformat Python code.
ruff format --quiet "${files[@]}"

# Ensure type hints are correct.
mypy "${files[@]}"

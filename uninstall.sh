#!/usr/bin/env bash
# Removes ProcessAI Studio's private environment (.venv). Python and Graphviz stay installed.
cd "$(dirname "$0")" || exit 1
rm -rf .venv
echo "Removed .venv. You can now delete this folder."

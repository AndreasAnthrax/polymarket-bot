#!/bin/bash
cd "$(dirname "$0")"
echo "Starting Polymarket collector..."
python3 collector.py "$@"

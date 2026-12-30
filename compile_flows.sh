#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
VPY=".venv/bin/python"

if [[ ! -x "$VPY" ]]; then
    echo "Run ./setup.sh first." >&2
    exit 1
fi

if ! "$VPY" -c "import sys" >/dev/null 2>&1; then
    echo "This .venv is unusable or its Python was removed." >&2
    echo "Delete .venv and run ./setup.sh again." >&2
    exit 1
fi

echo
echo "============================================================"
echo " Step 1/2 - Compiling recordings into my_flows.json"
echo "============================================================"
"$VPY" compile_flows.py

echo
echo "============================================================"
echo " Step 2/2 - Generating FlowTemplates.java for MicroBot"
echo "============================================================"
"$VPY" generate_java.py

echo
echo "============================================================"
echo " Done!"
echo " Files written to:  microbot-exports/"
echo "   my_flows.json        - flow data (stats + Java snippet)"
echo "   FlowTemplates.java   - drop-in MicroBot source file"
echo
echo " To use in MicroBot:"
echo "   1. Copy FlowTemplates.java into your MicroBot source tree at:"
echo "        runelite-client/src/main/java/net/runelite/client/plugins/"
echo "        microbot/util/mouse/naturalmouse/util/FlowTemplates.java"
echo "   2. Rebuild:"
echo "        mvn package -pl runelite-client -am -DskipTests"
echo
echo " This copy does not upload anything; the files stay on this PC."
echo "============================================================"
echo

if command -v xdg-open >/dev/null 2>&1; then
    xdg-open microbot-exports >/dev/null 2>&1 &
fi

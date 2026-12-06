#!/bin/bash
# Refuses unless the built wheel carries the committed agents vocabulary byte for byte: needs VERSION.
set -eo pipefail
wheel="dist/overnightworks_agents-${VERSION}-py3-none-any.whl"
if ! unzip -p "$wheel" agents/agents-vocabulary.json | cmp - src/agents/agents-vocabulary.json; then
  echo "Refused: the wheel's agents/agents-vocabulary.json must be byte-identical to" >&2
  echo "src/agents/agents-vocabulary.json, which scripts/generate_agents_vocabulary.py writes." >&2
  exit 1
fi

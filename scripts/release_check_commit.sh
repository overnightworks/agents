#!/bin/bash
# Refuses unless the checkout is the commit the release gate judged: needs COMMIT.
set -eo pipefail
head=$(git rev-parse HEAD)
if [[ "$head" != "$COMMIT" ]]; then
  echo "Refused: the checkout is $head, not the gated commit $COMMIT." >&2
  exit 1
fi

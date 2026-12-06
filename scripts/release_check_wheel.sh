#!/bin/bash
# Refuses unless dist/ holds exactly the client wheel at the released version: needs VERSION.
set -eo pipefail
expected="overnightworks_agents-${VERSION}-py3-none-any.whl"
shopt -s nullglob
wheels=(dist/*.whl)
built="$(printf '%s\n' "${wheels[@]##*/}" | sort)"
if [[ "$built" != "$expected" ]]; then
  echo "Refused: the build must hold exactly this wheel:" >&2
  echo "$expected" >&2
  echo "but it holds:" >&2
  echo "$built" >&2
  exit 1
fi

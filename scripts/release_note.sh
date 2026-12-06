#!/bin/bash
# Appends the release note, the install line and the member-tool wire line against the previous
# tag, to GITHUB_OUTPUT as the multiline `install` output: needs VERSION, GITHUB_REPOSITORY and
# GITHUB_OUTPUT.
set -eo pipefail
previous_tag=$({ git tag --list 'v*'; echo "v${VERSION}"; } | sort -V -u \
  | awk -v me="v${VERSION}" '$0 == me { print previous; exit } { previous = $0 }')
previous_snapshot=
if [[ -n "$previous_tag" ]]; then
  previous_snapshot=$(git show "${previous_tag}:scripts/member-tool-wire.json" 2> /dev/null || true)
fi
wire_line=$(printf '%s' "$previous_snapshot" | python3 "$(dirname "$0")/member_tool_wire_diff.py")
{
  echo 'install<<INSTALL_LINES'
  echo '**Install.** Pin the git tag.'
  echo
  echo '```'
  echo "overnightworks-agents @ git+https://github.com/${GITHUB_REPOSITORY}@v${VERSION}"
  echo '```'
  echo
  echo "$wire_line"
  echo 'INSTALL_LINES'
} >> "$GITHUB_OUTPUT"

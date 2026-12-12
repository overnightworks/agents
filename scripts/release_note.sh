#!/bin/bash
# Appends the release note, the install line, the breaking changes the commits since the previous
# tag declare and the member-tool wire line against that tag, to GITHUB_OUTPUT as the multiline `install` output: needs VERSION, GITHUB_REPOSITORY and
# GITHUB_OUTPUT.
set -eo pipefail
previous_tag=$({ git tag --list 'v*'; echo "v${VERSION}"; } | sort -V -u \
  | awk -v me="v${VERSION}" '$0 == me { print previous; exit } { previous = $0 }')
previous_snapshot=
if [[ -n "$previous_tag" ]]; then
  previous_snapshot=$(git show "${previous_tag}:scripts/member-tool-wire.json" 2> /dev/null || true)
fi
# A commit declares a breaking change in a paragraph that starts with this prefix and runs to the
# first blank line.
breaking_prefix='Release notes (breaking):'
breaking_changes=
if [[ -n "$previous_tag" ]]; then
  while read -r commit; do
    paragraphs=$(git log -1 --format=%b "$commit" | awk -v prefix="$breaking_prefix" '
      index($0, prefix) == 1 {
        collecting = 1
        sentence = substr($0, length(prefix) + 1)
        sub(/^ /, "", sentence)
        if (sentence != "") print "  " sentence
        next
      }
      collecting && $0 == "" { collecting = 0 }
      collecting { print "  " $0 }')
    if [[ -n "$paragraphs" ]]; then
      breaking_changes+="- $(git log -1 --format=%s "$commit")"$'\n'"${paragraphs}"$'\n'
    fi
  done < <(git rev-list --reverse "${previous_tag}..HEAD")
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
  if [[ -n "$breaking_changes" ]]; then
    echo '**Breaking changes:**'
    printf '%s' "$breaking_changes"
  else
    echo '**Breaking changes:** none.'
  fi
  echo
  echo "$wire_line"
  echo 'INSTALL_LINES'
} >> "$GITHUB_OUTPUT"

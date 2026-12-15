# Releases

For the head of a dependent that takes a release and for a runner's release check: what a release page says, what the member wire's growth means for the order in which two sides take a release, and what a dependent may pin. A test cites a rule by its ID, such as `REL-3`. This repository's tests prove every rule.

## What a release page carries

Decided by the head.

- REL-1: A release page names the git tag as the install requirement, `overnightworks-agents @ git+https://github.com/<repository>@v<version>`, and links no wheel download.

- REL-2: A pull request that breaks a public import path, a port or the wire's meaning carries a paragraph that starts a line with `Release notes (breaking):`. The paragraph runs to the first blank line and may hold a bullet list.

- REL-3: A release page's `**Breaking changes:**` line says `none.` or lists, per pull request since the previous tag, its title and its breaking paragraph.

- REL-4: A release page ends with a `**Member-tool wire:**` line, made from the previous release's snapshot by `scripts/member_tool_wire_diff.py`. It says `unchanged.`, or names what changed, or says the previous release has no snapshot to compare.

The wire line names no side. REL-19 owns which side takes a release first, and a release that needs another order says so in its breaking paragraph.

## The vocabulary asset

Decided by the head.

- REL-5: Every release's wheel carries `agents/agents-vocabulary.json`, the values of `StopOutcome` in declared order, which `scripts/generate_agents_vocabulary.py` writes with the file's shape `version`.

- REL-6: A release refuses a wheel whose `agents/agents-vocabulary.json` differs from the committed file.

A kit that shows outcomes pins the wheel by its release url and the sha256 digest GitHub records for the asset, and reads that one member. A changed token is a release, a new set key keeps the version, and only a changed shape raises it.

## The member-tool wire file

Decided by the head.

- REL-7: `scripts/member-tool-wire.json` holds each member tool's argument schema and answer schemas (`MEMBER_TOOL_RESULTS`), under `resources` each record of `MEMBER_RESOURCE_RECORDS`, and under `relayed_call` each of `RELAYED_CALL_RECORDS`.

- REL-8: `scripts/generate_member_tool_wire.py` writes the file, and CI fails when the file and the code differ.

- REL-9: The wire line names `changed:` the tools added, removed or differing in anything but a `title` or `description` keyword (a gained optional property included), then `resources:` and `relayed call:` the records that differ so.

- REL-10: The wire line names under `descriptions only:` the tools that differ in `title` or `description` alone; those reach the model and never change what a runner sends or accepts, so a runner's check holds no release on them.

- REL-11: The wire line names under `fields added:` the resource and `relayed_call` records that only gained optional fields.

- REL-12: The parts of the wire line come in the order of REL-9 to REL-11; the first follows the label in lower case, each later one starts upper case, and each ends with a period.

The guard compares schemas. A rule across fields or a validator does not show in one, so the author of such a change names it in the breaking paragraph.

## How the member wire grows

Decided by the head.

- REL-13: A member record built with an unknown field fails, an app refuses an unknown argument key from every caller, and a runner an unknown key in an answer.

- REL-14: A runner reads a standing, window or view through `member_resource_from_json`, which ignores a key its release does not know, at any depth, and checks every other field and rule as before.

- REL-15: A view's `state` is the app's document and keeps every key.

- REL-16: A release adds a field to a resource record without the runner taking it first only when the field is optional, left out of the JSON while unset, and means nothing a runner that ignores it acts wrongly on.

- REL-17: A field that restricts what the member may do, or changes the meaning of a field the runner knows, is a change, and so is a new variant of a union inside a resource record.

- REL-18: A fact, kind or fill kind of a tool's `_meta` that a runner's release does not know makes `declared_tools` refuse the whole listing, so a new field of `ToolFacts`, `ToolKind` or `FillKind` waits for the runner's release.

A union inside a resource record is told apart by a required tag, never by which keys are present. A runner's check matches the labels of the wire line without regard to case. A runner that parses with the default, or whose release is before `member_resource_from_json`, refuses every key it does not know, so until it reads through the function a change and an added field alike wait for its release.

## Which side takes a release first

Decided by the head.

- REL-19: Records and arguments are strict, so the side that receives a new field, value or tool takes the release first: a runner before its app answers with it, an app before a runner sends it.

- REL-20: An optional, ignorable resource field (REL-16) needs no order between the two sides.

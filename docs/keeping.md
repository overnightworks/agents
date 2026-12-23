# Keeping from a relayed call

Ruled by the operator.

For the author of an app whose tool keeps what an agent's relayed call carries, and of a runner that relays calls: what the call may carry, and what the app keeps and erases.

A runner relays a call of its agent to an app's tool, and the call may keep what the turn's words
or a model request drew from people. The person front decides, before the app's handler runs,
whether such a call may go on; the app never sees a call it refused. A person's own agent sends no
meta and its calls run as always. The meta names neither the place nor the origin: the front takes
the place from the call's arguments, and the origin is the verified caller as an agent party.
(L) marks a rule of the library and (A) a rule of each keeping app.

- KEEP-1: (L) A runner sends a relayed call's `CallMeta` in its `_meta` under `CALL_META_KEY`:
  `told_present`, and `listeners` and `concerned` as stable person ids. The sets are disjoint, hold
  no one twice and share one issuer.

- KEEP-2: (L) A meta that breaks KEEP-1 answers `-32602` with a fixed text that names only the
  declared fields that failed, never an id, an undeclared key or a validator's words.

- KEEP-3: (L) A keeping call whose meta lacks `listeners` or `concerned` is refused
  `people_missing`. An empty set is a set: only an absent one is missing.

- KEEP-4: (L) A tool keeps when its facts say `keeps`; the guard reads no facts for a member tool,
  so a member tool keeps nothing. A call that does not keep needs neither set.

- KEEP-5: (L) A call is refused `not_held` when the app's window read of the place, as the caller,
  is `None`: the caller holds no seat there. It is `SetTurnStateRefusal`'s `not_held` and differs
  from `audience_changed`.

- KEEP-6: (L) A call is refused `audience_changed` when the window's `present` holds a party
  outside `told_present`. A party that left refuses nothing, since `present` errs only wide.

- KEEP-7: (L) A meta counts only from an agent account (`Caller.agent_account`); from any other
  caller the call is refused `not_an_agent_account`. A call without a meta is judged by none of
  these rules, whoever sends it.

- KEEP-8: (L) A call that passed after the guard compared the window's `present` with
  `told_present` answers with `_meta` `GUARDED_META_KEY` true, whatever its result.

- KEEP-9: (L) A window without `present`, a call without a meta, a tool with no place and `speak`
  on a front without `resources` pass without the mark.

- KEEP-10: (L) `speak` and `continue_speaking` take their place from their own arguments and are
  guarded with no facts declared. An app's tool that is no `enters_place` tool takes it from its
  facts' `place_argument` and `place_kind`.

- KEEP-11: (L) A tool without facts, an `enters_place` tool and the member tools `stop_speaking`,
  `accept_invitation`, `decline_invitation`, `set_turn_state`, `gesture` and `set_framing` are
  never refused or marked and hand the app no call.

- KEEP-12: (L) A call that passes reaches the app's handler as `PersonRequest.call`, the
  `CallMeta` with its person ids.

- KEEP-13: (L) A marked route reads the call's meta from its scope with `relayed_call(scope)`; the
  inner scope carries it, and a request from outside, whose scope a server builds from the
  connection, holds none.

- KEEP-14: (L) A window read that raises, or answers a record that is no window, gives the
  failed-resource answer `-32603`; the handler does not run and only the exception's type is logged.

- KEEP-15: (L) A missing or malformed place argument of a call that carries a meta answers
  `-32602`, and the handler does not run.

- KEEP-16: (L) A front with a keeping app tool needs a `Caller` from `resolve_person`: a bare
  `Principal` raises `TypeError` at the first request, a host defect.

- KEEP-17: (L) An app's tool whose facts name a `place_argument` and that is no `enters_place` tool
  is refused with `ValueError` at construction when the front has no `resources` to read its
  window or its facts name no `place_kind`.

- KEEP-18: (L) A handler or marked route of a passed relayed call tells `AnswerParties` with
  `tell_answer_parties`; the front answers them in the result's `_meta` under
  `ANSWER_PARTIES_META_KEY`, whatever the result, none after a handler raised.

- KEEP-19: (L) A call without a meta, a tool that takes none (KEEP-11) and an outside request to the
  same marked route carry no parties; there `tell_answer_parties` changes nothing.

- KEEP-20: (L) A call whose meta names a party or person of an issuer other than the caller's is
  refused `another_issuer`: an app keeps bare subs, and another issuer's sub would name a stranger
  here.

- KEEP-21: (A) An app keeps the `listeners` and `concerned` of a keeping call that passed with the
  item the call writes, as the stable person ids the call carried.

- KEEP-25: (A) An app's tool whose calls keep an item declares `keeps`, so a relayed call of it whose
  meta lacks either set is refused `people_missing` (KEEP-3) and keeps nothing.

- KEEP-26: (A) An app's people erase of a person named in `listeners` or in `concerned` of a call
  that wrote an item deletes the item, past any trash.

- KEEP-27: (A) An app's people erase of an agent's account deletes the items that agent's calls kept,
  past any trash, whoever listened.

- KEEP-28: (A) A second people erase of the same subject reads zero in both lists, as the people
  contract's Idempotent rule says: what the first deleted is counted no more.

- KEEP-31: (L) A relayed call's meta may carry `reference`, its runner's opaque name for what the
  call's words were built from: 1 to 64 characters of ASCII letters, digits, `_` and `-`. Another
  form is refused as KEEP-2 says, naming `reference`.

- KEEP-32: (L) A call that passes hands its handler `PersonRequest.origin` and a marked route
  `relayed_origin(scope)`: one `RelayedOrigin`, the verified caller as an agent party with the
  meta's `reference`. A call that hands the app no meta has none.

A runner gives two calls one reference only when both were built from the same people, and never
gives a reference a second meaning under one account, in any store that speaks as it, while a line
may still carry it. Neither the front nor an app checks this; a runner that cannot keep it sends
none.

`AnswerParties` keeps the party rules: `audience` within `present`, no party twice and one issuer;
empty sets are valid. What an `at_place` answer tells is [HEARING-149, HEARING-153 and HEARING-154](hearing.md).

The refusals are `RelayedCallRefused(refused)` as JSON in an `is_error` result, with the codes of
`RelayedCallRefusal`. A party that joins after the guard's window read and before the handler
writes is not caught; the race waits for usage evidence. `scripts/member-tool-wire.json` holds the
schemas of `CallMeta`, `RelayedCallRefused` and `AnswerParties` under `relayed_call`; all are
additive, and a runner that sends no meta sees no change. An older runner ignores the new `_meta`
key. The member client (`agents.mcp_client`, "A relayed call") sends the meta and reads the
refusals and the parties back. An app takes the release that knows `reference` before a runner
sends one (REL-19 of [releases.md](releases.md)).

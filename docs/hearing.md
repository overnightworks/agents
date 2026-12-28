# Hearing an agent

The rules by which an app lets an agent hear, and see, the people at a place, the same in every
app. Read it when you build or change an app's way to let an agent hear or see, or write a test for
it: a test
cites a rule by its ID, such as `HEARING-4`. The records the rules ride on (the place window, the
`spoken` entry) are in `agents.member`.

A **place** is where an app seats an agent as a member; a **speaker** is a person whose sound or
picture the app captures at a place; a **member** is an agent that may hear or see. The library
carries no sound: the app turns speech into text, and a finished utterance reaches the library as a
record. A picture reaches an agent only as a tool result (HEARING-19).

## The mental model

`MemberHearing` (`agents.mcp_server`) is a table in memory: for each place, speaker and sense, the
members switched on and the moment each was switched on. The app's rule decides who may hear whom
and tells the table with `allow`. When a speaker's utterance is finished, the app asks `heard`,
which answers the members that hear it and the one line to append. A member hears an utterance
only if it was switched on no later than the utterance began; any end deletes the entries, so
nothing that finishes after it reaches anyone.

Each rule is marked **L** when this library's tests prove it, and **A** when each
app proves it.

## Who may hear

Ruled by the operator.

- HEARING-1: (A) Only the app's own rule decides who may hear whom, and the app records every
  decision with `allow(place, speaker, member, sense, allowed)`. A person's speech is entered only
  while that person allows it under the app's own rule, so the app records `allowed` true for a
  member of a person speaker only while that person allows it, and false when the person withdraws
  it.

- HEARING-2: (L) The record is keyed by place, the app's opaque speaker key, member and `Sense`;
  `Sense.HEARING` and `Sense.SEEING` (HEARING-19) are defined, each with its own entries, and `heard`
  reads hearing alone. The speaker key is the app's own, not a `Principal`, so a seat
  can end while the account goes on; the same key at two places names two speakers.

- HEARING-3: (L) Nobody is heard before an `allow` is recorded.

## What is heard

Ruled by the operator.

- HEARING-4: (L) The rule of the moment: a member hears an utterance only if its entry exists
  when `heard` runs and its switch-on time is no later than `Utterance.began_at`. `allow` with
  `allowed` true while on keeps the earlier time; `allowed` false deletes the entry. A switch-on
  in the middle of an utterance therefore loses that whole utterance, and so does a switch-off and
  on during it: the cost of never delivering words said before the member was switched on.

- HEARING-5: (A) `began_at` is a lower bound of the sound's start on the clock the record
  reads: the default is the running loop's time, read when `allow` runs, or the callable passed to
  `MemberHearing(now=...)`, and both the record and the app use that one clock. The app maps it
  from the speech service's position of the utterance's start in the audio against the moment its
  server opened the sound session (which is no later than the session's first frame), never from
  the moment an event arrives. When it has no position, it uses the previous utterance's mapped
  end, or that session start.

- HEARING-6: (L+A) Only finished utterances are heard: one spoken line per utterance, under the
  speaker's shown name and the app's `kind`, and never provisional text as an entry; provisional text
  reaches a member only through HEARING-21, and the voice loop only through HEARING-32. `heard` builds the line as
  `SpokenLine` (`spoken` true, `own` false) for every hearing member, carrying as `traceparent` the
  trace `heard` runs in, so the app calls it inside the request that heard the utterance and a runner
  continues that trace in the turn the line wakes; the app appends only finished utterances.

## Where hearing ends

Ruled by the operator.

- HEARING-7: (L+A) A member's end (`member_ended`), a speaker's end (`speaker_ended`) and a
  place's end (`place_ended`) each end hearing at once, for an utterance that finishes after it
  included. After a rejoin, only an utterance that began after the new `allow` is heard. The app
  reports every exit path: leaving, removal, an ended lease, the speaker's leaving and the place's
  ending.

- HEARING-8: (A) The record does not know who has joined. The app calls `allow` only for a
  member joined at that moment and never after it has reported that member's, that speaker's or
  that place's end; a default recorded at a join is not replayed after a leave.

- HEARING-9: (A) Pausing an agent does not end its hearing; an app that wants it to records
  that with `allow`. A speaker's parked seat is not an end: the app ends that speaker's sound
  session and keeps the record, and reports `speaker_ended` when the speaker leaves. A pause is named
  beside an end, never called one: it cuts the playing sentence as an end does (HEARING-16), drops
  the queue and the held rest (HEARING-15) and ends the hold, so `interrupted` leaves the window
  (HEARING-30); a `talked_over` record that stands keeps following HEARING-21, as it does while the
  member is silent.

- HEARING-10: (L) `sensing` answers from the same entries as `heard`, so the app's gate and ear
  mark agree with what is delivered: it names every member switched on, even one switched on
  mid-utterance who does not yet hear it.

## Where the line goes

Ruled by the operator.

- HEARING-11: (A) The library returns lines and owns no window. The app gives each line its
  `seq`, appends it to the window of each member in `Heard.members`, and signals the change with
  `ResourceChanges.changed` once the append is visible to a read.

## The record's life

Ruled by the operator.

- HEARING-12: (A) The record lives in one process. The app calls it on the front's event loop
  or through `anyio.from_thread.run_sync`; a call from another thread is not safe.

- HEARING-13: (L) The record is in memory only: nothing is persisted, an utterance's text and
  name pass through `heard` and are kept nowhere, and no call logs.

## An agent's sentences

Ruled by the operator.

- HEARING-14: (L+A) An agent's sentences at a place take their turns in the order the app enters
  them: `agents.floor` starts the sentences in that order. A voiced sentence is entered once its first
  chunk is rendered, a written one at its `speak` call. Since `speak` answers at its sentence's start,
  a runner that awaits each call hears its own call order; parallel calls carry no order of their own.
  A sentence's turn comes when the sentence before it has ended; the first one's comes at once. A
  voiced sentence ends where the app measures the end of its sound, or when it is cut (HEARING-16); a
  written one ends as it enters. A sentence that names the hold's id (`SpeakArguments.interrupted`,
  HEARING-30) takes the head of the queue: it plays once no person of the hold's talk-over speaks
  (HEARING-31), after the hold's rest is dropped, and answers at its start, so a waiting `speak`
  answers late; its line enters after the `cut` line of the held sentence, when one entered. A `speak` naming the hold
  with `keeps_queue` takes the head of the queue as well, and the queue stays behind it: none of it
  answers `stopped`. the app proves
  where it measures the end of a sound and when it enters a sentence.

- HEARING-15: (L+A) The app's `speak` answers at the sentence's turn, not before: `Spoken` when the
  sentence starts to play, with no length, or `Written` when it enters as a written line (HEARING-25).
  The end of a voiced sentence reaches the member as its own line (HEARING-16), never as a length.
  A sentence a hold stopped reaches the member first as the hold's `place` (HEARING-30). A sentence
  that not every seat heard a word of yields no line (HEARING-16); the member learns it from the
  hold's `place` (`heard_to` 0) or from the stop's `DroppedSpeaking` (HEARING-22). Held, it yields its
  line only once it plays again to its end.
  An argument refusal (`too_long`, `language_unavailable`, `style_unavailable`), a standing
  refusal (`not_active`) and the refusals of the hold (`held`, `not_interrupted`, `stale`; HEARING-30, HEARING-31) answer
  at once. `stopped` answers when the stop, or a `speak` naming the hold, drops the sentence. When
  the member leaves or is removed, when its lease or the place ends, or when the member is paused,
  the app drops what the member has not yet said at once, and every `speak` not yet answered, a held
  sentence that never started included, answers `not_active`: no `speak` waits past it. The other
  `unavailable` refusals, a social reason or a limit of the app, answer when the app knows, at the
  latest at the sentence's turn; a failed voice at a place without a chat answers `unavailable` at
  the sentence's turn, where `Written` would otherwise have answered. `agents.floor` decides which
  sentences a stop or an answer drops and which refusal of the hold a `speak` gets, the app proves its answers at the
  sentence's turn and every other refusal.

- HEARING-16: (L+A) An agent's sentence enters the windows at the place once it has been said, as a
  person's line does (HEARING-6): when it ends, as a spoken line in every window at the place, `own`
  in the member's own. A sentence cut before its end (by a stop, by the member's end at the place, by
  its pause, by a hold, or by a voice failure after it started to play) enters with `cut` and only the
  text every seat heard up to the cut, to a word's end; for a hold that is `sentence[:heard_to]` of
  its place. While the app cannot tell how far it played, the line carries the whole sentence; never a
  guess from the time it played. A line is never changed once appended. Every sentence answered
  `Spoken` yields at most one own line in the speaker's window, whole or `cut`, also after a voice
  failure that follows the start. It yields none when not every seat heard a word of it: cut, it
  enters no window; held, it stays the head of the held queue, and continued, by the agent or by itself
  (HEARING-30), it plays from its start and enters whole at its end. A sentence dropped by a stop or by a `speak` naming the hold answers
  `stopped` and yields none. A sentence dropped by an end or a pause answers `not_active`. A sentence
  that never started, refused or dropped from the queue, enters no window, a held sentence dropped
  before it started included, and no person's line is ever cut. The app marks an agent's spoken line
  `continues` when the same speaker's next sentence at the place already waits to play as the line
  enters, and copies a fact it holds rather than deciding anything; it never marks a person's line or
  a cut line, and a sentence still being rendered leaves the line unmarked, the safe direction. The
  library decides nothing on the mark: whether a marked line wakes the member stays the runner's wake
  rule. `agents.floor` decides which line a cut sentence yields (`cut_line`), the app proves when a line
  enters a window and what every seat heard.

- HEARING-17: (L+A) `agents.floor` orders an agent's sentences at a place, the written ones
  included: which one plays, which is held, which wait and which a stop, an end or a choice drops. The
  app enters each sentence into that order, keeps its text, sound and answer, and carries out each
  step.

- HEARING-20: (A) An agent names the language of its sentence; the app never guesses it from the
  text. Without one the app speaks the sentence in its page's language. A language the app's voice
  does not speak is refused at once with `language_unavailable`, as `too_long` is.

## Being talked over

Ruled by the operator.

- HEARING-21: (L+A) The talked-over record follows HEARING-38 to HEARING-65.

- HEARING-38: (L+A) When a person's voice at a place has lasted the app's bound (the speech
  service's event for a lasting voice, about 0.4 s), and the app's rule admits the agent to hear that
  person at that moment.

- HEARING-39: (L+A) and a sentence of the agent plays or waits then, or the agent is Stopping or
  Held (HEARING-30, HEARING-70 to 71),

- HEARING-40: (L+A) the app sets the window's `talked_over` record: its `id`, `playing` and a
  `PartialSpeech(name, text)` for that person, whose `text` may still be empty.

- HEARING-41: (L+A) A voice that ends before the bound creates no record and reaches the member only
  as its line.

- HEARING-42: (L+A) `playing` is true only while a sentence of the member plays at that moment, and
  stays true through Stopping;

- HEARING-43: (L+A) it is false while one only waits or the member is Held, and turns false in the
  change that adds `interrupted`.

- HEARING-44: (L+A) The `id` is the app's, never repeats within the window's `generation` and stays
  fixed from the record's appearance to its removal;

- HEARING-45: (L+A) a second person who starts speaking meanwhile adds a partial under the same
  `id`, and `speech` keeps the order in which they started.

- HEARING-46: (L+A) A runner names in each choice the `Interrupted.worded_changes` its decision was
  told (`told_changes`); the app refuses a choice told fewer changes than it counted, `stale`, and
  the runner decides again with what was said since.

- HEARING-47: (L+A) A later choice for the same `id` replaces a waiting one.

- HEARING-48: (L+A) A stop the runner sends for no decision names no `told_changes`.

- HEARING-49: (L+A) The app updates the partials as the words come and `playing` as the agent's
  sentences end and start:

- HEARING-50: (L+A) `playing` stays false while the agent is Held, returns to true when a new
  sentence of the member starts while the record stands, and the `id` stays the same.

- HEARING-51: (L+A) A sentence that plays is not in the window yet:

- HEARING-52: (L+A) when it ends or is cut without a hold, its line enters in the same window change
  in which `playing` turns false, or `playing` stays true when the member's next sentence starts at
  once.

- HEARING-53: (L+A) When `playing` turns false because the member is held, the line of a sentence
  the hold stopped before its end does not enter yet; it enters per HEARING-106 to 107.

- HEARING-54: (L+A) A sentence that played to its end while Stopping enters its line in that change.

- HEARING-55: (L+A) It signals each update per HEARING-11.

- HEARING-56: (L+A) A person's finished line replaces that person's partial in the same window
  change, so one read never shows both.

- HEARING-57: (L+A) A person's partial goes when that person's turn ends, also a turn that heard no
  words,

- HEARING-58: (L+A) when a switch-off stops the agent hearing that person (and does not return for
  that utterance) and when that speaker ends; the other speakers' partials stay.

- HEARING-59: (L+A) The record goes with its last partial, and at once when the member or the place
  ends; the next record has a new `id`.

- HEARING-60: (L+A) While the agent is silent, no record arises.

- HEARING-61: (L+A) When the record arises while the agent is Speaking, the agent is Stopping at
  once and Held once the sound has stopped, with its `place` (HEARING-72, HEARING-77, HEARING-85,
  HEARING-90).

- HEARING-62: (L+A) A choice that plays starts only once no person of the hold's talk-over speaks
  (HEARING-31); a person who begins after it played and whose voice lasts the bound holds the agent
  again, with a new `id`.

- HEARING-63: (L+A) A partial can therefore go with no line after it, and a runner treats a partial
  as provisional.

- HEARING-64: (L+A) A person's turn that began before the agent has a sentence that plays or waits,
  or is Stopping or Held, creates no record; the app judges this by the turn's speech start.

- HEARING-65: (L+A) `agents.floor` decides who talks over the member, from each person's turn and
  the span in which a sentence plays, waits or renders, the app proves its bound, its partials and the window's record.

- HEARING-22: (L+A) `stop_speaking(place, interrupted)` cuts the agent's playing sentence in every
  seat and drops its whole queue there, and answers `StoppedSpeaking(cut)` with the text of the cut
  sentence's line when a cut line entered. `interrupted` is optional; one that is not the standing hold's id is refused
  `not_interrupted` and changes nothing. With nothing playing and a queue waiting, a held sentence that never started or that not
  every seat heard a word of, or a playing sentence cut before every seat heard a word of it, the stop
  drops the queue and answers `DroppedSpeaking(dropped: true)`: no cut line entered. Each
  dropped queued `speak` answers `stopped`, so no call hangs. When the agent is silent it answers `nothing_playing`, and
  when the member left, was removed or is paused it answers `not_active`; either way nothing is cut
  or dropped. A stop is not a mute: the agent speaks again at its
  next `speak`. The cut sentence's line enters per HEARING-16 no later than `stop_speaking` answers,
  and `cut` is that line's text; the dropped sentences enter no window. `agents.floor` decides
  the stop's answer, the app proves the
  cut of the sound and the line that enters.

- HEARING-140: (L+A) A stop while nothing plays, nothing waits and the member is Stopping answers
  `DroppedSpeaking(dropped: true)`: no cut line entered.

- HEARING-23: (A) `speak` may carry a `style`, free text that the app passes on unchanged to its
  speech service. The app neither bounds nor checks it: the speech service owns its length bound and
  its check. Every refusal of the style by the voice (a voice that takes no style, a style too long,
  or one the voice does not support) reaches the agent as `style_unavailable`, with no second code.

## Holding and going on

Ruled by the operator.

- HEARING-30: (L+A) A member's state and its hold follow HEARING-69 to HEARING-139 and HEARING-141 to
  HEARING-145.

- HEARING-69: (L+A) A member at a place is in exactly one state: Speaking (a sentence plays, or one
  waits).

- HEARING-70: (L+A) Stopping (HEARING-21 held the member while it was Speaking; the playing sentence
  runs to its stop),

- HEARING-71: (L+A) Held(id, place) (nothing plays; the held sentence and the queue wait, either
  possibly empty) or Silent (nothing plays and nothing waits), a sentence still rendering counting
  as waiting.

- HEARING-72: (L+A) The hold arises when HEARING-21 holds the member while it is Speaking: the
  member is Stopping at once, and from then no sentence of it starts.

- HEARING-73: (L+A) The playing sentence plays to its end when less than the app's bound (about 1 s)
  of it remains,

- HEARING-74: (L+A) the remainder read from the speech service's word marks or, for a sentence
  without word marks, from its finished stream;

- HEARING-75: (L+A) otherwise it stops at its next word end, read from those marks, or at once for a
  sentence without word marks.

- HEARING-76: (L+A) Until its marks or its finished stream have arrived, the remainder is unknown,
  and the sentence stops as when more than the bound remains.

- HEARING-77: (L+A) Stopping ends once the sound has stopped in every seat, for any reason, a voice
  failure included, or once the app's bound for the seats' reports has passed.

- HEARING-78: (L+A) When nothing plays as the hold arises, it ends in the same change.

- HEARING-79: (L+A) The record may go meanwhile; the hold still arises.

- HEARING-80: (L+A) While Stopping, `interrupted` is absent and the tools answer as in Speaking.

- HEARING-81: (L+A) A `speak` without id queues and is held with the queue.

- HEARING-82: (L+A) `stop_speaking` without id cuts the sentence at once, drops the queue and leaves
  the member Silent, so no hold arises.

- HEARING-83: (L+A) Any id is refused `not_interrupted`.

- HEARING-84: (L+A) The member's, the place's or the window's generation's end and the member's
  pause act as in Speaking.

- HEARING-85: (L+A) When Stopping ends, the member is Held, also when the sentence played to its end
  and nothing waits.

- HEARING-86: (L+A) The window gains `interrupted: Interrupted(id, place)` and `playing` turns false
  in one change.

- HEARING-87: (L+A) In that change a sentence that played to its end enters its line, and one that a
  voice failure ended while Stopping enters as at a voice failure while held.

- HEARING-88: (L+A) The `id` is the app's and never repeats within the window's `generation`.

- HEARING-89: (L+A) From that change `interrupted` carries `wordless` while no word of the hold's
  talk-over has been heard (below).

- HEARING-90: (L+A) Every hold states its `place`: it says where the hold stopped the member, and
  stays as it was while the hold stands:

- HEARING-91: (L+A) `in_sentence`, with the `sentence` that answered `Spoken` and that the hold
  stopped before its end,

- HEARING-92: (L+A) and `heard_to`: the code points every seat heard, to a word's end, read from the
  word marks against the smallest position a seat reports.

- HEARING-93: (L+A) It is 0 when not every seat heard a word, and absent when the app cannot tell
  (no word marks, or a seat that did not report within the bound).

- HEARING-94: (L+A) It is never estimated from time.

- HEARING-141: (A) A seat that plays none of the sentence, for any cause, is outside its audience and
  never counts toward `heard_to`, not even as 0. A seat that plays and does not report within the
  bound makes `heard_to` absent (HEARING-93).

- HEARING-142: (A) `heard_to` comes from playback positions against word marks only: reading the
  sentence in a chat or transcript is not hearing it.

- HEARING-143: (A) Causes of a seat playing none of the sentence (HEARING-141) include: muted, seated
  after the sentence started, or its playback refused (autoplay) or failed before it started.

- HEARING-144: (A) When no seat played any of the sentence, `heard_to` is 0, word marks or not:
  nobody heard a word and its audience is empty (HEARING-169). A seat that played and did not report
  keeps it absent (HEARING-141).

- HEARING-145: (A) A seat that played part of the sentence, a mute partway included, counts toward
  `heard_to` with the position where it stopped hearing; a seat that cannot report that position
  counts as not reporting (HEARING-93).

- HEARING-95: (L+A) `between_sentences`, when no sentence that answered `Spoken` was playing, or the
  playing one played to its end.

- HEARING-96: (L+A) A sentence still rendering counts as waiting.

- HEARING-98: (L+A) `interrupted` stands exactly while the member is Held.

- HEARING-99: (L+A) It leaves the window in the same change that ends the hold: a
  `continue_speaking` or a `speak` with the hold's id once it plays (HEARING-31),

- HEARING-100: (L+A) a `stop_speaking`, another member's `speak` that takes the place from a member
  that gives way (HEARING-163), the member's or the place's end, the member's pause (HEARING-9), or
  the hold's going on by itself (below).

- HEARING-101: (L+A) A new window's generation carries none.

- HEARING-102: (L+A) Nothing leaves Held by itself but a hold through whose talk-over no word was
  heard (below), and no timer runs; another member's `speak` ends a hold that gives way and drops
  its rest (HEARING-163).

- HEARING-103: (L+A) Without the agent's decision, nothing it held or sends is said, but the held
  rest and the queue of a hold that goes on by itself (below): a `speak` without the id is refused
  `held` at once.

- HEARING-104: (L+A) A `speak` of the held member refused for any reason (its own arguments,
  `not_active`) leaves the hold and its rest as they were; another member's, refused after its take,
  has already ended the hold.

- HEARING-105: (L+A) The held rest is dropped for good only at a stop, at a `speak` with the id or
  one that takes the place (HEARING-163), at the member's pause (HEARING-9), or at the member's,
  place's or generation's end.

- HEARING-106: (L+A) A held sentence with `heard_to` above 0 enters with `cut` and
  `sentence[:heard_to]`, or whole when the place states no `heard_to`.

- HEARING-107: (L+A) One with `heard_to` 0, or one that had not started, enters no window.

- HEARING-108: (L+A) A voice failure while held does not end the hold: the held sentence enters as
  above, and the hold and `interrupted` stay over the queue.

- HEARING-109: (L+A) A later `continue_speaking`, or the hold's going on by itself, plays the queue.

- HEARING-110: (L+A) A hold through whose talk-over no word was heard goes on by itself:

- HEARING-111: (L+A) The hold's talk-over is every person of a `talked_over` record that stands
  while the member is Stopping or Held in that hold, a record that arises while it is held included.

- HEARING-112: (L+A) A word is a letter or a digit (`has_words`).

- HEARING-113: (L+A) It counts in a partial of such a person and in a line such a person says while
  the hold stands,

- HEARING-114: (L+A) also after their partial went; a line that replaces the last partial (so the
  record goes in the same change) counts in that change, before the end below is checked.

- HEARING-115: (L+A) `wordless` stands from the change that adds `interrupted` while no word of the
  talk-over has been heard.

- HEARING-116: (L+A) It leaves in the change in which the first word is heard, whereupon a runner
  decides as for any hold; `interrupted` and its `place` stay, and `wordless` never returns for that
  `id`.

- HEARING-117: (L+A) A hold whose first word came while Stopping never carries it.

- HEARING-118: (L+A) From the change in which the first word of the talk-over is heard,
  `interrupted` carries `worded_changes`: `agents.floor`'s count of the talk-over people's partials
  and lines whose words (`words_of`) differ from what that person was last heard to say.

- HEARING-119: (L+A) It only rises.

- HEARING-120: (L+A) While `wordless` stands, the app owns the hold's end and a runner starts no
  decision for it.

- HEARING-121: (L+A) A `continue_speaking`, a `stop_speaking` or a `speak` with the id that comes
  anyway acts as in Held; a `speak` without the id is refused `held`.

- HEARING-122: (L+A) The end: while `wordless` stands, once no `talked_over` record stands and no
  person the member hears is speaking (judged by those people's turns),

- HEARING-123: (L+A) the app ends the hold as `continue_speaking` does (HEARING-31), in a change
  after the one that added `interrupted`:

- HEARING-124: (L+A) `interrupted` leaves, `went_on: WentOn(id)` arises with the hold's `id`, and
  the held rest plays from its place, faded back in, then the queue.

- HEARING-125: (L+A) A hold whose record went while Stopping is Held with `wordless` for at least
  one change and goes on in the next.

- HEARING-126: (L+A) The member's pause, its or the place's end and a new window's generation end
  such a hold as any hold, with no `went_on`.

- HEARING-127: (L+A) A voice that lasts the bound afterwards holds the member again, with a new `id`
  (HEARING-21).

- HEARING-128: (L+A) `went_on` names the latest hold of the window's generation that went on by
  itself.

- HEARING-129: (L+A) It arises in the change that ends that hold and stays until a later one
  replaces it; a new window's generation carries none.

- HEARING-130: (L+A) It is a window field, not a line: lines are what people and the agent said
  (HEARING-6, HEARING-16).

- HEARING-131: (L+A) A runner tells its next round once per window's generation and `id`
  (`told_went_on`) and never sends that `id`.

- HEARING-132: (L+A) A new window's generation ends a hold as a stop without id does.

- HEARING-133: (L+A) `stop_speaking` with the standing id ends the hold with Silent and answers
  `StoppedSpeaking(cut)` when the held sentence's cut line entered, else `DroppedSpeaking`; without
  an id it does the same in Held.

- HEARING-134: (L+A) A `speak` with the standing id enters the held sentence's cut line under the
  same condition, answers the queued `speak`s `stopped`, ends the hold and plays as HEARING-14 says;

- HEARING-135: (L+A) the runner reads the cut text from that line, since the `speak` answer carries
  none.

- HEARING-136: (L+A) A `speak`, `stop_speaking` or `continue_speaking` with any other id is refused
  `not_interrupted`, in every state; a stale id changes nothing.

- HEARING-137: (L+A) `agents.floor` decides these states and what each tool answers in them.

- HEARING-138: (L+A) The app proves the sound it stops, the place it reports and its window.

- HEARING-139: (L+A) A sentence that played to its end while the member was Stopping enters its line whole
  in the change that ends Stopping, however Stopping ends; no stop cuts a line of it.

- HEARING-31: (L+A) `continue_speaking(place, interrupted)` with the standing id is the agent's
  choice to go on, and with `finish` its choice to finish only the held sentence (HEARING-33).

  A choice told fewer changes than the app has counted (`told_changes` below
  `Interrupted.worded_changes`) is refused `stale` at once and changes nothing; a named `speak` can
  also be refused `stale` when it plays, if words changed while it rendered.

  A choice that plays something, these and a `speak` naming the hold (HEARING-14), starts only once
  no person of the hold's talk-over speaks: no partial of theirs stands, and a finished line whose
  partial still stands ends nothing. Until then it waits, plays and drops nothing, and the hold
  stands Held with its `id` and `place`.

  When it plays, the hold ends: the held sentence's rest plays on from where it stopped, faded back
  in (from its start when `heard_to` is 0), then the queue. With `finish`, the queue is dropped
  instead, each dropped `speak` answering `stopped`, and only the rest of the held sentence plays.
  `interrupted` leaves in the same window change, and `continue_speaking` answers
  `ContinuedSpeaking(continued: true)`.

  A waiting choice is void, plays nothing and drops nothing:
  - when a person of the talk-over voices the app's bound (HEARING-21) after it arrived. A new hold
    then stands, Held at once with a new `id` and the same `place`, decided as the first (HEARING-30's
    going on by itself included), and the call answers `not_interrupted`;
  - when a later choice for the same `id` replaces it, which answers it `not_interrupted`; a later
    choice told too few changes is refused `stale` and the waiting one stands;
  - at a `stop_speaking` with the id or a new window's generation, which act as at any hold. A waiting
    continue then answers `not_interrupted`, a waiting `speak` `stopped`;
  - at the member's pause or end, or the place's end, answering `not_active`.

  A runner's cancelled call changes nothing at the app.

  A shorter voice reaches the agent only as its line. A runner drops nothing it holds on a
  `not_interrupted` that answers a choice. It reads the window:
  - a hold with a new `id` is decided as the first;
  - the same `id` still standing means a later choice of its own for that hold waits or plays, or an
    earlier choice of its own played, so it decides nothing;
  - HEARING-179: (A) no hold means the hold ended (a stop, another member's `speak` or a new
    window's generation), so there is nothing to decide; HEARING-165 and HEARING-176 say what the
    app's answers drop.

  After `stale` it decides the same `id` again, told what was said since.

  It refuses `not_active`, or `not_interrupted` when no hold or another one stands. The fade and the
  resume belong to the app's speech service. A hold that goes on by itself (HEARING-30) plays the
  same way, with no call and no answer. `agents.floor` decides what plays on, when a choice plays,
  when it is stale and when it is void, the app proves the fade and the
  resume, and its bound after a choice for a person already speaking at it (`voice_went_on`), which
  it names deferred until its speech service reports it.

- HEARING-32: (L+A) An app that runs the voice loop gives its hearing, besides each finished
  line, every change of the partial speech at the place as `PartialsChanged`: one `PartialSpeech`
  per person other than the agent whose finished line it would give (HEARING-1, HEARING-4), in the
  order they started, empty when nobody speaks, whether or not the agent answers. The app gives a
  person's partial only once their voice has lasted its bound (HEARING-21), so a shorter voice reaches
  the loop only as its line. A person's finished line comes before the change that drops that
  utterance's partial. The loop holds its answer itself and reads neither `talked_over` nor
  `interrupted`, which stay the member wire's hold for a runner outside the app: while it answers (the
  reply written or spoken), the first partial of an utterance that began during the answer stops the
  playing sentence (`VoiceOut.pause`) and starts no other. An utterance that began before the answer
  never stops it. `pause` stops the sound as HEARING-30 stops a playing sentence and returns the code
  points every listener heard. The loop runs it in a task of its own, so hearing goes on, and opens
  the hold decision only once it has returned. The decision is told the place (`told_hold`): the part
  heard and the rest, nothing heard, or the whole sentence when the app cannot tell, and the sentences
  written and not started. A person who starts while the hold stands joins its talk-over. For a talk-over that held a
  word (`has_words`, in a partial or a line of one of its people, also after that person's partial
  went), a decision opens once the sound has stopped and every turn of the answer has been read to
  its end or closed (the held turn's `maxDurationSeconds` bounds that wait), while the talk-over may
  still speak. So two model calls of one hold are never in flight. It gets the talk so far, the
  lines heard since, the place with what was unsaid and what the talk-over's people are
  saying (`told_hold`'s `talked_over`), and its reply's first round chooses one of HEARING-33's ways: `[continue]` alone, read at the
  round's end, resumes the stopped sound and the rest plays; `[continue]` followed by words, read at
  the first word, says those words instead of the held sentence's rest, then the sentences that
  waited play; `[finish]` resumes it and drops the rest; `[silent]` stops; speech replaces the rest.
  A `[continue]` whose turn fails before its round ends goes on. Words after `[finish]` or
  `[silent]`, and every round after one whose opening was read, say nothing; anything else, a
  failed decision or none drops the rest and nothing more is said.

  The loop's choice carries the count its decision was told: when the talk-over said new words
  since, `[silent]` included, the floor refuses it (`Stale`).

  A choice that plays something then waits as HEARING-31 says; the loop takes its steps in the
  step of the hearing event that ended the talk-over, before the next event is heard. `[silent]` stops at once; a failed or
  unreadable decision drops the rest at once. On the member wire, a person counts as beginning after the
  choice by the order of events: an utterance whose audio began just before the choice but whose
  start reaches the app after it is voided at its first partial, a little early; the snapshot
  stand-in leans the same way, which errs toward deciding again.

  A talk-over none of whose people's partials and lines held a word opens no decision: once the
  sound has stopped and the newest `PartialsChanged` is empty, the loop goes on with what the hold
  holds, the stopped sound and its rest, also after a voided choice; it reports
  `HoldEnded(went_on)`, and its next decision is told so (`told_went_on`). A fresh utterance holds
  again. No timer ends a hold. The agent's own voice is kept out by the app's audio path; the loop does not test partials for
  echoes. A person whose question the speech service splits into two finals wakes the agent on the
  first and holds it on the second, so the first model call is spent for nothing and the hold
  decision waits for that reply to be written. the
  app proves its partials and its `pause` and `resume`.

- HEARING-33: (L+A) At a hold the agent is told where its sentence stopped and what waits
  (`told_hold`, HEARING-30's `place`), and the people's words reach it as their partials and lines.
  It chooses one of five ways back, the same in every app, and `agents.floor` carries out each
  (`HoldEnding`): go on at the place (`continued`: the loop's `[continue]` alone, the wire's
  `continue_speaking`); finish only the sentence and stop (`finished`: `[finish]`,
  `continue_speaking` with `finish`); a short own line and then go on (`said_then_continued`:
  `[continue]` followed by words, `speak` naming the hold with `keeps_queue`); say something else
  instead (`answered`: speech, `speak` naming the hold); stop (`stopped`: `[silent]`,
  `stop_speaking`). Every runner decides a hold from its first word on, while its talk-over may still
  speak, and decides again with what was said since when people speak on:
  a runner of the member wire from an `interrupted` without `wordless`. The choice
  plays only as HEARING-31 says. A bare go on continues exactly where every seat heard it to; any other form, a
  part anew or a bridge, is the agent's own words, and no form follows from the interruption by
  itself. Without a choice nothing more is said, except a hold whose talk-over held no word, which
  goes on by itself (`went_on`, HEARING-30). A runner's member client sends `finish` only to an app
  whose `continue_speaking` declares it, and otherwise answers `not served` and sends nothing. It
  leaves `keeps_queue` out of a call to an app whose `speak` does not declare it, listing the tools
  first; the queue then answers `stopped`. It leaves `told_changes` out of a call to an app whose
  tool declares none, once the tools were listed, and does not list them for it. an app
  proves that it serves `finish` and `keeps_queue` where it declares them.

Decided by the head.

- HEARING-200: (L+A) The voice loop's `talked_over` holds what the talk-over's people are saying
  and the last words of each whose partial went without a line, at every hold decision, through a
  voided choice.

- HEARING-201: (L+A) Such last words go with that person's next line, their next partial holding a
  word, or the hold's end; they silence no later line. A line repeating a told standing partial
  wakes nothing.

- HEARING-202: (L+A) While a choice waits, a talk-over person's first partial, or changed words of
  a person speaking at the choice, stand for their voice going on: the choice is void (`Held`).

- HEARING-203: (L+A) A hold decision is discarded when its choice is `Stale`, its waiting choice
  is voided or it closes before its choice. Its turn closes and nothing of it is carried out.

- HEARING-204: (L+A) A decision told too few words whose choice has not come closes once nobody of
  the talk-over speaks, unless a tool of it has started.

- HEARING-205: (L+A) HEARING-32's opening while the talk-over may still speak is the first
  decision's. After a discarded one the next opens at the same place only once nobody of the
  talk-over speaks, told every line since.

- HEARING-206: (L+A) One unbroken talk-over costs at most two decisions. A hold costs at most one,
  plus one per time all its talkers fell silent and per line with new words while none spoke.

- HEARING-207: (L+A) A hold decision's tool starts only once nobody of the talk-over speaks and the
  decision was told every word of its people, or once its choice is carried out.
  Their new words before its choice close the waiting decision.

- HEARING-208: (L+A) A call beside a choice follows it: it starts once the choice plays, also after
  a line meanwhile, never when voided. After a choice is carried out its tools run to their end.

- HEARING-209: (L+A) New words after a handler ran may discard its decision, and the next may call
  the tool again. The app makes the effect safe to repeat or gives it as an act line.

- HEARING-210: (L+A) An act line counts no words of a talk-over and ends no utterance, whoever's
  name it carries. Any other line under a person's name is that person's.

- HEARING-215: (L+A) A line of a person who never joined the talk-over with a partial stops no tool
  and discards no choice. It reaches the next decision as a line.

### Where a held sentence stops, in numbers

Decided by the head.

- HEARING-196: (L) `stop_times` and `code_points_heard` (`agents.member`) evaluate HEARING-73 to HEARING-76 and
  HEARING-92 to HEARING-94 for every app, in whole milliseconds from the sound's first sample.
- HEARING-214: (A) The app rounds its times to the nearest millisecond, compares the stops with its own clock and carries
  the stop out.
- HEARING-197: (L) The remainder runs to the end of the last word once the sound has finished and the words of every
  voice sentence are proven, else to the end of the finished sound.
- HEARING-211: (L) A sentence whose next word end is its last word's plays to its end, however long that word is:
  nothing but silence follows it.
- HEARING-198: (L) The word ends that have arrived count while the sound still streams. The next stop lies after the
  played time, never at it; past the last known end the sentence stops at once.
- HEARING-199: (L) A word that ends exactly at the place counts as heard. At place 0 nothing was heard, with or without
  word marks.
- HEARING-212: (L) A place past the known ends cannot be told until the sound has finished with every word proven.
- HEARING-213: (L) When the last heard word ends the sentence's text, `heard_to` is the end of the word before it, and
  absent when there is none.

## One agent at a time

Ruled by the operator.

- HEARING-160: (L+A) One agent speaks at a time at a place. The answer that arrives first is spoken;
  the other is never heard, and its agent thinks again once the speaker has finished.

- HEARING-180: (A) Where two have started all the same, one goes on and the other ends. Everyone
  may still think at any time.

Decided by the head.

- HEARING-162: (L+A) A `speak` is refused `taken`, and nothing of it sounds, while another member at
  the place is Speaking or Stopping (HEARING-69 to HEARING-71), or is Held and keeps the place
  (HEARING-163).

- HEARING-181: (L+A) Any other `speak` takes the place at once, before its sound is rendered, so the
  first call the app handles speaks.

- HEARING-182: (L+A) `taken` answers at once, after every refusal the app knows at the call:
  `not_active`, `too_long`, the refusals of the member's own hold and the app's own limits.

- HEARING-183: (L+A) A refusal only the voice knows (HEARING-23) comes after the take and frees the
  place. No person and no member alone at a place is ever refused `taken`.

- HEARING-163: (L+A) A Held member keeps the place while a person of its hold's talk-over speaks,
  while the hold is wordless, while a choice of it waits (HEARING-31) and while a sentence of it
  renders.

- HEARING-171: (L+A) Otherwise it gives way: another member's `speak` that takes the place ends the
  hold in the same change, as the held member's `stop_speaking` without id would (HEARING-133), with
  no `went_on`.

- HEARING-172: (L+A) A later choice that names the hold is refused `not_interrupted` (HEARING-136).

- HEARING-173: (L+A) `stopped` also answers when another member's `speak` ends the hold (HEARING-15,
  HEARING-16), and `taken` is never written as a line (HEARING-25).

- HEARING-164: (L+A) The place is free when no member at it is Speaking or Stopping and none is Held
  and keeps it. `agents.floor` reads this from the members' floors; no timer runs.

- HEARING-174: (L+A) It falls free in the change that leaves its speaker Silent: the end of its last
  sentence, a refusal or failure that leaves nothing to say, or the member's end or lapsed lease
  (HEARING-15).

- HEARING-184: (L+A) A stop or pause frees the place at once, or, where it drops a started sentence,
  once that sentence has ended (HEARING-178).

- HEARING-175: (L+A) Between two sentences of one answer it is free unless the next one already waits
  or renders; if another member's `speak` comes first, the answer's next `speak` is refused `taken`
  while that member keeps the place.

- HEARING-165: (A) A runner whose `speak` is refused `taken` drops its unsent sentences for the place
  and sends no further sentence that turn wrote. The agent's next turn there comes from the next
  line or from HEARING-188.

- HEARING-176: (A) What waited behind a hold another member's `speak` ended drops at the app's
  answer: `stopped` if queued (HEARING-173), `taken` if sent while that member keeps the place
  (HEARING-162). After either, the runner sends no further sentence that turn wrote.

- HEARING-192: (A) A sentence sent only after that member has finished is spoken like any other
  (HEARING-175).

- HEARING-166: (A) The app awaits nothing between the check of the member's own refusals and the
  take, nor between a render's end and its sentence's entry. It decides over all floors of that place
  and no others, in one process (HEARING-12).

- HEARING-185: (L+A) An app that answers `taken` states `place_floor` in each member's window:
  `taken` while another member there keeps the place (HEARING-162), else `free`. `agents.floor`
  decides both from the same floors.

- HEARING-191: (L+A) The speaker itself reads `free`, except after a take that dropped another
  member's started sentence: it reads `taken` until the app has reported that sentence ended
  (HEARING-178).

- HEARING-186: (A) A read states the value the place's floors give as the window is read. Absent,
  the app states nothing and HEARING-188 never applies.

- HEARING-187: (A) The app signals the window of each member whose `place_floor` turns `free`
  (HEARING-11, HEARING-164). A line the freeing change yields is readable no later than `free`. The
  turn to `taken` needs no signal.

- HEARING-188: (A) An agent whose turn answered a line and was refused `taken` gets one more turn
  once a window read begun after the refusal states `free`, unless a line gave it a turn since that
  refused turn began.

- HEARING-189: (A) Such a turn earns no further one when it is refused `taken` too, and its claim
  ends with the member's stay or pause, so no two agents wake each other without a line. The runner
  proves both rules.

## When the voice fails

Ruled by the operator.

- HEARING-24: (A) The app sets the window's `voice_state` for the member at that place:
  `unavailable` while the app's own voice has failed there, so that a `speak` would not be voiced for
  that reason, and `available` while it works; it signals each change per HEARING-11, and a runner
  then starts a written turn instead of a spoken one. A social reason (speaking switched off, a
  missing consent) or a limit of the app never changes it: there `speak` still refuses `unavailable`,
  and a runner never writes on its behalf. The app sets `available` again as soon as the voice works;
  how it learns that is its own. An absent `voice_state` states nothing, and a runner then behaves
  as without the field.

- HEARING-25: (A) When the app cannot voice a sentence for a failure of its voice before the
  sentence starts to play and the place has a chat, it posts the sentence there at its turn as the
  member's written line, which enters every window with `spoken` false, and `speak` answers
  `Written`. Without a chat it refuses with `unavailable`. No other refusal is ever written: not
  `not_active`, `stopped`, `held`, `not_interrupted` or `stale`, not a refusal of the sentence's own arguments (`too_long`,
  `language_unavailable`, `style_unavailable`), and not a social reason, such as speaking switched off
  at the place or a missing consent, which answers `unavailable`. A failure after `Spoken` was
  answered is a cut sentence (HEARING-16), never a written line.

- HEARING-26: (A) The app logs one line when the member's voice at a place turns `unavailable`
  for a failure, once per outage for that member at that place, the first fallback included: a closed
  reason code and the place, never the sentence, a token or the voice's name. It logs nothing more
  while the voice stays `unavailable`; the next turn to `unavailable` after `available` logs again.

## Who was there

Ruled by the operator.

An app that gives the member the party fields of its records
(`agents.member`) states them by these rules. A host proves this
section's rules by running `agents.conformance`'s `PlaceScenarios`
([connector.md](connector.md#the-host-suite)), whose scenarios cite the rules they prove.

- HEARING-34: (A) A line's `audience` lists the parties the app has positive evidence reached, as
  the sound or the text arrived at their seat; it is never filled from who was merely at the place,
  so it errs only narrow.

- HEARING-167: (A) A line's `by` is its speaker or doer and is within the line's `audience`
  wherever the line carries one.

- HEARING-168: (A) A person's partial in `talked_over` carries `by`, `audience` and `present` as a
  line does, all three or none.

- HEARING-169: (A) The app reads the `audience` of a sentence, and so of its line, from the seats
  that heard the sentence (HEARING-16).

- HEARING-35: (A) The window's `present` lists whom the member's next output reaches, the member
  included: a seat that waits to resume stays, and a party leaves only when the app knows nobody of
  it can hear or see the place.

- HEARING-156: (A) A line's `present` lists the parties at the place as the line enters, as
  HEARING-35 counts them, except every party that came after its words began, even the member. Its
  speaker is always in it.

- HEARING-157: (A) The words begin at the utterance's `began_at` (HEARING-5), at the start of the
  playing that yields a sentence's line, or when a written line is sent; an earlier moment may stand
  in, never a later one.

- HEARING-158: (A) A line whose `audience` and `present` the app does not stamp carries `by` alone,
  leaving both unknown to the reader, or none of `by`, `audience` and `present`.

- HEARING-170: (A) A `present` the app cannot stamp as HEARING-156 and HEARING-157 say names fewer
  parties, never more.

- HEARING-159: (A) A person's partial carries the `present` its line would carry if it entered now: a
  party that comes while the turn stands is never added.

- HEARING-36: (A) A join changes the window: when a person or an agent is seated at the place, the
  app adds the party to the window's `present` in the same change that seats it and signals it per
  HEARING-11, so a member that waits for the place wakes and reads the new `present`. A leave
  follows the same way, once HEARING-35 lets the party go.

- HEARING-37: (A) The window's `generation` changes with every stay of the member at the place,
  and a window `generation` never repeats across the member's stays at that place. A stay runs
  from the member's seating at the place, by an accept or by a tool that enters a place, until it
  leaves or is sent away; a reconnect is no new stay. The app mints the window's `generation` as a
  random token or reads it from a durable count, never from a count kept in memory, since a restart
  would repeat it. Inside a stay the window's `generation` may still change where it does today, at
  a new run of `seq`. The lease's generation is another fact and is no part of this rule.

- HEARING-146: (A) A view's `audience` lists whom the app shows the place's state to now or on their
  return, every seat at the place included, a seat whose connection dropped and that waits to resume
  too.

- HEARING-147: (A) A line that a relayed call of the member produced, once the guard passed it,
  carries `origin`: that member as an agent party, the verified caller, never a party named by the
  call's arguments or meta.

- HEARING-148: (L+A) A member that is no agent account of the realm is given none of the party fields
  of a record, `origin` included, so a person's own agent never learns the account ids of the people
  it hears.

- HEARING-149: (A) An app's answer to a relayed call of one of its `at_place` tools that passed the
  guard tells its `AnswerParties` (KEEP-18), never none.

- HEARING-150: (A) A view's `audience` is not narrowed to whom a delivery reached, as a line's
  `audience` is (HEARING-34).

- HEARING-151: (A) The app's gate answers `Caller.agent_account` true exactly when the verified access
  token's `groups` claim holds the realm's agent group.

- HEARING-152: (L) The person front gives every caller that is no agent account each record through
  `without_parties`, and refuses its relayed call `not_an_agent_account` (KEEP-7).

- HEARING-153: (A) When such an answer shows the place's state, its `present` is the window's
  `present` as the answer is made, and its `audience` is whom the app shows that state to
  (HEARING-146).

- HEARING-154: (A) When such an answer shows neither the place's state nor any person, both its sets
  are empty.

- HEARING-193: (A) A line that carries `origin` carries `origin_reference` when the one call that
  produced it carried a `reference`: that value, unchanged. Every other entry carries none.

- HEARING-194: (A) The line a `speak` sentence yields, whole, `cut`, continued after a hold or
  written, carries the `origin` and `origin_reference` of the `speak` call that sent the sentence. A
  `continue_speaking` call stamps no line.

- HEARING-195: (L+A) `origin_reference` is a party field: a member that is no agent account of the
  realm is given none (HEARING-148, HEARING-152).

A reference means something only under its line's `origin`. The same characters on a line of another
origin name nothing, so a runner resolves one among that origin's own calls alone, and a copied or
guessed one gains nothing. An entry that several calls produced together, or none, carries neither
`origin` nor a reference ("the one call" in HEARING-193). A line one relayed call produced carries
both even when it tells nobody's act: `by` says whose act a line is, `origin` whose call produced it.
An app keeps a reference with its line's `origin` stamp and nowhere else: it goes when the line goes
or loses its `origin`, and a kept item keeps its sets (KEEP-21) and no reference.

## What an app supplies

Ruled by the operator.

- HEARING-18: (A) The library owns no sound, no camera, no speech client, no token, no switch and no mark. An
  app supplies:

  - its rule for who may hear whom, and every `allow` and end that follows from it;
  - the finished utterance with its `began_at` (HEARING-5);
  - the sound, the speech client, and the verified identity of the speaker;
  - the switch and the ear mark, from the shared design kit, with the mark showing `sensing`;
  - the window, its `seq`, its append and the signal (HEARING-11);
  - each sentence's sound and answer and the moment it joins the order (HEARING-17), the voice
    state, the written fallback and its log line (HEARING-14 to HEARING-17 and HEARING-24 to
    HEARING-26);
  - the talked-over record with the partials, the stop and the style (HEARING-21 to
    HEARING-23), the sound of a hold and its place, the hold's id and window, and the carrying out of
    the steps `agents.floor` decides for the hold, the continue with its `finish`, a `speak` with
    its `keeps_queue`, `wordless`, `went_on` and the end of a hold whose talk-over held no word
    (HEARING-30, HEARING-31 and HEARING-33);
  - for the voice loop, the partial at a lasting voice, and the stop and resume of its sound with where
    it stopped (HEARING-32);
  - the party fields of its lines, partials, window and view, and the window's `generation` of each
    stay (HEARING-34 to HEARING-37);
  - what seeing needs of it (HEARING-19); and
  - its privacy text, which states what is heard and seen and its legal basis.

- HEARING-155: (A) An app also supplies a view's `audience` (HEARING-146, HEARING-150), the `origin`
  of a line a passed relayed call produced (HEARING-147) and the answer parties of a relayed call at
  a place (HEARING-149, HEARING-153, HEARING-154).

- HEARING-190: (A) Of who was there, an app also supplies what HEARING-156 to HEARING-159,
  HEARING-167 to HEARING-170, HEARING-193 and HEARING-194 ask of it.

- HEARING-178: (A) For each `speak` an app supplies every floor at the place and carries out a
  given-way hold's drop (HEARING-163). To the place a member stays Speaking until the app reports
  its dropped started sentence, soundless too, ended (`sentence_ended`).

## Owners

Ruled by the operator.

- HEARING-19: (L+A) Every app the standard covers follows these rules, so that who may hear or
  see whom works the same in each. This file owns the rules; the shared design kit holds the
  switches and the marks. The standard covers every fleet app that lets an agent with an account of
  its own hear or see people at a place; an app that does adopts it with the release of this
  library's part. Seeing is the second sense: an agent sees a person only as one still picture it
  asks for through a tool of the app, which returns the picture as the `image` of its `ToolOutcome`
  for the agent's own model to read in that turn
  ([connector.md](connector.md#the-tool-contract)). The app records the person's see switch with
  `allow` and `Sense.SEEING`, apart from hearing: one switch never moves the other, and every end of
  HEARING-7 ends both. Nobody is seen before a seeing `allow` is recorded, and the app records none
  when a member joins, so the switch starts off for every member, the person's own agent included,
  each time it joins a place; a request to see that the switch does not allow answers a refusal and
  no picture. The app owns the rest: its seeing tool, the capture and what it captures, its bound on
  pictures, the mark at each picture and how long it holds a picture. The library keeps a picture only
  in the turn that reads it and writes it to no log record.

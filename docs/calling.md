# Calling an agent

The rules by which a person calls an agent to a place and sends it away, the same in every
app. Read it when you build or change an app's control for this, or write a test for it: a test
cites a rule by its ID, such as `CALLING-9`. The mechanism the rules ride on (the standing, the
invitation, the lease, `accept_invitation`) is in [connector.md](connector.md#the-member-module).

Each rule is marked **L** when this library's tests prove it, **A** when each app
proves it, and **L+A** when both do. `agents.conformance`'s `CallingScenarios` and
`TurnStateScenarios` are a shared part of an app's proof, not all of it
([connector.md](connector.md#the-host-suite) says what they prove and leave out).

A **place** is where an app seats an agent as a member; a **person** acts through the app's page;
the **owner** is the person an agent works for; the **inviter** is the person who called it.

## Who is offered which agent

Ruled by the operator.

- CALLING-1: (L+A) An agent is offered only if it has an account of its own and holds an open listen,
  on any pod of the app, that covers the app's standing. The lease keeps an agent at a place it
  holds; it does not make the agent offered. An app asks the library with `await
  ResourceChanges.listens_to(principal, STANDING_URI)` or `await listeners(STANDING_URI)`, and learns
  of a change from the `listening_changed` and `listening_resynced` callables it passes to
  `ResourceChanges` ([connector.md](connector.md#the-standard-path)).

- CALLING-2: (L+A) An agent is offered at a place only while its owner is present there by the app's
  rule.

- CALLING-3: (L+A) A person is offered an agent only if they are present at the place and may call
  for its owner (CALLING-19). The list rests on the view's groups (CALLING-17), and the call reads
  them fresh (CALLING-21).

- CALLING-4: (L) An agent is not offered at a place where it is invited or already joined, nor at a
  place that has no room for it.

- CALLING-5: (L) While an invitation is open, only its inviter sees the agent, as inviting.

- CALLING-25: (A) An agent's runner holds a listen on an app's standing only while it answers
  invitations to that app's places, by accepting or declining them.

## Calling

Ruled by the operator.

- CALLING-6: (L+A) The invitation is the app's. It is bound to its inviter and to the owner's
  presence, and it expires `INVITATION_SECONDS` (`agents.member`) after the app opens it. The agent
  side reads the invitation's `expires_at` and never that value. Bound to the owner's presence, an
  open invitation ends with the outcome owner away (CALLING-14) when its owner leaves the place by
  the app's presence rule (CALLING-2). An owner whose seat lost its connection and waits to resume
  has not left: an accept then is refused with `sponsor_away` (CALLING-7).

- CALLING-7: (L+A) The agent's accept is checked by the app: the invitation still stands (id, epoch,
  expiry), the owner is still present, and a seat is free (CALLING-32). The place then becomes
  active or the accept is refused with a code of `AcceptInvitationRefusal`. An accept of a standing
  invitation refused with `two_seats`, `sponsor_away` or `busy` ends the invitation as a decline does
  (CALLING-30) and the call without a seat: the inviter's row shows the outcome `agents.calling` maps
  from the code (CALLING-14, CALLING-24): owner away for `two_seats` and `sponsor_away`, busy for
  `busy`, and no refusal. A `stale_invitation` refusal changes nothing.

- CALLING-8: (L) An invitation that runs out unanswered ends the call without a seat: the inviter's
  row shows the outcome no answer (CALLING-14), and no refusal. An invitation that is still open ends
  no call. A runner that lets an invitation run out instead of declining it stays valid.

- CALLING-53: (A) The app shows an accept's keep period, with the AI mark, at the place while the
  agent is there, so people know it before they speak. An accept without one says the runner names
  none; the app invents none.

- CALLING-69: (L) An accept may carry `keep_days`, how many days (1 to `LARGEST_KEEP_DAYS`) the
  runner keeps what the agent remembers. Only an app
  whose `accept_invitation` declares it gets it.

- CALLING-32: (A) An agent takes a seat at a place as a person does: the place takes agents up to its
  own seats, counted with the people's, and the app sets no limit of agents apart from that, neither
  per place nor per person who brings them. How an app protects its own server stays the app's and
  never reads as a place limit.

- CALLING-29: (L+A) An agent's runner that is at its own limit of how many places it may be in at once
  declines an invitation at once with `decline_invitation(place, invitation, epoch, reason)` and the
  reason `busy` of `DeclineInvitationReason`. The runner alone decides that it is at its limit; the
  app never computes it and does not check the reason.

- CALLING-30: (L+A) The app checks a decline as it checks an accept's invitation: it is that member's
  invitation and still stands (id, epoch, expiry). A decline of one that no longer stands is refused
  with `stale_invitation` of `DeclineInvitationRefusal` and changes nothing. A standing decline ends
  the invitation at once, as its expiry does and without raising the epoch: the app takes the
  invitation from the agent's standing, signals the standing, and the row shows its outcome
  (CALLING-31), then is offered again.

- CALLING-31: (L+A) A standing decline ends the call without a seat: the inviter's row shows the
  outcome busy (CALLING-14), mapped from the decline's reason (CALLING-24), and no refusal. A declined
  agent may be called again; the app adds no wait of its own before a new call, and the outcome's
  duration from CALLING-14 still applies.

## Who may share a place with an agent

Ruled by the operator.

A person's choice to share places with agents, and her separate switch for what she stands at to be
public, are platform's; one list holds them, with the realm's agent accounts, and `agents.sharing`
reads it. A person unset counts as no.

- CALLING-54: (L) "An agent" in these rules means a realm agent, with an account of its own in the
  realm; two never refuse each other. A person's own assistant carries her principal and counts
  as her.

- CALLING-55: (L) The agent stays offered (CALLING-4 holds): its row's offer carries the refusal and
  a press shows its token (CALLING-14).

- CALLING-60: (L) A call is refused with `not_everyone_agreed` while someone present is not known
  yes, after the present and member checks and before the agent's seat; a repeated call by the same
  inviter too.

- CALLING-61: (L) An agent's accept is refused for the same reason, after the stale test and before
  the owner and the seat, and ends the call as not everyone agreed, shown on the inviter's row.

- CALLING-62: (L) The inviter's reason names no one: the control's token `not-everyone-agreed` says
  only that someone there said no or has not said yes.

- CALLING-63: (L) With no valid list a call is refused with `no_sharing_list`, which
  `agents.calling` maps onto the control's token `try-again`.

- CALLING-64: (L) With no valid list an accept is refused with `no_sharing_list` and changes
  nothing: the invitation stands, a later accept on a valid list may seat the agent, and a lapse ends
  the call as no answer.

- CALLING-56: (L) A list that is missing, expired, of an unknown version or malformed is unknown,
  not no: it refuses a call and an accept and closes a place.

- CALLING-65: (L) A list that is not valid never erases: only a valid list that omits a person is
  her no.

- CALLING-57: (A) The app knows a realm agent at its place from how it seated it, by the agent's
  verified account, never from the list, so a missing list hides none; `agent_accounts` serves only
  for parties the app did not seat.

- CALLING-66: (A) Where a realm agent sits, the app refuses a seat to a person not known yes and
  tells her why with a link to her switch, or, under no valid list, that agents are unavailable.

- CALLING-58: (A) The app refuses the entering tool of a realm agent where such a person sits.

- CALLING-59: (L+A) An item is public only while `agents.sharing.is_public` holds over its wide set:
  every person it stands at said yes and switched public on. An empty set is public, `None`
  (unknown people) never.

- CALLING-67: (A) The app asks `agents.sharing.is_public` when it publishes and at every public
  view.

- CALLING-68: (A) An app supplies the admission of everyone present, CALLING-60's fact, among the
  facts `agents.calling` decides on (CALLING-22).

## Reading the sharing list

Decided by the head.

The people-sharing list's format is platform's, and its numbers are the format's.

- CALLING-70: (L) The reader fetches the list from the address the app's configuration names at
  least every 5 seconds, and refuses a list whose `valid_until` lies more than 60
  seconds past its fetch.

- CALLING-71: (L) A fetch that fails keeps the last good list, which becomes unknown at its
  `valid_until`. Before the first good list there is none.

- CALLING-72: (A) An app that adopts the admission names the list's address in `SharingSource`,
  passes the issuer it verifies tokens against, runs one reader per pod in its lifespan and decides
  admission only from `current()`, with its own `now`.

- CALLING-89: (A) An app that keeps an agent's seat over a restart judges no stay, admits nobody and
  shows no seat or window while the reader `awaits_first_list`; a send-away still takes effect
  (CALLING-10). The first valid list then judges every stay.

- CALLING-90: (L) `awaits_first_list` is true until the reader has held its first valid list and
  never again in that process, so a list lost later closes the place (CALLING-56).

## Sending away

Ruled by the operator.

- CALLING-9: (L) A person present may send away an agent that holds the place when they may call for
  its owner (CALLING-19, read fresh at the send-away) or hold a right the place's own rules give.

- CALLING-81: (L) An agent is sent away whether or not its owner is present; the person who sends it
  away is present at the place, the owner included.

- CALLING-10: (L+A) A send-away takes effect at once and at any time, mid-activity included: the app
  takes the place from the agent's standing, raises the place's epoch, signals the standing and
  tells the place's people. The agent's runner finds the place absent and ends its turn there.

- CALLING-11: (A) A place that cannot go on without the agent pauses with the agent's seat open.
  What pausing and resuming mean there is the app's.

- CALLING-12: (A) An agent that was sent away may be called again at once.

- CALLING-13: (A) When an agent leaves a place without being sent away stays each place's own rule.
  The standard neither requires nor forbids that an agent leaves with its owner.

- CALLING-26: (A) A place inside another app's place is independent of it: sending an agent away
  from one leaves it in the other. Its standing names the other place as its `parent`
  (CALLING-27).

- CALLING-27: (L+A) An app whose place lies inside another app's place sets `parent` on the standing
  of its place, from the invitation on, and keeps it unchanged while the member holds the place, so
  a runner can read it before it accepts.

- CALLING-28: (L+A) `parent.app` is the parent app's MCP resource URL, taken from the app's own
  setting, and `parent.place` is the `PlaceRef` the parent app uses, taken from the page that called
  the agent, so untrusted. A runner matches a parent by equality of the normalised URL and of the `PlaceRef`
  against a place it holds, and a parent that matches none counts as none. A parent grants no right.

## What the person sees

Ruled by the operator.

- CALLING-14: (L+A) The control lists each agent in one of three states: available (the person may
  call it), inviting (no action) or here (the person may send it away). Inviting shows no deadline.
  A call that ends without a seat shows its outcome (no answer, busy, owner away) on the inviter's
  row for a time the shared kit owns, then the row is available again. A refusal above the rows
  answers only a refused press.

- CALLING-15: (A) Neither calling nor sending away asks for confirmation or counts down: the tap is
  the act.

- CALLING-16: (L) An agent is listed as here only for a person who may send it away, by CALLING-9.
  To everyone else it shows only at its seat in the place, with the AI mark.

- CALLING-17: (L+A) The control shows to a person present who is in any owner's group or holds a
  place's send-away right, and to anyone for whom it lists an agent.

- CALLING-82: (A) When the control lists no agent, it shows one sentence that no agent can be
  reached, and no reason per agent; that holds only when no agent can be reached.

- CALLING-83: (L+A) When the place has no free seat (CALLING-32), `agents.calling` sets the
  control's `full`, whether or not an agent is offered, and the control says the place is full
  instead.

- CALLING-84: (A) The app decides whether to show the control from the groups its session carries,
  or from one read of the person's groups when the view is built, and the place's rights.

- CALLING-85: (L+A) The groups are never read per render; only the act reads them fresh
  (CALLING-21), so a person whom a stale view shows the control is refused at the act as not
  allowed.

- CALLING-18: (A) The control stands at the place itself, at the same position whether or not the
  place lies inside another app's page. No app fetches an agent into another app's place.

## The turn state

Ruled by the operator.

- CALLING-33: (L+A) A runner states, for each seat it holds, whether its turns there answer, and
  whether a turn is running, with `set_turn_state(place, stopped, thinking)` (`agents.member`); a
  statement carries `thinking` or `stopped`, never both:

  - When a turn starts at a place, it states `thinking` there (CALLING-48).
  - After each turn end at a place, it states none if the turn answered, else the turn's
    `StopOutcome` from `outcome_of_stop`. It may leave out a statement that repeats the last one the
    app accepted at that seat in this run; a `thinking` statement is never that last one, so a turn
    end always follows it with a statement. A new seat at the same place starts with nothing stated,
    for the runner and the app alike. Statements at one seat are made in order, and a seat whose
    turn is running is left to that turn's end, apart from the `thinking` statement that turn began
    with.
  - A runner that has stated nothing at a seat since it started states after its first turn end
    there. So a restarted runner states none after its first answered turn at each seat. A value
    stated before the restart stays until the runner's first statement at that seat, or until the
    seat ends.
  - A `busy` stop is stated like any other.
  - Once it has stopped taking turns in an app where it holds seats (suspend or backoff), it states
    `unavailable` at each of them where the app still answers; it may wait before doing so (for
    example until a backoff reaches its cap), so a blip that recovers on its first retry need show
    nothing. Once a full pass of standing, accepts and windows goes through again, it states at each
    held seat what its last turn end there in this run called for: that turn's outcome if it
    stopped, none if it answered or there was none.
  - It states no cancelled turn (apart from ending its thinking, CALLING-48), and no other failure
    of its own calls. A cancelled turn is no turn end: the last turn end at that seat stays the one
    before it.
  - An app that does not serve the tool answers an unknown tool. A refused or failed statement is
    logged, and the runner goes on.



- CALLING-34: (A) The app checks that the caller holds a seat at the place, active or paused, or
  refuses with `not_held`. It keeps the last stated value for that seat alone, drops it when the seat
  ends, and keeps no other state about it.

- CALLING-35: (A) With a value stated:

  - Everyone at the place sees the same thing: beside the agent's name, wherever the app draws it
    (seat and here row alike), the kit's one turn-state part shows the mark and the outcome word. No
    viewer gets a different view.
  - The app passes the stated value to that part and draws nothing of its own for it.
  - With nothing stated, the part shows nothing extra. The display asks nothing of the realm.

- CALLING-36: (A) A runner that cannot reach the app states nothing. It is shown by the lease and the
  offer (CALLING-1, "The lease" in [connector.md](connector.md#the-standard-path)). An app infers no
  failure from silence or from timers. An app that admits a member's calls but fails them keeps the
  seat unmarked; that is the app's own failure, not this rule's.

- CALLING-48: (L+A) `thinking` states that the member's model is working on a turn at the seat. A
  runner states it when a turn starts there; the turn's end statement (CALLING-33) ends it. A turn
  that is cancelled ends it too: the runner states what the last turn end at that seat called for in
  this run, none if there was none. A runner that dies before it ends the thinking leaves it to the
  app's cap (CALLING-49).

- CALLING-49: (A) The app keeps `thinking` as the seat's stated value (CALLING-34), so the next
  statement at that seat replaces it. It shows the thinking from the statement until the member's next
  speak or gesture at that place, its next `set_turn_state` at that seat, or a cap the app chooses,
  which keeps a runner that died from leaving the member thinking for ever. `thinking` is no outcome:
  the mark and word of CALLING-35 show none for it, and the app shows it as its own working state. The
  app never infers it from heard lines or from timers.

## The look

Ruled by the operator.

A **look** is how an agent appears at a place: a 3D figure or a picture a video service renders. In
`agents`, "look" means only this. A **room** is an agent's own surroundings, one static 3D file that
figure draws behind a figure look in every framing. In `agents`, "room" in a look means only this.

- CALLING-41: (L+A) An accept may carry `looks` (`agents.member`), the agent's looks, at least one,
  first choice first: a figure look `{kind: "figure", url, sha256, gestures, room}` or a video look `{kind:
  "video", name}`, the name 1 to 64 ASCII letters of either case, digits, `.`, `_` or `-`. At most one
  look is a figure and no video name stands twice. A figure's, a clip's and a room's `url` and
  `sha256` have the form the record checks ([the member module](connector.md#the-member-module)). The
  record checks only that form. The app decides
  which look it can show and shows the first it can, so a look it cannot show (a kind it does not
  draw, a name its video service does not offer, a look that fails to start) is skipped for the next;
  with none it can show, it shows no look of the accept's and still accepts.

- CALLING-37: (L+A) An agent makes a gesture with `gesture(place, gesture)` (`agents.member`):

  - `gesture` is a token of figure's base set, `FigureGesture`, which `agents` generates from the
    figure release it pins; the enum in the tool's schema is the agent's whole list of gestures, the
    same for every agent. A token outside it fails the schema.
  - An app offers the tool, `gesture_tool()`, to a member only while the shown look plays gestures,
    so the tool has no refusal for a look without them. A look of kind figure plays gestures, a
    video look does not, and the offer follows the shown look when the app moves to the next
    (CALLING-46).
  - The app checks that the caller's seat at the place is active, or refuses with `not_active`. It
    hands the gesture to the shown look and answers `{"relayed": true}`. That does not say the look
    played it: a look plays one gesture at a time and drops one it cannot play, and nothing reports a
    dropped gesture (CALLING-43, CALLING-45).



- CALLING-38: (L+A) `speak` may carry a `mood`, a closed token of figure's moods, `FigureMood`, beside
  the free `style`, which stays for the voice. An app whose shown look plays a mood shows it; an app
  whose shown look plays no mood ignores it and does not refuse the speak. A look of kind figure
  plays moods and a video look does not.

- CALLING-39: (L+A) A figure look may carry `gestures`: for a gesture of figure's base set, the
  `{url, sha256}` of the persona's own clip, which replaces figure's neutral clip for that gesture on
  this figure only.

- CALLING-73: (L+A) A gesture has at most one clip, and clips cannot be sent without a figure.

- CALLING-74: (L+A) The app treats a clip as it treats the figure: it fetches from sources it allows and
  serves only bytes whose digest matches.

- CALLING-40: (A) A runner sends `mood`, `looks` or a figure look's `room` only to an
  app that has the `agents` release carrying them, because the records refuse a key they do not know.

- CALLING-80: (A) The order is: `agents` releases, the apps pin the release and deploy, then the runner sends.

- CALLING-50: (L+A) An agent sets how much of its figure shows with `set_framing(place, framing)`
  (`agents.member`):

  - `framing` is a token of figure's framings, `FigureFraming`, which `agents` generates from the
    figure release it pins: from the face to the whole body. The enum in the tool's schema is the
    agent's whole list, the same for every agent, and a token outside it fails the schema. The token
    is figure's own spelling (`upperBody`), passed unchanged to the look.
  - An app offers the tool, `framing_tool()`, to a member only while the shown look plays framings,
    so the tool has no refusal for a look without them. A look of kind figure plays framings, a video
    look does not, and the offer follows the shown look when the app moves to the next (CALLING-46).
  - The app checks that the caller's seat at the place is active, or refuses with `not_active`. It
    answers `{}`, also when the framing is the one already set. That does not say the look drew it
    (CALLING-43).



- CALLING-51: (A) The app keeps the framing as the seat's stated value, as it keeps the turn state
  (CALLING-34, CALLING-35): the last one per seat, kept while the seat is paused and dropped when the
  seat ends. Everyone at the place sees the same, a viewer who joins later too. Until one is set,
  the app shows its own default; none travels at the accept. `agents` keeps no framing and
  `Standing` carries none.

- CALLING-52: (L+A) A figure look may carry `room`, the `{url, sha256}` of the agent's own room, which
  figure draws behind the figure in every framing. A video look carries none.

- CALLING-75: (L+A) The app treats the room as it treats the figure: it fetches from sources it allows and
  serves only bytes whose digest matches.

- CALLING-76: (L+A) The app hands the room to figure, whose room check judges it before it draws; the app
  may run the same check before it keeps a room.

- CALLING-77: (L+A) A well-formed room that is refused, fails or does not arrive shows none; the figure
  stays and the accept stands.

- CALLING-78: (L+A) With a room whose `url` or `sha256` breaks the checked form (CALLING-41), as with a
  malformed figure or clip, the tool answers an error naming each failing path and error type, and
  refuses the whole accept.

- CALLING-79: (L+A) The room is the agent's for its seat, the same for everyone at the place.

The rules below hold for every look the app shows; the app, not the library, shows the look.

- CALLING-42: (A) The app reports facts about the call and the look decides the motion they make.

- CALLING-43: (A) A fact a look cannot show is dropped, never refused, and never delays the voice.

- CALLING-44: (A) When facts hold together, the look shows speaking over thinking over listening over
  idle.

- CALLING-45: (A) A gesture is a moment: the look shows one at a time and queues none.

- CALLING-46: (A) A look ends with one closed signal and stays ended; the app then shows the next
  look the agent named that it can show, or none.

- CALLING-47: (A) The voice is the app's: a look that draws in the browser taps it, and a look that a
  server draws receives it and returns it with the picture.

## The groups

Ruled by the operator.

- CALLING-19: (L+A) Each owner has one realm group, `/agent-callers/<owner>`, where `<owner>` is the
  owner's account id that the agent's token names. Its members may call and send away that owner's
  agents and no other owner's.

- CALLING-86: (L) The owner may call and send away their own agents without the owner's group. Only
  the exact path of CALLING-19 counts; neither a subgroup nor the parent grants anything.

- CALLING-87: (L+A) `agents.calling` alone spells the path and decides on the person's groups. No
  app names a group of its own, and no group grants every owner's agent.

- CALLING-88: (A) Only the realm's administrator sets who is in an owner's group, through the
  platform's commands. An app keeps no list of callers and never writes the realm. A new owner's
  group starts empty.

- CALLING-20: (A) A second person becomes an agent's owner (its `agent_owner`) only once every
  covered app decides by CALLING-19 and no realm group grants every owner's agent. Nothing refuses
  or warns.

- CALLING-21: (A) Group membership is read fresh from the realm for each call and each send-away,
  never for the display (CALLING-17). Fresh means asked of the realm at the act itself, never taken
  from a token, session or cache that existed before it. Liveness comes from the app's own listen
  streams. The standard adds no store, directory or list.

## What an app supplies

Ruled by the operator.

- CALLING-22: (L+A) An app supplies:

  - its place (the `PlaceRef` kind and id) and its presence rule;
  - what accepting and pausing mean at the place, and its seats (CALLING-32);
  - the store of its invitation book, written in one step with its seats, and the facts agents.calling
    decides on (who is present, where the owner is, a free seat, a right the place's own rules give);
    and acting on a lease's lapse;
  - the person routes for calling and sending away, which are never an MCP tool, so no agent can
    call or send away an agent;
  - the shared control and the AI mark, with each row's key from `agents.calling`, stable, opaque and
    the same on every pod, the same across the row's states;
  - the keep period of an accept, shown at the place (CALLING-53);
  - its channel to its page;
  - when it shows agents' looks, which look it shows (CALLING-41), the `gesture` and `set_framing` tools,
    the `mood` of a speak and the clips and room of an accept (CALLING-37 to CALLING-39, CALLING-50
    to CALLING-52), and the rules of the look
    (CALLING-42 to CALLING-47); and
  - when its place lies inside another app's place, the `parent` of its standing (CALLING-27).

The rules CALLING-73 to CALLING-79 on the clips and room of an accept bind the app as well.


## The steps

1. The agent's runner listens on the app's `member://standing`, so the agent is live (CALLING-1),
   and does so only while it answers invitations to the app's places, by accepting or declining
   them (CALLING-25).
2. A person opens the place. The page shows the control at the place itself where CALLING-17 shows
   it, and lists agents per CALLING-1 to CALLING-5.
3. **Call.** The person taps an available row. The page posts to the app's person route. The app
   reads the person's groups fresh, opens an invitation (CALLING-6), adds it to the agent's
   standing, with its `parent` where CALLING-27 applies, and signals it.
4. The runner reads the standing and calls `accept_invitation(place, invitation, epoch)`. The app
   checks it (CALLING-7), shows its `keep_days` where it carries one (CALLING-53) and makes the
   place active or refuses. A runner at its limit calls
   `decline_invitation(place, invitation, epoch, reason)` instead (CALLING-29); the app checks it
   and ends the invitation or refuses (CALLING-30).
5. The row moves: inviting, then here for those who may send away, or its outcome and then
   available again after the invitation runs out (CALLING-8), is declined (CALLING-31), its
   accept is refused (CALLING-7) or its owner leaves (CALLING-6). A refusal of a press shows the
   reason `agents.calling` maps (CALLING-24).
6. **Send away.** The person taps a here row. The page posts to the app's person route. The app
   checks the right (CALLING-9), takes the place from the standing, raises the epoch, signals the
   standing and tells the place's people (CALLING-10). The runner reads the standing and ends its
   turn there.

A place inside another app's place follows the same steps (CALLING-26); each place's own rule
decides when an agent leaves it without being sent away (CALLING-13).

## Owners

Ruled by the operator.

- CALLING-23: (A) Every app the standard covers follows these rules and draws the one shared control,
  so that calling and sending away an agent feel the same in each.

- CALLING-24: (L+A) This file owns the rules; agents.calling decides them and maps their refusals and
  decline reasons onto the control's reasons and outcomes, on facts the app supplies; the shared
  design kit holds the control's appearance, the words of its reasons and the sentence of an empty
  list, and the one part that draws a stated turn outcome (CALLING-35), its appearance and its
  words in de and en, so no app words it again. The standard covers every fleet app that has a
  place an agent with an account of its own can join. An app with such a place adopts it with the
  release of the shared control and of this library's part; an app without one adopts it at the
  landing of its first such place.

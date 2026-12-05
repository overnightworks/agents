# Calling an agent

The rules by which a person calls an agent to a place and sends it away, the same in every
app. Read it when you build or change an app's control for this, or write a test for it: a test
cites a rule by its ID, such as `CALLING-9`. The mechanism the rules ride on (the standing, the
invitation, the lease, `accept_invitation`) is in [connector.md](connector.md#the-member-module).

Each rule is marked **L** when this library's tests prove it, naming the test, **A** when each app
proves it, and **L+A** when both do.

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
  Proved by `test_an_offer_is_the_refusal_a_call_would_get_calling_1_to_5` and
  `test_a_call_is_refused_for_the_one_fact_that_fails_calling_1_to_6` and
  `test_a_refusal_that_is_no_offer_lists_no_row_calling_1_to_4_16`.

- CALLING-2: (L+A) An agent is offered at a place only while its owner is present there by the app's
  rule.
  Proved by `test_an_offer_is_the_refusal_a_call_would_get_calling_1_to_5`,
  `test_the_first_refusal_in_the_ruled_order_wins_calling_1_to_6` and
  `test_a_refusal_of_the_owner_or_the_seat_lists_no_row_while_nothing_is_told_calling_2_4` and
  `test_a_refusal_that_is_no_offer_lists_no_row_calling_1_to_4_16`.

- CALLING-3: (L+A) A person is offered an agent only if they are present at the place and a member of
  the realm group `/agent-adders`. The list rests on the view's membership (CALLING-17); the call
  reads it fresh (CALLING-21).
  Proved by `test_an_offer_is_the_refusal_a_call_would_get_calling_1_to_5` and
  `test_the_first_refusal_in_the_ruled_order_wins_calling_1_to_6` and
  `test_a_refusal_that_is_no_offer_lists_no_row_calling_1_to_4_16`.

- CALLING-4: (L) An agent is not offered at a place where it is invited or already joined, nor at a
  place that has no room for it.
  Proved by `test_an_offer_is_the_refusal_a_call_would_get_calling_1_to_5` and
  `test_an_offer_is_available_for_a_call_that_would_stand_calling_4_14` and
  `test_a_refusal_of_the_owner_or_the_seat_lists_no_row_while_nothing_is_told_calling_2_4` and
  `test_a_refusal_that_is_no_offer_lists_no_row_calling_1_to_4_16`.

- CALLING-5: (L) While an invitation is open, only its inviter sees the agent, as inviting.
  Proved by `test_the_same_inviters_open_invitation_is_returned_unchanged_calling_5`,
  `test_an_offer_is_inviting_with_the_end_of_the_viewers_own_invitation_calling_5_14`,
  `test_an_offer_is_inviting_whatever_the_owner_and_the_seat_say_calling_5` and
  `test_an_offer_is_the_refusal_a_call_would_get_calling_1_to_5`.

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
  Proved by `test_a_new_invitation_lasts_invitation_seconds_and_keeps_the_epoch_calling_6`,
  `test_an_open_invitation_ends_with_owner_away_when_its_owner_leaves_calling_6` and
  `test_an_owner_leaving_ends_no_invitation_that_is_not_open_calling_6`.

- CALLING-7: (L+A) The agent's accept is checked by the app: the invitation still stands (id, epoch,
  expiry), the owner is still present, and a seat is free (CALLING-32). The place then becomes
  active or the accept is refused with a code of `AcceptInvitationRefusal`. An accept of a standing
  invitation refused with `two_seats`, `sponsor_away` or `busy` ends the invitation as a decline does
  (CALLING-30) and the call without a seat: the inviter's row shows the outcome `agents.calling` maps
  from the code (CALLING-14, CALLING-24): owner away for `two_seats` and `sponsor_away`, busy for
  `busy`, and no refusal. A `stale_invitation` refusal changes nothing.
  Proved by `test_a_stale_accept_changes_nothing_calling_7`,
  `test_a_refused_accept_ends_the_call_with_its_outcome_calling_7` and
  `test_an_accept_clears_the_invitation_and_keeps_the_epoch_calling_7`.

- CALLING-8: (L) An invitation that runs out unanswered ends the call without a seat: the inviter's
  row shows the outcome no answer (CALLING-14), and no refusal. An invitation that is still open ends
  no call. A runner that lets an invitation run out instead of declining it stays valid.
  Proved by
  `test_an_invitation_that_is_no_longer_open_ends_with_no_answer_at_its_expiry_calling_8`,
  `test_an_open_invitation_or_none_does_not_expire_calling_8`,
  `test_an_invitation_that_is_no_longer_open_counts_as_none_calling_8` and
  `test_an_invitation_that_is_no_longer_open_leaves_the_agent_available_calling_8` and
  `test_a_lapsed_invitation_not_yet_written_is_told_as_no_answer_calling_8_14`.

- CALLING-53: (A) The app shows an accept's keep period, with the AI mark, at the place while the
  agent is there, so people know it before they speak. An accept without one says the runner names
  none; the app invents none.

- CALLING-69: (L) An accept may carry `keep_days`, how many days (1 to `LARGEST_KEEP_DAYS`) the
  runner keeps what the agent remembers. Only an app
  whose `accept_invitation` declares it gets it. Proved by
  `test_accept_invitation_arguments_carry_the_keep_period_in_days_only_when_given` and
  `test_accept_invitation_arguments_bound_the_keep_period_at_the_largest_keep_days`,
  `test_undeclared_optional_arguments_are_left_out_and_each_is_reported_once_per_session` and
  `test_optional_arguments_an_app_declares_are_sent_and_reported_as_none`.

- CALLING-32: (A) An agent takes a seat at a place as a person does: the place takes agents up to its
  own seats, counted with the people's, and the app sets no limit of agents apart from that, neither
  per place nor per person who brings them. How an app protects its own server stays the app's and
  never reads as a place limit.

- CALLING-29: (L+A) An agent's runner that is at its own limit of how many places it may be in at once
  declines an invitation at once with `decline_invitation(place, invitation, epoch, reason)` and the
  reason `busy` of `DeclineInvitationReason`. The runner alone decides that it is at its limit; the
  app never computes it and does not check the reason.
  Proved by `test_decline_invitation_arguments_take_the_place_from_the_standing_with_reason_busy`.

- CALLING-30: (L+A) The app checks a decline as it checks an accept's invitation: it is that member's
  invitation and still stands (id, epoch, expiry). A decline of one that no longer stands is refused
  with `stale_invitation` of `DeclineInvitationRefusal` and changes nothing. A standing decline ends
  the invitation at once, as its expiry does and without raising the epoch: the app takes the
  invitation from the agent's standing, signals the standing, and the row shows its outcome
  (CALLING-31), then is offered again.
  Proved by `test_a_stale_decline_is_refused_calling_30` and
  `test_a_decline_ends_the_call_busy_and_keeps_the_epoch_calling_30_31`.

- CALLING-31: (L+A) A standing decline ends the call without a seat: the inviter's row shows the
  outcome busy (CALLING-14), mapped from the decline's reason (CALLING-24), and no refusal. A declined
  agent may be called again; the app adds no wait of its own before a new call, and the outcome's
  duration from CALLING-14 still applies.
  Proved by `test_a_decline_ends_the_call_busy_and_keeps_the_epoch_calling_30_31`.

## Who may share a place with an agent

Ruled by the operator.

A person's choice to share places with agents, and her separate switch for what she stands at to be
public, are platform's; one list holds them, with the realm's agent accounts, and `agents.sharing`
reads it ([connector.md](connector.md#the-sharing-module)). A person unset counts as no.

- CALLING-54: (L) "An agent" in these rules means a realm agent, with an account of its own in the
  realm; two never refuse each other. A person's own assistant carries her principal and counts
  as her.
  Proved by `test_a_place_is_admitted_when_everyone_there_is_known_yes_calling_54` and
  `test_a_place_is_not_known_yes_when_anyone_there_is_not_calling_54`.

- CALLING-55: (L) The agent stays offered (CALLING-4 holds): its row's offer carries the refusal and
  a press shows its token (CALLING-14).
  Proved by `test_an_offer_is_the_refusal_a_call_would_get_calling_1_to_5`,
  `test_the_control_is_shown_to_whom_it_lists_an_agent_or_who_may_call_calling_17` and
  `test_an_agent_refused_for_the_admission_stays_listed_available_calling_55`.

- CALLING-60: (L) A call is refused with `not_everyone_agreed` while someone present is not known
  yes, after the present and member checks and before the agent's seat; a repeated call by the same
  inviter too.
  Proved by `test_the_same_inviters_open_invitation_is_refused_when_the_place_is_not_admitted_calling_60`,
  `test_a_call_is_refused_for_the_one_fact_that_fails_calling_1_to_6` and
  `test_the_first_refusal_in_the_ruled_order_wins_calling_1_to_6`.

- CALLING-61: (L) An agent's accept is refused for the same reason, after the stale test and before
  the owner and the seat, and ends the call as not everyone agreed, shown on the inviter's row.
  Proved by `test_a_refused_accept_ends_the_call_with_its_outcome_calling_7`,
  `test_a_stale_accept_changes_nothing_calling_7` and
  `test_an_outcome_maps_onto_the_controls_outcome_calling_14_24`.

- CALLING-62: (L) The inviter's reason names no one: the control's token `not-everyone-agreed` says
  only that someone there said no or has not said yes.
  Proved by `test_a_refusal_maps_onto_the_controls_reason_many_to_one_calling_24`.

- CALLING-63: (L) With no valid list a call is refused with `no_sharing_list`, which
  `agents.calling` maps onto the control's token `try-again`.
  Proved by `test_a_call_is_refused_for_the_one_fact_that_fails_calling_1_to_6`,
  `test_the_same_inviters_open_invitation_is_refused_when_the_place_is_not_admitted_calling_60` and
  `test_a_refusal_maps_onto_the_controls_reason_many_to_one_calling_24`.

- CALLING-64: (L) With no valid list an accept is refused with `no_sharing_list` and changes
  nothing: the invitation stands, a later accept on a valid list may seat the agent, and a lapse ends
  the call as no answer.
  Proved by `test_an_accept_under_no_valid_list_changes_nothing_calling_64_65`.

- CALLING-56: (L) A list that is missing, expired, of an unknown version or malformed is unknown,
  not no: it refuses a call and an accept and closes a place.
  Proved by `test_no_valid_list_is_unknown_whoever_is_there_calling_56`,
  `test_a_malformed_served_list_is_refused`, `test_no_valid_list_makes_nothing_public_calling_59`,
  `test_a_call_is_refused_for_the_one_fact_that_fails_calling_1_to_6` and
  `test_an_accept_under_no_valid_list_changes_nothing_calling_64_65`.

- CALLING-65: (L) A list that is not valid never erases: only a valid list that omits a person is
  her no.
  Proved by `test_an_accept_under_no_valid_list_changes_nothing_calling_64_65` and
  `test_a_place_is_not_known_yes_when_anyone_there_is_not_calling_54`.

- CALLING-57: (A) The app knows a realm agent at its place from how it seated it, by the agent's
  verified account, never from the list, so a missing list hides none; `agent_accounts` serves only
  for parties the app did not seat.

- CALLING-66: (A) Where a realm agent sits, the app refuses a seat to a person not known yes and
  tells her why with a link to her switch, or, under no valid list, that agents are unavailable.

- CALLING-58: (A) The app refuses the entering tool of a realm agent where such a person sits.

- CALLING-59: (L+A) An item is public only while `agents.sharing.is_public` holds over its wide set:
  every person it stands at said yes and switched public on. An empty set is public, `None`
  (unknown people) never.
  Proved by `test_an_item_is_public_only_when_every_person_is_yes_and_public_calling_59`,
  `test_an_item_with_unknown_people_is_not_public_on_a_valid_list_calling_59`,
  `test_no_valid_list_makes_nothing_public_calling_59` and
  `test_an_item_of_a_foreign_issuers_person_is_not_public_calling_59`.

- CALLING-67: (A) The app asks `agents.sharing.is_public` when it publishes and at every public
  view.

- CALLING-68: (A) An app supplies the admission of everyone present, CALLING-60's fact, among the
  facts `agents.calling` decides on (CALLING-22).

## Sending away

Ruled by the operator.

- CALLING-9: (L) A person present at the place may send an agent away that holds it when they are a
  member of `/agent-adders` (read fresh at the send-away), the agent's owner, or hold a right the
  place's own rules give. An agent is sent away whether or not its owner is present; the person who
  sends it away is present at the place, the owner included.
  Proved by `test_a_present_sender_with_any_one_title_may_send_away_calling_9`,
  `test_a_present_sender_with_no_title_may_not_send_away_calling_9` and
  `test_an_absent_sender_may_not_send_away_whatever_their_titles_calling_9`.

- CALLING-10: (L+A) A send-away takes effect at once and at any time, mid-activity included: the app
  takes the place from the agent's standing, raises the place's epoch, signals the standing and
  tells the place's people. The agent's runner finds the place absent and ends its turn there.
  Proved by `test_a_send_away_raises_the_epoch_and_drops_the_invitation_calling_10`.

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
  Proved by `test_a_held_place_stands_as_its_state_with_no_invitation_calling_27`,
  `test_an_open_invitation_stands_as_invited_calling_27` and
  `test_a_standing_carries_serves_view_and_parent_calling_27`.

- CALLING-28: (L+A) `parent.app` is the parent app's MCP resource URL, taken from the app's own
  setting, and `parent.place` is the `PlaceRef` the parent app uses, taken from the page that called
  the agent, so untrusted. A runner matches a parent by equality of the normalised URL and of the `PlaceRef`
  against a place it holds, and a parent that matches none counts as none. A parent grants no right.
  Proved by `test_a_parent_app_equals_the_same_address_written_in_another_normal_form`.

## What the person sees

Ruled by the operator.

- CALLING-14: (L+A) The control lists each agent in one of three states: available (the person may
  call it), inviting (no action) or here (the person may send it away). Inviting shows no deadline.
  A call that ends without a seat shows its outcome (no answer, busy, owner away) on the inviter's
  row for a time the shared kit owns, then the row is available again. A refusal above the rows
  answers only a refused press.
  Proved by `test_an_offer_is_available_for_a_call_that_would_stand_calling_4_14`,
  `test_an_offer_is_inviting_with_the_end_of_the_viewers_own_invitation_calling_5_14`,
  `test_an_outcome_maps_onto_the_controls_outcome_calling_14_24`,
  `test_a_book_entry_round_trips_through_json_calling_14`,
  `test_a_book_entry_stored_without_an_ended_call_reads_none_calling_14`,
  `test_a_book_entry_with_an_invitation_and_an_ended_call_is_refused_calling_14`,
  `test_the_ended_call_is_told_to_its_inviter_as_the_controls_outcome_calling_14`,
  `test_an_ended_call_is_told_to_nobody_but_its_inviter_calling_14`,
  `test_an_ended_call_is_told_until_told_for_after_its_end_calling_14`,
  `test_an_ended_call_is_told_to_a_read_whose_clock_is_behind_its_end_calling_14`,
  `test_no_ended_call_is_told_calling_14`,
  `test_a_told_for_that_is_not_positive_is_refused_calling_14`,
  `test_an_ended_call_kept_long_enough_is_forgotten_and_the_epoch_stays_calling_14`,
  `test_an_entry_still_told_or_with_no_ended_call_is_forgotten_by_nothing_calling_14`,
  `test_a_row_takes_the_state_of_an_offer_that_lists_the_agent_calling_14`,
  `test_a_told_outcome_shows_the_row_ended_calling_14`,
  `test_a_lapsed_invitation_not_yet_written_is_told_as_no_answer_calling_8_14` and
  `test_a_told_outcome_yields_to_an_inviting_or_here_row_calling_14_16`.

- CALLING-15: (A) Neither calling nor sending away asks for confirmation or counts down: the tap is
  the act.

- CALLING-16: (L) An agent is listed as here only for a person who may send it away, by CALLING-9.
  To everyone else it shows only at its seat in the place, with the AI mark.
  Proved by `test_a_seated_agent_is_here_for_a_present_viewer_who_may_send_it_away_calling_16`,
  `test_a_seated_agent_is_not_offered_to_a_present_viewer_without_the_title_calling_16`,
  `test_a_seated_agent_is_not_offered_to_an_absent_viewer_whatever_their_titles_calling_16`,
  `test_a_told_outcome_yields_to_an_inviting_or_here_row_calling_14_16` and
  `test_a_refusal_that_is_no_offer_lists_no_row_calling_1_to_4_16`.

- CALLING-17: (L+A) The control is shown to a person present at the place who is a member of the group
  (CALLING-19) or holds a send-away right the place's own rules give (CALLING-9), and to any person
  for whom it lists an agent. When it lists no agent, it shows one sentence that no agent can be
  reached, and no reason per agent; that holds only when no agent can be reached. When the place has
  no free seat (CALLING-32), `agents.calling` sets the control's `full`, whether or not an agent is
  offered, and the control says the place is full instead. The app decides whether to show it from
  the groups its session carries, or from one read of the group when the view is built, and the
  place's rights. The group is never read per render; only the act reads it fresh (CALLING-21),
  so a person whom a stale view shows the control is refused at the act as not allowed.
  Proved by `test_the_control_is_shown_to_whom_it_lists_an_agent_or_who_may_call_calling_17` and
  `test_the_control_is_full_exactly_when_the_place_has_no_free_seat_calling_17`.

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

  Proved by `test_turn_state_arguments_with_thinking_and_an_outcome_are_refused`.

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
  Proved by `test_turn_state_arguments_with_thinking_state_that_a_turn_is_running`.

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
  with none it can show, it shows no look of the accept's and still accepts. The old `figure` of an
  accept stays beside `looks`: an accept with `figure` and no `looks` has the one figure look, and an
  accept with both is read by its `looks` alone.
  Proved by `test_accept_invitation_arguments_keep_the_looks_in_order_and_read_them_back` and
  `test_accept_invitation_arguments_refuse_looks_outside_the_form`.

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

  Proved by `test_arguments_with_a_token_outside_figures_set_are_refused`.

- CALLING-38: (L+A) `speak` may carry a `mood`, a closed token of figure's moods, `FigureMood`, beside
  the free `style`, which stays for the voice. An app whose shown look plays a mood shows it; an app
  whose shown look plays no mood ignores it and does not refuse the speak. A look of kind figure
  plays moods and a video look does not.
  Proved by `test_speak_arguments_with_a_mood_outside_figures_set_are_refused`.

- CALLING-39: (L+A) A figure look, or the old `figure`, may carry `gestures`: for a gesture of figure's
  base set, the `{url, sha256}` of the persona's own clip, which replaces figure's neutral clip for
  that gesture on this figure only. A gesture has at most one clip, and clips cannot be sent without
  a figure. The app treats a clip as it treats the figure: it fetches from sources it allows and
  serves only bytes whose digest matches.
  Proved by `test_a_figure_takes_a_clip_for_each_base_gesture_and_reads_them_back` and
  `test_clips_or_a_room_cannot_be_given_without_a_figure`.

- CALLING-40: (A) A runner sends `mood`, `looks`, `figure.gestures` or a figure look's `room` only to an
  app that has the `agents` release carrying them, because the records refuse a key they do not know. The order is:
  `agents` releases, the apps pin the release and deploy, then the runner sends.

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

  Proved by `test_arguments_with_a_token_outside_figures_set_are_refused`.

- CALLING-51: (A) The app keeps the framing as the seat's stated value, as it keeps the turn state
  (CALLING-34, CALLING-35): the last one per seat, kept while the seat is paused and dropped when the
  seat ends. Everyone at the place sees the same, a viewer who joins later too. Until one is set,
  the app shows its own default; none travels at the accept. `agents` keeps no framing and
  `Standing` carries none.

- CALLING-52: (L+A) A figure look may carry `room`, the `{url, sha256}` of the agent's own room, which
  figure draws behind the figure in every framing. The old `figure` and a video look carry none. The
  app treats the room as it treats the figure: it fetches from sources it allows and serves only
  bytes whose digest matches, and hands them to figure, whose room check judges them before it draws;
  the app may run the same check before it keeps a room. A room that is refused, fails or does not
  arrive shows none; the figure stays and the accept stands. A room whose `url` or `sha256` breaks the
  form the record checks (CALLING-41) is no such room. As for the figure or a clip, the accept's
  arguments do not fit the tool. The tool answers an error that names each failing path and its error
  type, and the whole accept is refused. The soft drop covers a well-formed room. The room is the
  agent's for its seat, the same for everyone at the place.
  Proved by `test_clips_or_a_room_cannot_be_given_without_a_figure` and
  `test_the_old_figure_carries_no_room`.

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

## The group

Ruled by the operator.

- CALLING-19: (A) One realm group, `/agent-adders`, decides who may call, for every owner's agent,
  and who may send away besides the agent's owner and a right the place's own rules give
  (CALLING-9). Each app names it as a constant. Any member of the group may call or send away any
  owner's agent while it is there.

- CALLING-20: (A) Before a second person becomes an owner (a member of `/agent-owners`), the split
  of this group per owner lands. Nothing refuses or warns when a second owner is added.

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

  Proved by `test_the_row_key_is_the_same_for_the_same_secret_and_principal_calling_22`,
  `test_the_row_key_differs_for_another_secret_or_principal_calling_22`,
  `test_the_row_key_differs_from_the_key_under_another_apps_label_calling_22`,
  `test_the_row_key_refuses_an_empty_secret_or_principal_calling_22` and
  `test_the_row_key_is_22_url_safe_characters_with_no_padding_calling_22`.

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
  Proved by `test_every_refusal_has_a_control_token_calling_24`,
  `test_every_outcome_has_a_control_token_calling_24`,
  `test_a_refusal_maps_onto_the_controls_reason_many_to_one_calling_24`,
  `test_every_offer_answer_is_classified_by_the_row_tests_exactly_once_calling_24` and
  `test_the_controls_row_states_have_the_names_of_the_kit_calling_24`.

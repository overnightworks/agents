"""The scenarios that prove how a keeping call without its sets is refused and how a people erase
reaches what a keeping call wrote."""

from __future__ import annotations

from enum import StrEnum

from agents.conformance.checks import expect
from agents.conformance.host import KeepHost
from agents.conformance.scenario import Scenarios, passed, told_by
from agents.member import CallMeta, RelayedCallRefusal
from agents.tools import Principal


class _Holder(StrEnum):
    """Who holds the item a keeping call wrote: the value is how a failure names them."""

    OPENER = "the opener"
    BYSTANDER = "the bystander"
    AGENT = "the agent"


def _holders(keep_host: KeepHost) -> dict[_Holder, Principal]:
    """The three holders, each asked of the host once, so that a scenario names one person each."""
    return {
        _Holder.OPENER: keep_host.opener,
        _Holder.BYSTANDER: keep_host.bystander(),
        _Holder.AGENT: keep_host.agent,
    }


class KeepScenarios(Scenarios):
    """The scenarios a keeping host's tests run against its own MCP endpoint, as a runner does.

    A host subclasses this in one test module and supplies a fixture ``keep_host`` that yields its
    ``KeepHost``; each scenario cites the rules of ``docs/keeping.md`` it
    proves. Each starts from ``KeepHost.seated_place`` and tells its relayed calls as a runner does:
    ``told_present`` is the latest read of the window, the opener alone listens and the bystander
    alone is concerned, unless the scenario says otherwise. The evidence that an app kept or erased
    an item is the people erase's dry-run counts alone.
    """

    def test_a_keeping_call_without_its_sets_is_refused_and_keeps_nothing_keep_25(
        self, keep_host: KeepHost
    ) -> None:
        """KEEP-25: a keeping call whose meta lacks ``concerned``, and one whose meta lacks
        ``listeners``, is refused ``people_missing`` before the app's handler runs, and the dry runs
        of the opener, the bystander and the agent read what they read before."""
        place = keep_host.seated_place()
        holders = _holders(keep_host)
        people = list(holders.values())
        with self._session(keep_host) as member:
            before = [keep_host.erase(person, dry_run=True) for person in people]
            call = keep_host.keep_call(place)
            told = told_by(
                member.window(place),
                listeners=(holders[_Holder.OPENER],),
                concerned=(holders[_Holder.BYSTANDER],),
            )
            lacking = {
                "concerned": CallMeta(told_present=told.told_present, listeners=told.listeners),
                "listeners": CallMeta(told_present=told.told_present, concerned=told.concerned),
            }
            for missing, meta in lacking.items():
                refusal = member.relay(call.name, call.arguments, meta)
                expect(
                    refusal is RelayedCallRefusal.PEOPLE_MISSING,
                    f"a keeping call that lacks {missing} is refused people_missing: {refusal}",
                )
        after = [keep_host.erase(person, dry_run=True) for person in people]
        expect(after == before, "a refused keeping call keeps nothing")

    def test_a_listeners_erase_deletes_the_item_keep_21_26_28(self, keep_host: KeepHost) -> None:
        """KEEP-21, KEEP-26, KEEP-28: the item a keeping call wrote is found by its listener, and
        the listener's people erase deletes it whole, for the person in ``concerned`` and the
        agent's account too; a second erase of the listener reads zero."""
        self._keeps_then_erases(keep_host, _Holder.OPENER)

    def test_an_erase_of_a_person_in_concerned_alone_deletes_the_item_keep_21_26_28(
        self, keep_host: KeepHost
    ) -> None:
        """KEEP-21, KEEP-26, KEEP-28: the item a keeping call wrote is found by a person in
        ``concerned`` alone, who listened to nothing and sat at no place, and that person's people
        erase deletes it whole, for the listener and the agent's account too; a second erase of
        that person reads zero."""
        self._keeps_then_erases(keep_host, _Holder.BYSTANDER)

    def test_an_erase_of_the_agents_account_deletes_the_item_keep_21_27_28(
        self, keep_host: KeepHost
    ) -> None:
        """KEEP-21, KEEP-27, KEEP-28: the item a keeping call wrote is found by the agent's
        account, whoever listened, and the account's people erase deletes it whole, for the
        listener and the person in ``concerned`` too; a second erase of the account reads zero."""
        self._keeps_then_erases(keep_host, _Holder.AGENT)

    def _keeps_then_erases(self, keep_host: KeepHost, erased: _Holder) -> None:
        """The agent keeps one item for the opener and the bystander; the dry runs of every holder
        rise, the real erase of ``erased`` leaves the others' dry runs at their values before the
        keep, and a second erase of ``erased`` reads zero in both lists."""
        place = keep_host.seated_place()
        holders = _holders(keep_host)
        with self._session(keep_host) as member:
            before = {
                holder: keep_host.erase(person, dry_run=True) for holder, person in holders.items()
            }
            call = keep_host.keep_call(place)
            meta = told_by(
                member.window(place),
                listeners=(holders[_Holder.OPENER],),
                concerned=(holders[_Holder.BYSTANDER],),
            )
            kept = passed(member.relay(call.name, call.arguments, meta))
            expect(not kept.answer.is_error, f"the keeping call succeeds: {kept.answer.content}")
        for holder, person in holders.items():
            now = keep_host.erase(person, dry_run=True)
            expect(
                now.kinds > before[holder].kinds
                or now.affects_others > before[holder].affects_others,
                f"the dry run of {holder} rises after the keep",
            )
        keep_host.erase(holders[erased], dry_run=False)
        for holder, person in holders.items():
            if holder is not erased:
                expect(
                    keep_host.erase(person, dry_run=True) == before[holder],
                    f"the dry run of {holder} reads what it read before the keep after the erase "
                    f"of {erased}",
                )
        again = keep_host.erase(holders[erased], dry_run=False)
        expect(
            again.kinds == 0 and again.affects_others == 0,
            f"a second erase of {erased} reads zero in both lists: {again}",
        )

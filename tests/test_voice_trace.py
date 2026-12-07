"""The voice loop answers each decision in the trace of the line that woke it."""

import pytest
from logline import unit_trace
from logline.trace import current_trace_id

from tests.support import voice_support
from tests.support.backend_fake import ScriptedBackend, finish, piece
from tests.support.member_wire import a_waking_trace
from tests.support.voice_lines import a_line
from tests.support.voice_support import RETURNED

place = voice_support.place


def test_each_answer_runs_in_the_trace_of_the_line_that_woke_it(place):
    first, second = a_waking_trace(), a_waking_trace()
    backend = ScriptedBackend([piece("Gern."), finish()], [piece("Auch das."), finish()])

    async def hearing(trace):
        yield a_line(1, "Frage eins?").model_copy(update={"traceparent": first.traceparent})
        await trace.until(lambda: trace.played == ["Gern."])
        yield a_line(2, "Frage zwei?").model_copy(update={"traceparent": second.traceparent})
        await trace.settled()

    assert place.run(hearing, backend) == RETURNED

    assert backend.trace_ids == [first.trace_id, second.trace_id]


@pytest.mark.parametrize("traceparent", [None, "not-a-traceparent"], ids=["absent", "malformed"])
def test_a_waking_line_without_a_usable_traceparent_starts_a_trace_of_its_own(place, traceparent):
    backend = ScriptedBackend([piece("Gern."), finish()])

    async def hearing(trace):
        yield a_line(1, "Frage eins?").model_copy(update={"traceparent": traceparent})
        await trace.settled()

    with unit_trace(None):
        enclosing_trace_id = current_trace_id()
        ending = place.run(hearing, backend)

    (sent,) = backend.trace_ids
    assert ending == RETURNED
    assert sent is not None
    assert len(sent) == 32
    assert sent != enclosing_trace_id

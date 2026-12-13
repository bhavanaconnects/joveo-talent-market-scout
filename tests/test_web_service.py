"""RunService against a tiny fake graph: resume guards and status mapping."""
from types import SimpleNamespace as NS

import pytest

from scout.web.service import Conflict, NotFound, RunService


class Graph:
    def __init__(self):
        self.snap, self.calls = NS(values={}, tasks=[], next=()), []

    def get_state(self, config):
        return self.snap

    def invoke(self, value, config):
        self.calls.append(value)


def paused():
    g = Graph()
    pause = NS(interrupts=[NS(value={"type": "plan_approval", "attempt": 1})])
    g.snap = NS(values={"request": {"role": "QA"}}, tasks=[pause], next=("approve_plan",))
    return g


def service(g, spawn=lambda fn: fn()):
    return RunService(g, NS(list=lambda _: []), lambda resume: ("resume", resume), spawn)


def test_resume_sends_the_value_to_the_graph():
    g = paused()
    service(g).resume("t", "plan_approval", 1, {"action": "approve"})
    assert g.calls == [("resume", {"action": "approve"})]


@pytest.mark.parametrize("kind,number", [("clarification", 1), ("plan_approval", 2)])
def test_stale_resume_is_rejected(kind, number):
    g = paused()
    with pytest.raises(Conflict):
        service(g).resume("t", kind, number, [])
    assert g.calls == []


def test_double_submit_is_rejected_while_running():
    s = service(paused(), spawn=lambda fn: None)
    s.resume("t", "plan_approval", 1, {})
    with pytest.raises(Conflict):
        s.resume("t", "plan_approval", 1, {})
    assert s.get("t")["status"] == "running"


def test_unknown_run():
    with pytest.raises(NotFound):
        service(Graph()).get("nope")

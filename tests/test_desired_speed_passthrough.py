"""The desired speed of add_start_area reaches the agents (#73)."""

from __future__ import annotations

import pytest

pytest.importorskip("jupedsim")

from format_helpers import bare_document

from jupedsim_scenarios import Scenario, run_scenario


def test_add_start_area_mean_reaches_agents_end_to_end():
    # Speed set ONLY via add_start_area: a slow crowd must take measurably
    # longer than a fast one.
    def evac(desired_speed):
        s = Scenario(raw=bare_document(20, 5, seed=7, max_time=120))
        s.add_start_area(
            [(0.5, 0.5), (4, 0.5), (4, 4.5), (0.5, 4.5)],
            number=8,
            desired_speed=desired_speed,
        )
        s.add_exit([(19.5, 1), (20, 1), (20, 4), (19.5, 4)])
        result = run_scenario(s, seed=7)
        t = result.evacuation_time
        result.cleanup()
        return t

    slow, fast = evac(0.6), evac(1.5)
    assert slow > fast * 1.5, (slow, fast)

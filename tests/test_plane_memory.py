# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 1, task 1.12 (§11.1, D-18): plane memory bounds, TTL,
key isolation and categorical-only content."""

from __future__ import annotations

import pytest

from retriva_gateway.core.routing.plane_memory import PlaneMemory


def test_record_and_previous_are_categorical():
    mem = PlaneMemory()
    key = PlaneMemory.key("t1", "alice", "s1")
    mem.record(key, ["KB", "DATA", "DATA"], ["CAMPAIGN"])
    assert mem.previous(key) == (("DATA", "KB"), ("CAMPAIGN",))
    with pytest.raises(ValueError):
        mem.record(key, ["SQL"], [])
    with pytest.raises(ValueError):
        mem.record(key, ["DATA"], ["Quante campagne abbiamo fatto?"])


def test_key_isolation_tenant_principal_session():
    mem = PlaneMemory()
    mem.record(PlaneMemory.key("t1", "alice", "s1"), ["DATA"], ["ACP"])
    for other in (("t2", "alice", "s1"), ("t1", "bob", "s1"),
                  ("t1", "alice", "s2")):
        assert mem.previous(PlaneMemory.key(*other)) is None
    with pytest.raises(ValueError):
        PlaneMemory.key("t1", "", "s1")


def test_ttl_expiry():
    now = [0.0]
    mem = PlaneMemory(ttl=1800, clock=lambda: now[0])
    key = PlaneMemory.key("t", "p", "s")
    mem.record(key, ["KB"], [])
    now[0] = 1799.0
    assert mem.previous(key) is not None
    now[0] = 1800.0
    assert mem.previous(key) is None
    assert len(mem) == 0


def test_lru_bound():
    mem = PlaneMemory(max_entries=3)
    keys = [PlaneMemory.key("t", "p", f"s{i}") for i in range(4)]
    for k in keys[:3]:
        mem.record(k, ["DATA"], [])
    mem.previous(keys[0])                # touch: s0 becomes most recent
    mem.record(keys[3], ["KB"], [])      # evicts the least recent: s1
    assert len(mem) == 3
    assert mem.previous(keys[1]) is None
    assert mem.previous(keys[0]) is not None


def test_families_bounded_to_three():
    mem = PlaneMemory()
    key = PlaneMemory.key("t", "p", "s")
    mem.record(key, ["DATA"], ["ACP", "CAMPAIGN", "ORGANIZATION",
                               "QUALIFICATION"])
    assert len(mem.previous(key)[1]) == 3

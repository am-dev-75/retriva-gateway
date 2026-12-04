# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 2, task 2.16 (D-30): the Spec 049 x Spec 050 flag matrix.

Every combination of the presence-tools flag (049), the KB tool, the hint
and the router mode (050) and change sets (052) builds a consistent
registry, a derivable card catalog and a composed prompt; with every
050 and 052 flag off the registry, prompt and cards are the pinned
pre-050 ones."""

from __future__ import annotations

import hashlib
import itertools
import json

import pytest

from retriva_gateway.agent import change_set_tools as cst
from retriva_gateway.agent import loop as loop_mod
from retriva_gateway.agent.tool_effects import (
    Admission,
    admitted_names,
    names_with_effect,
)
from retriva_gateway.agent.tools import build_default_tool_registry
from retriva_gateway.config import settings
from retriva_gateway.core.routing.cards import catalog_digest, derive_cards

from test_change_sets_gateway import DECL
from test_presence_tools import (
    HEAD_CATALOG_DIGEST,
    HEAD_PROMPT_SHA256,
    HEAD_TOOLS_SHA256,
)

PRESENCE = (False, True)
KB = (False, True)
HINT = (False, True)
MODES = ("off", "shadow", "active")
CHANGE_SETS = (False, True)


def fingerprint(registry):
    tools = [registry.get(n) for n in registry.names()]
    return hashlib.sha256(json.dumps(
        [[t.name, t.description, t.parameters, t.destructive]
         for t in tools], sort_keys=True).encode()).hexdigest()


def configure(monkeypatch, presence, kb, hint, mode, change_sets):
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED",
                        presence)
    monkeypatch.setattr(settings, "AGENT_KB_TOOL_ENABLED", kb)
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", hint)
    monkeypatch.setattr(settings, "AGENT_PLANE_ROUTER_MODE", mode)
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE",
                        "off" if mode == "off" else "active")
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", change_sets)
    fresh = cst.OperationCatalog()
    fresh.set([DECL])
    monkeypatch.setattr(cst, "operation_catalog", fresh)


@pytest.mark.parametrize("presence, kb, hint, mode, change_sets",
                         list(itertools.product(
                             PRESENCE, KB, HINT, MODES, CHANGE_SETS)))
def test_every_combination_is_consistent(presence, kb, hint, mode,
                                         change_sets, monkeypatch):
    if mode == "active" and not kb:
        pytest.skip("active requires the KB tool (startup validation)")
    configure(monkeypatch, presence, kb, hint, mode, change_sets)
    registry = build_default_tool_registry()
    names = registry.names()
    assert len(names) == len(set(names))
    tools = [registry.get(n) for n in names]
    assert all(t.effect for t in tools)

    # Tool counts: 75 (77 with 049), +1 KB tool, +1 propose tool here.
    expected = 75 + (2 if presence else 0) + (1 if kb else 0) + (
        1 if change_sets else 0)
    # With change sets on, none of the migrated direct tools is removed
    # (the fake catalog declares only a non-migrated operation).
    assert len(names) == expected

    # The KB tool: present only with its flag; READ; admitted on every
    # read level.
    assert ("search_knowledge_base" in names) is kb
    if kb:
        for level in (Admission.PURE_READ, Admission.READ_ARTIFACT,
                      Admission.PROPOSE):
            assert "search_knowledge_base" in admitted_names(registry, level)

    # The propose tool: PROPOSAL, only with change sets, never at a pure
    # read level.
    proposals = names_with_effect(tools, "PROPOSAL")
    assert (len(proposals) == 1) is change_sets
    for level in (Admission.PURE_READ, Admission.READ_ARTIFACT):
        assert not proposals & admitted_names(registry, level)

    # The catalog derives (the KB and propose tools serve no family).
    cards = derive_cards(registry)
    assert cards

    # The prompt composes: the 049 variant, then the KB rule, then the
    # change-sets rule, each once and only with its flag.
    prompt = loop_mod.agent_system_prompt()
    base = (loop_mod.AGENT_SYSTEM_PROMPT_PRESENCE if presence
            else loop_mod.AGENT_SYSTEM_PROMPT)
    assert prompt.startswith(base)
    assert prompt.count(loop_mod.KB_TOOL_PROMPT_RULE) == (1 if kb else 0)
    assert prompt.count(loop_mod.CHANGE_SETS_PROMPT_RULE) == (
        1 if change_sets else 0)
    if not kb and not change_sets:
        assert prompt is base


def test_all_050_and_052_flags_off_is_the_pinned_pre_050_state(monkeypatch):
    configure(monkeypatch, False, False, False, "off", False)
    registry = build_default_tool_registry()
    assert len(registry.names()) == 75
    assert fingerprint(registry) == HEAD_TOOLS_SHA256
    assert catalog_digest(derive_cards(registry)) == HEAD_CATALOG_DIGEST
    assert hashlib.sha256(loop_mod.agent_system_prompt().encode()
                          ).hexdigest() == HEAD_PROMPT_SHA256


def test_the_kb_tool_does_not_change_the_card_catalog(monkeypatch):
    configure(monkeypatch, False, False, False, "off", False)
    off = catalog_digest(derive_cards(build_default_tool_registry()))
    configure(monkeypatch, False, True, False, "off", False)
    on = catalog_digest(derive_cards(build_default_tool_registry()))
    assert on == off                           # a plane tool, not a family


def test_presence_tools_stay_read_with_the_kb_tool(monkeypatch):
    configure(monkeypatch, True, True, False, "off", False)
    registry = build_default_tool_registry()
    for name in ("check_addressed_history_presence",
                 "search_organization_directory", "search_knowledge_base"):
        assert registry.get(name).effect == "READ"
    assert "search_knowledge_base" in admitted_names(registry,
                                                     Admission.PURE_READ)


def test_active_without_the_kb_tool_fails_startup(monkeypatch):
    from pydantic import ValidationError
    from retriva_gateway.config import Settings
    for name in ("AGENT_PLANE_ROUTER_MODE", "AGENT_INTENT_ROUTER_MODE",
                 "AGENT_KB_TOOL_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AGENT_PLANE_ROUTER_MODE", "active")
    monkeypatch.setenv("AGENT_INTENT_ROUTER_MODE", "active")
    with pytest.raises((ValidationError, ValueError)):
        Settings(_env_file=None)

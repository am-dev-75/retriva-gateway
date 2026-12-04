# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 2, tasks 2.1-2.2 (§13.1, §10.1; D-26): the settings and
their startup validation, the additive request and capability fields."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from retriva_gateway.config import Settings, settings
from retriva_gateway.core.models import ChatRequest
from retriva_gateway.main import app

client = TestClient(app)

ENV = ("AGENT_PLANE_ROUTER_MODE", "AGENT_KB_TOOL_ENABLED",
       "AGENT_PLANE_HINT_ENABLED", "AGENT_PLANE_ROUTER_MIN_CONFIDENCE",
       "AGENT_PLANE_ROUTER_HTTP_TIMEOUT_SECONDS",
       "AGENT_KB_TOOL_TIMEOUT_SECONDS", "AGENT_SYSTEM_KB_ID",
       "AGENT_INTENT_ROUTER_MODE", "AGENT_TOOL_TIMEOUT_SECONDS")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV:
        monkeypatch.delenv(name, raising=False)


def make(monkeypatch, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, str(value))
    return Settings(_env_file=None)


def test_defaults_reproduce_today(monkeypatch):
    s = make(monkeypatch)
    assert s.AGENT_PLANE_ROUTER_MODE == "off"
    assert s.AGENT_KB_TOOL_ENABLED is False
    assert s.AGENT_PLANE_HINT_ENABLED is False
    assert s.AGENT_PLANE_ROUTER_MIN_CONFIDENCE == 0.60
    assert s.AGENT_PLANE_ROUTER_HTTP_TIMEOUT_SECONDS == 12.0
    assert s.AGENT_KB_TOOL_TIMEOUT_SECONDS == 10.0
    assert s.AGENT_SYSTEM_KB_ID == ""


@pytest.mark.parametrize("env", [
    {"AGENT_PLANE_ROUTER_MODE": "bogus"},
    {"AGENT_PLANE_ROUTER_MODE": "shadow"},          # intent router off
    {"AGENT_PLANE_ROUTER_MODE": "active",
     "AGENT_INTENT_ROUTER_MODE": "active"},          # KB tool off
    {"AGENT_PLANE_ROUTER_MIN_CONFIDENCE": "0.49"},
    {"AGENT_PLANE_ROUTER_MIN_CONFIDENCE": "0.96"},
    {"AGENT_PLANE_ROUTER_HTTP_TIMEOUT_SECONDS": "0"},
    {"AGENT_KB_TOOL_TIMEOUT_SECONDS": "0"},
    {"AGENT_KB_TOOL_TIMEOUT_SECONDS": "120"},        # not below the tool one
    {"AGENT_SYSTEM_KB_ID": "a,b"},
    {"AGENT_SYSTEM_KB_ID": "has space"},
    {"AGENT_SYSTEM_KB_ID": "x" * 65},
])
def test_invalid_combinations_fail_startup(monkeypatch, env):
    with pytest.raises((ValidationError, ValueError)):
        make(monkeypatch, **env)


@pytest.mark.parametrize("env", [
    {"AGENT_PLANE_ROUTER_MODE": "shadow", "AGENT_INTENT_ROUTER_MODE": "shadow"},
    {"AGENT_PLANE_ROUTER_MODE": "active", "AGENT_INTENT_ROUTER_MODE": "active",
     "AGENT_KB_TOOL_ENABLED": "true"},
    {"AGENT_PLANE_HINT_ENABLED": "true"},            # the hint stands alone
    {"AGENT_PLANE_ROUTER_MIN_CONFIDENCE": "0.50"},
    {"AGENT_PLANE_ROUTER_MIN_CONFIDENCE": "0.95"},
    {"AGENT_SYSTEM_KB_ID": "retriva-product-guide"},
])
def test_valid_combinations_start(monkeypatch, env):
    make(monkeypatch, **env)


def test_chat_request_plane_hint_is_closed_and_optional():
    assert ChatRequest(message="x").plane_hint is None
    for hint in ("auto", "kb", "data"):
        assert ChatRequest(message="x", plane_hint=hint).plane_hint == hint
    with pytest.raises(ValidationError):
        ChatRequest(message="x", plane_hint="everything")


def test_capabilities_omit_plane_routing_when_the_hint_is_off(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", False)
    body = client.get("/gateway/capabilities").json()
    assert "plane_routing" not in body
    assert set(body) == {"chat", "knowledge_bases", "documents", "ingestion",
                         "artifacts", "folder_upload", "speech_input", "auth"}


def test_capabilities_advertise_plane_routing_when_the_hint_is_on(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", True)
    assert client.get("/gateway/capabilities").json()["plane_routing"] is True
    assert client.get("/api/v2/capabilities").json()["plane_routing"] is True

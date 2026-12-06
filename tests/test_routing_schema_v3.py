# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 1, task 1.10 (§6.2, D-6): the gateway validator for the
router contract v3 accepts closed decisions and rejects every class of
malformed, permissive or free-text output."""

from __future__ import annotations

import pytest

from retriva_gateway.core.routing.schema_v3 import (
    RouterV3Rejected,
    parse_decision_v3,
)

FAMILIES = ("CAMPAIGN", "ORGANIZATION")
BASE = {
    "schema_version": "3", "prompt_version": "3", "planes": ["DATA"],
    "families": ["CAMPAIGN"], "confidence": 0.8, "write_requested": False,
    "attachment_referenced": False, "clarify": False,
    "clarify_reason": None, "language": "it",
    "reason_codes": ["DATA_RECORD_PREDICATE"],
}


def _p(**over):
    return {**BASE, **over}


def _parse(payload, attachment=False):
    return parse_decision_v3(payload, catalog_families=FAMILIES,
                             attachment_present=attachment)


@pytest.mark.parametrize("payload", [
    _p(),
    _p(planes=["DATA", "KB"], families=[]),
    _p(planes=["DATA", "KB"], families=["CAMPAIGN", "ORGANIZATION"]),
    _p(planes=["KB"], families=[]),
    _p(planes=["DATA"], families=[]),          # any read family
    _p(planes=[], families=[], clarify=True, clarify_reason="OUT_OF_SCOPE"),
    _p(write_requested=True, reason_codes=["WRITE_LANGUAGE"]),
    _p(confidence=0), _p(confidence=1),
])
def test_accepted_decisions(payload):
    _parse(payload)


@pytest.mark.parametrize("payload", [
    _p(planes=["KB", "DATA"]),                       # unsorted
    _p(planes=["DATA", "DATA"]),                     # duplicate
    _p(planes=["RAG"]),                              # v2 vocabulary
    _p(planes=["DATA", "KB", "WEB"]),                # too many / unknown
    _p(planes=[], families=[]),                      # empty, no clarify
    _p(planes=["KB"], families=["CAMPAIGN"]),        # family without DATA
    _p(families=["ORGANIZATION", "CAMPAIGN"]),       # unsorted
    _p(families=["A_", "B_", "C_", "D_"]),           # too many
    _p(families=["campaign"]),                       # malformed
    _p(clarify=True, clarify_reason=None),
    _p(clarify=False, clarify_reason="AMBIGUOUS_PLANE"),
    _p(clarify=True, clarify_reason="BECAUSE"),
    _p(confidence=1.01), _p(confidence=-0.1), _p(confidence="0.9"),
    _p(confidence=float("inf")), _p(confidence=True),
    _p(write_requested="no"), _p(language="fr"),
    _p(reason_codes=["FREE_TEXT"]),
    _p(reason_codes=["CROSS_DOMAIN", "CROSS_DOMAIN"]),
    _p(reason_codes=["CROSS_DOMAIN"] * 9),
    _p(schema_version="2"), _p(prompt_version="2"),
    {k: v for k, v in BASE.items() if k != "write_requested"},  # missing
    {**BASE, "sub_question": "quante campagne?"},   # free text
    {**BASE, "tool": "create_campaign"},
    {**BASE, "sql": "SELECT 1"},
    "not a dict", None, [],
])
def test_rejected_schema(payload):
    with pytest.raises(RouterV3Rejected) as exc:
        _parse(payload)
    assert exc.value.category == "schema"


def test_family_outside_gateway_catalog_is_rejected():
    with pytest.raises(RouterV3Rejected) as exc:
        _parse(_p(families=["ACP"]))
    assert exc.value.category == "family"


def test_attachment_referenced_requires_attachment():
    with pytest.raises(RouterV3Rejected) as exc:
        _parse(_p(attachment_referenced=True), attachment=False)
    assert exc.value.category == "attachment"
    assert _parse(_p(attachment_referenced=True),
                  attachment=True).attachment_referenced is True


def test_v2_schema_module_untouched():
    import retriva_gateway.core.routing.schema as v2
    assert v2.SCHEMA_VERSION == "2" and v2.PROMPT_VERSION == "2"

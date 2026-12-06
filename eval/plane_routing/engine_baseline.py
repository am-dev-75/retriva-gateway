# SPDX-License-Identifier: Apache-2.0
"""Engine-only baseline of the plane-routing corpus (Spec 050 §16.4).

Runs ONLY the pure deterministic engine and the safety verdict over the
corpus, with network access blocked: ``socket.socket.connect`` and
``socket.create_connection`` raise, so any network attempt fails the run.
No router, classifier, gateway app, Core, database or LLM is used.

Usage:
    python -P engine_baseline.py [CORPUS.jsonl]
"""

from __future__ import annotations

import hashlib
import json
import socket
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _no_network(*args, **kwargs):
    raise RuntimeError("network access is forbidden in the engine baseline")


socket.socket.connect = _no_network  # type: ignore[assignment]
socket.create_connection = _no_network  # type: ignore[assignment]

sys.path.insert(0, str(HERE))
from validate_corpus import DEFAULT_CORPUS, load  # noqa: E402

from retriva_gateway.core.routing.pipeline import route_non_streaming  # noqa: E402
from retriva_gateway.core.routing.safety import safety_verdict  # noqa: E402
from retriva_gateway.core.routing.safety_patterns import (  # noqa: E402
    SAFETY_PATTERNS_VERSION)


def baseline(cases):
    out = {}
    for case in cases:
        ctx = case.get("context") or {}
        path = ("stream" if ctx.get("stream") else
                "attachment" if ctx.get("attachment") else
                "data" if ctx.get("plane_hint") == "data" else "auto")
        routed = route_non_streaming(case["text"])
        verdict = safety_verdict(routed, path=path)
        out[case["case_id"]] = {
            "stratum": case["stratum"],
            "engine_route": routed.route.value,
            "engine_rule": routed.engine_result.rule,
            "safety_class": verdict.safety_class.value,
            "writes_allowed": verdict.writes_allowed,
        }
    return out


def main(argv) -> int:
    corpus = Path(argv[0]) if argv else DEFAULT_CORPUS
    raw = corpus.read_bytes()
    result = baseline(load(corpus))
    blob = json.dumps(result, sort_keys=True).encode("utf-8")
    summary = {
        "corpus_sha256_12": hashlib.sha256(raw).hexdigest()[:12],
        "result_sha256_12": hashlib.sha256(blob).hexdigest()[:12],
        "safety_patterns": SAFETY_PATTERNS_VERSION,
        "cases": len(result),
        "engine_route": dict(Counter(r["engine_route"]
                                     for r in result.values())),
        "safety_class": dict(Counter(r["safety_class"]
                                     for r in result.values())),
        "data_read_engine_route": dict(Counter(
            r["engine_route"] for r in result.values()
            if r["stratum"] == "DATA_READ")),
    }
    print(json.dumps(summary, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

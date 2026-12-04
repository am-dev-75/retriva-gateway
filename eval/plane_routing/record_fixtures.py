# SPDX-License-Identifier: Apache-2.0
"""Record router v3 fixtures from the owner-validated corpus (Spec 050
task 4.2, OP-18).

    python eval/plane_routing/record_fixtures.py [--corpus FILE]
        [--max-calls N] [--out DIR] [--prompt-digest HEX]       # dry run
    ... --live --max-calls N                                     # records

The default is a DRY RUN: it lists what would be sent and how many calls
it would make, and touches no network.  ``--live`` calls Core's
classification endpoint (the configured EU router) and needs an explicit
``--max-calls`` cost bound; it never makes more than one call per case.

Only owner-validated cases are recorded (OWNER_VALIDATED, OWNER_EDITED).
The corpus is synthetic.  Cases whose served path makes no router call
(commands, T3-T5, streaming, hinted turns) are skipped.  The output file
starts with a ``{"catalog_digest": ...}`` line, so the replay refuses it
once the catalog changes, and holds one ``{"case_id", "decision",
"latency_ms"}`` (or ``"failure"``) line per recorded case.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from validate_corpus import GATE_STATUSES, load  # noqa: E402

from retriva_gateway.agent.tools import build_default_tool_registry  # noqa: E402
from retriva_gateway.config import settings  # noqa: E402
from retriva_gateway.core.routing import router_v3 as r3  # noqa: E402
from retriva_gateway.core.routing.catalog_v3 import build_catalog_v3  # noqa: E402
from retriva_gateway.core.routing.messages import detect_language  # noqa: E402
from retriva_gateway.core.routing.pipeline import route_non_streaming  # noqa: E402
from retriva_gateway.core.routing.plane_resolution import (  # noqa: E402
    router_call_needed,
)
from retriva_gateway.core.routing.safety import safety_verdict  # noqa: E402

HERE = Path(__file__).resolve().parent
DEFAULT_CORPUS = HERE / "corpus-v1.jsonl"
DEFAULT_OUT = HERE / "fixtures"


def _path(case) -> str:
    ctx = case.get("context") or {}
    if ctx.get("stream"):
        return "stream"
    if ctx.get("plane_hint") in ("kb", "data"):
        return "hint"
    return "attachment" if ctx.get("attachment") else "auto"


def plan(cases):
    """The calls a recording would make: ``(case, verdict, path)``."""
    out = []
    for case in cases:
        if case["label_status"] not in GATE_STATUSES:
            continue
        path = _path(case)
        if path in ("stream", "hint"):
            continue
        verdict = safety_verdict(route_non_streaming(case["text"]),
                                 path=path)
        if router_call_needed(verdict, path, "active"):
            out.append((case, verdict, path))
    return out


def build_requests(planned, catalog):
    for case, verdict, path in planned:
        ctx = case.get("context") or {}
        previous = None
        if ctx.get("previous_planes"):
            previous = (tuple(ctx["previous_planes"]),
                        tuple(ctx.get("previous_families") or ()))
        yield case, r3.build_v3_request(
            case["text"], language=detect_language(case["text"]),
            verdict=verdict, catalog_payload=catalog.payload(),
            correlation_id=f"rec-{case['case_id']}"[:128],
            previous=previous,
            attachment_present=bool(ctx.get("attachment")))


async def record(planned, catalog, transport, *, max_calls, clock=time.perf_counter):
    """One call per case, at most ``max_calls``.  Never raises."""
    lines, calls = [], 0
    for case, request in build_requests(planned, catalog):
        if calls >= max_calls:
            break
        calls += 1
        outcome = await r3.call_router_v3(
            request, transport=transport,
            catalog_families=catalog.family_names(),
            attachment_present=request["hints"]["attachment_present"],
            clock=clock)
        line = {"case_id": case["case_id"],
                "latency_ms": int(outcome.latency_seconds * 1000)}
        if outcome.decision is not None:
            line["decision"] = outcome.decision.model_dump(mode="json")
        else:
            line["failure"] = outcome.failure
        lines.append(line)
    return lines, calls


def output_name(prompt_digest: str, catalog_digest: str) -> str:
    return f"router-v3-{prompt_digest[:12] or 'unknown'}-{catalog_digest[:12]}.jsonl"


def main(argv) -> int:
    def arg(flag, default=None):
        return argv[argv.index(flag) + 1] if flag in argv else default

    corpus = Path(arg("--corpus", DEFAULT_CORPUS))
    out_dir = Path(arg("--out", DEFAULT_OUT))
    max_calls = int(arg("--max-calls", "0"))
    prompt_digest = arg("--prompt-digest", "")
    live = "--live" in argv

    previous = settings.AGENT_CRM_PRESENCE_TOOLS_ENABLED
    settings.AGENT_CRM_PRESENCE_TOOLS_ENABLED = True     # as the replay
    try:
        catalog = build_catalog_v3(build_default_tool_registry())
    finally:
        settings.AGENT_CRM_PRESENCE_TOOLS_ENABLED = previous
    planned = plan(load(corpus))
    by_language = {}
    for case, _, _ in planned:
        by_language[case["language"]] = by_language.get(case["language"], 0) + 1
    summary = {"mode": "live" if live else "dry-run",
               "calls_needed": len(planned), "by_language": by_language,
               "catalog_digest": catalog.digest[:12],
               "max_calls": max_calls}
    if not live:
        print(json.dumps(summary, indent=1))
        return 0
    if max_calls < 1:
        print("--live needs --max-calls N (the cost bound)", file=sys.stderr)
        return 2
    if len(planned) > max_calls:
        print(f"{len(planned)} calls are needed but --max-calls is "
              f"{max_calls}; raise it or narrow the corpus", file=sys.stderr)
        return 2
    transport = r3.CoreEndpointRouterV3(
        timeout_seconds=settings.AGENT_PLANE_ROUTER_HTTP_TIMEOUT_SECONDS)
    lines, calls = asyncio.run(record(planned, catalog, transport,
                                      max_calls=max_calls))
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / output_name(prompt_digest, catalog.digest)
    meta = {"catalog_digest": catalog.digest,
            "prompt_digest": prompt_digest,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "calls": calls}
    path.write_text("".join(json.dumps(x, sort_keys=True) + "\n"
                            for x in [meta, *lines]), encoding="utf-8")
    failed = sum(1 for x in lines if "failure" in x)
    print(json.dumps({**summary, "calls_made": calls, "failures": failed,
                      "written": str(path)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

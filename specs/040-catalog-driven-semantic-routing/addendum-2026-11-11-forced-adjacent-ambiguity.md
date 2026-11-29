# Addendum — forced adjacent ambiguity enters read-only admission (2026-11-11)

Status: ACCEPTED by the owner on 2026-11-29 through Spec 050 OP-13
(`retriva-gateway/specs/050-capability-grounded-multi-plane-routing/`),
with its admission amended by Spec 050 U-3 / D-32 / D-23: on Spec 050
Phase 1 the adjacent-ambiguity class enters the forced `READ_ARTIFACT`
loop instead of `destructive=False` admission (recorded in ADR-049).
Scope: Gateway forced-routing override (`force_deterministic`)
Governing specs: Spec 040 (catalog-driven semantic routing) and its
2026-11-09 routing-override addendum; Spec 001 (deterministic safety
layer); ADR-045

## Context

With the WebUI "Database aziendale" switch active, a company-conditioned
campaign-membership question in Italian — asking whether a named company
has already been included in past campaigns — returned the campaign-family
clarification:

> Vuoi una panoramica del monitoraggio campagne, oppure vuoi analizzare
> il pubblico di una campagna?

The synthetic reproduction is:

> L'azienda Demo Acme S.r.l. è già stata inclusa in una delle campagne
> passate?

The deterministic engine classifies this turn as:
`intent=CLARIFICATION_REQUIRED`,
`reasons={NO_DETERMINISTIC_MATCH, WORKFLOW_ADJACENT}`,
`families={CAMPAIGN}`, route `CLARIFY`.  The forced override treats every
`CLARIFY` as terminal and serves the family clarification.

This is a defect of the 2026-11-09 addendum's scoping, not a vocabulary
gap.  That addendum listed "ambiguous workflow turns" among terminal
outcomes, conflating two different classes:

- **safety-terminal clarifies** — guards, vetoes, unresolved resources,
  unavailable/unsupported vocabulary, multi-intent, follow-up-context
  shapes, and consequential candidates; and
- **coverage clarifies** — the pure workflow-adjacent ambiguity class,
  where a company-conditioned data QUESTION merely mentions a family
  noun and no deterministic operation is claimed.

The override's own principle is that it changes **plane selection only**.
A pure adjacent-ambiguity turn is exactly the non-terminal case the
override was designed to move onto the Company Intelligence plane.

## Decision

Under `force_deterministic=true`, the pure workflow-adjacent-ambiguity
class enters the read-only agent loop (`_FORCED_READ_ONLY_AGENT`)
instead of being served as a terminal clarification.

Closed predicate (all conditions must hold):

- decision intent is `CLARIFICATION_REQUIRED` or `AMBIGUOUS`;
- decision reason set is **exactly**
  `{NO_DETERMINISTIC_MATCH, WORKFLOW_ADJACENT}`;
- the engine result carries **no** consequential operations;
- the engine result is **not** unavailable-vocabulary;
- there is **no** claimed or resolved workflow context
  (`routed.claimed is None and routed.resolved is None`).

The reason-set equality excludes `CONSEQUENTIAL_CANDIDATE`,
`MULTI_INTENT`, `GUARD_RESOURCE_UNRESOLVED`, `CONSEQUENTIAL_UNAVAILABLE`,
`FOLLOWUP_CONTEXT`, and every veto-added reason.  The explicit
unavailable-vocabulary and consequential-operation checks are
defense-in-depth and keep the unchanged terminal classes terminal even if
a future engine change adds one of those markers without adding a reason.

Unchanged and still terminal with the flag ON:

- consequential candidate shapes (for example "Commit the batch.");
- multi-intent turns;
- guard failures / unresolved consequential resources;
- unavailable or unsupported vocabulary;
- follow-up-context clarifies and every deterministic veto.

Flag absent/false remains byte-identical: `_forced_agent_route` is only
reached when the flag is true, and no non-forced path changes.

## Why the switch does not bypass the safety layer

The switch forces the data PLANE: company data instead of the document
knowledge base.  It never bypasses the deterministic safety layer,
which runs first in every mode.

The previous defect was not that the safety layer ran; it was that the
override treated every safety-layer clarification as final.  A harmless
coverage question that merely mentioned a campaign noun was therefore
bounced even though it was a read-only data question.

After this amendment only safety-critical clarifications remain final
with the switch on: an ambiguous write command (for example, committing
a batch), multi-action requests, guard failures, unavailable vocabulary,
and follow-up-context ambiguity.  That is deliberate.  A UI switch
selects where an answer comes from; it must never loosen the protection
around commands that modify data.

## Observability

No new metric labels.  The existing content-free
`routing_decision_total{route, source="forced_override"}` pair already
distinguishes `AGENT_LOOP` (the new adjacent-ambiguity case) from
`CLARIFY` (terminal).  The log line keeps its categorical shape
(`served_route`, `safety_route`, `intent`, `reason_codes`).

## D-4 freeze

No deterministic recall vocabulary was added or changed.
`deterministic.py`, `core/intent.py`, and `taxonomy.py` are untouched.
The predicate reuses the engine's existing closed reason set; it adds no
phrasing, no family, and no new classified intent.

## Known limitation (second gap, addressed separately)

Even with the routing fix, the agent loop cannot answer by company name
unless it can resolve the name to a canonical `organization_id`.  The
additive, read-only organization-name lookup (Spec 041,
`retriva-crm-assistant/specs/041-organization-name-lookup/`) closes that
gap through a tenant-scoped CRM search route and the
`search_organizations` gateway tool.  This addendum does not itself add
any tool or route.

## Verification

- The incident-class message with the flag ON returns
  `_FORCED_READ_ONLY_AGENT` in `off`, `shadow`, and `active` modes.
- The classification is pinned (`CLARIFICATION_REQUIRED`,
  `{NO_DETERMINISTIC_MATCH, WORKFLOW_ADJACENT}`, `CAMPAIGN`).
- Consequential candidate, guard-failure, multi-intent, unavailable
  vocabulary, and follow-up-context turns stay terminal with the flag ON.
- Flag-absent behavior and streaming fall-through are unchanged.
- Full gateway suite versus the captured baseline; no new failures.

The operational acceptance gate is the owner's deployed walkthrough:
toggle ON, ask the incident-class question, and verify the answer is
produced from `search_organizations` followed by
`get_company_campaign_history`.  That walkthrough is not performed by
this change.

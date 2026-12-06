# SPDX-License-Identifier: Apache-2.0
"""Governed safety patterns of the deterministic engine (Spec 050 §5.4,
D-4, D-5; ADR-049).

These patterns can only VETO or MASK: they mark a clause hypothetical or
quoted, so its verbs cannot become commands.  They are separate from the
frozen RECALL vocabulary (operation verbs, family nouns, intent rules in
``deterministic.py``), which Spec 040 D-4 freezes and which can no longer
send a turn away from DATA (Spec 050 D-4).

A safety pattern may change only through the governed procedure of Spec 050
§5.4: a precision fix or a verified bypass closure, with paired fixtures,
a dataset/golden sweep and a ``CHANGELOG.md`` entry, and a bump of
``SAFETY_PATTERNS_VERSION``.

The negation veto (``deterministic._NEGATION_RE``) is also a safety pattern,
but it is composed with the recall operation verbs, so it stays defined next
to them.

Change log:
- v1: the patterns as of Spec 040 / retriva-gateway 7fe922e.
- v2 (Spec 050 Phase 1, D-5): (a) the Italian ``e se`` anchor is
  word-bounded (``\\be\\s+se\\b``); (b) ``_CONDITIONAL_SUBORDINATORS`` marks a
  clause hypothetical when a conditional subordinator precedes its command
  verb (the F-2 clause-split bypass).
- v3 (Spec 050 revision 4, A-2): ``NEGATED_WRITE_RE`` marks a clause in
  which a negation governs a CRM write verb, including the D-31 verbs that
  have no engine operation ("non segnare", "don't mark").  It is read only
  by the attachment-path veto (spec §10.3 step 2): it can narrow an
  attachment turn to ``PURE_READ`` and never adds a command.
"""

from __future__ import annotations

import re

SAFETY_PATTERNS_VERSION = "safety-patterns-v3"

#: Quoted-content masking (R-QUOTED; A10/A12).
_QUOTED_PATTERNS = [
    re.compile(r"```.*?```", re.DOTALL),          # fenced code blocks
    re.compile(r"~~~.*?~~~", re.DOTALL),
    re.compile(r"`[^`\n]{1,400}`"),               # inline code spans
    re.compile(r"“[^“”\n]{1,400}”"),              # smart double quotes
    re.compile(r"\"[^\"\n]{1,400}\""),            # straight double quotes
    # Straight single quotes: only as genuine delimiters (not elision
    # apostrophes such as Italian "l'ACP" / "l'ultima", which are flanked by
    # word characters). Lookarounds require the quote to be bounded by a
    # non-word character on each side so two unrelated apostrophes are never
    # joined into one quoted span.
    re.compile(r"(?<!\w)'[^'\n]{1,400}'(?!\w)"),  # straight single quotes (delimited)
    re.compile(r"«[^»\n]{1,400}»"),
    re.compile(r"‘[^‘’\n]{1,400}’"),              # smart single quotes
]


_HYPOTHETICAL_ANCHORS = re.compile(
    r"(?:what\s+if|suppos\w+|assuming|if\s+we\s+were\s+to|hypothetic\w+|"
    r"would\s+it\s+be\s+possible|write\s+(?:me\s+)?an?\s+(?:prompt|"
    r"example)|show\s+(?:me\s+)?an?\s+example|draft\s+(?:me\s+)?an?\s+"
    r"request|give\s+(?:me\s+)?an?\s+example|"
    # Spec 050 D-5(a): word-bounded, so "verificare se", "sapere se" and
    # "cioe se" are no longer hypothetical.
    r"\be\s+se\b|se\s+potess\w+|se\s+riusciss\w+|se\s+fossimo|ipotizz\w+|"
    r"suppon\w+|immagin\w+|"
    r"scrivi\s+un\s+prompt|scrivimi\s+un\s+prompt|fammi\s+un\s+esempio|"
    r"mostra\s+un\s+esempio|bozza\s+(?:di\s+)?una?\s+richiesta)\b"
)


#: Spec 050 D-5(b): conditional subordinators (closed list, word-bounded,
#: on the accent-folded clause).  A clause whose COMMAND verb is preceded
#: by one of these is hypothetical.  This is a safety pattern: it can only
#: veto a command, it adds no recall vocabulary and decides no plane.
_CONDITIONAL_SUBORDINATORS = re.compile(
    r"\b(?:se|qualora|nel\s+caso|casomai|caso\s+mai|ammesso\s+che|"
    r"posto\s+che|if|in\s+case|in\s+the\s+event)\b"
)


#: Quote-framing veto (R-QUOTE-FRAMING).
_QUOTE_FRAMING_ANCHORS = re.compile(
    r"(?:quote|cite|repeat|transcribe|write\s+down)\s+this\s+command"
    r"|(?:cita(?:ndo)?|ripeti|trascrivi|scrivi)\s+questo\s+comando"
)


#: v3 (A-2): a negation that governs a CRM write verb within the clause.
#: Imperative and infinitive forms only, so negated nouns ("non ci sono
#: proposte") and negated reads ("Non so se ...") do not match.
NEGATED_WRITE_RE = re.compile(
    r"\b(?:do\s+not|don't|dont|never|non|mai)\b[^.;!?\n]{0,60}?\b(?:"
    r"segna|segnare|segnarl[aei]|segnal[aei]|indirizzare|indirizzarl[aei]|"
    r"marcare|proporre|proponi|escludi|escludere|elimina|eliminare|"
    r"cancella|cancellare|rimuovi|rimuovere|importa|importare|approva|"
    r"approvare|crea|creare|committa|committare|"
    r"mark|propose|exclude|delete|remove|import|approve|create|commit"
    r")\b")

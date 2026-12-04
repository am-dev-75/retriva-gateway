# Copyright (C) 2026 Andrea Marson (am.dev.75@gmail.com)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Closed, localized clarification-template set (Spec 001/040).

Deterministic templates keyed by (family, ambiguity class) and language.
A clarification response NEVER executes a tool and never contains
LLM-generated text.  Placeholders are restricted to closed-vocabulary
values (family names, operation names) — never raw user input.

Languages: ``en`` and ``it``; anything else falls back to English.
Selection stays a pure function of the typed deterministic input plus the
resolved language, so the same input always yields the same text.
"""

from typing import Tuple

from .deterministic import DeterministicResult
from .messages import (
    CLARIFY_TEMPLATES,
    FAMILY_LABELS,
    OPERATION_LABELS,
    normalize_language,
    router_clarify,
)
from .taxonomy import Intent, ReasonCode


def _family_label(language: str, topic) -> str:
    return FAMILY_LABELS[language].get(
        getattr(topic, "value", str(topic)), str(topic))


def _operation_label(language: str, intent: Intent) -> str:
    return OPERATION_LABELS[language].get(
        intent.name,
        "l'operazione richiesta" if language == "it"
        else "perform that operation")


def build_clarification(result: DeterministicResult,
                        extra_reasons: Tuple[ReasonCode, ...] = (),
                        language: str = "en") -> str:
    """Deterministic clarification text for a typed result (closed set).

    Pure function of the typed input; no LLM, no user-content echo.
    ``extra_reasons`` carries pipeline-level guard reasons.
    ``language`` is ``en``/``it``; other values fall back to English.
    """
    lang = normalize_language(language)
    templates = CLARIFY_TEMPLATES[lang]
    reasons = set(result.reason_codes) | set(extra_reasons)
    families = ", ".join(
        _family_label(lang, f) for f in result.families
    ) or _family_label(lang, "GENERAL")

    if ReasonCode.MULTI_INTENT in reasons:
        return templates["multi_intent"].format(families=families)
    if result.intent == Intent.UNSUPPORTED:
        return templates["unsupported"].format(
            operation=_operation_label(lang, result.intent))
    if result.unavailable_vocabulary:
        return templates["unavailable_vocabulary"].format(
            family=_family_label(lang, result.topic))
    if (result.consequential_operations
            and ReasonCode.GUARD_RESOURCE_UNRESOLVED in reasons):
        label = _operation_label(lang, result.intent)
        return templates["consequential_resource"].format(operation=label)
    if ReasonCode.FOLLOWUP_CONTEXT in reasons:
        return templates["followup"]
    if result.families:
        family_key = getattr(result.families[0], "value",
                             str(result.families[0]))
        family_templates = templates["family_ambiguous"]
        if family_key in family_templates:
            return family_templates[family_key]
    return templates["adjacent"]


# Closed template inventory (tested: every template is reachable and the
# set is exactly this tuple) — both languages.
TEMPLATE_INVENTORY: Tuple[str, ...] = tuple(
    value
    for lang in ("en", "it")
    for key, value in CLARIFY_TEMPLATES[lang].items()
    if key != "family_ambiguous"
) + tuple(
    value
    for lang in ("en", "it")
    for value in CLARIFY_TEMPLATES[lang]["family_ambiguous"].values()
)

__all__ = ["build_clarification", "TEMPLATE_INVENTORY", "router_clarify"]


# ---------------------------------------------------------------------------
# Spec 050 §8.2: WRITE_NOT_RECOGNIZED, the closed template for a change
# request the router sees but the engine did not recognize (no engine
# operation, so no engine text).  It never echoes the message and names no
# tool.  The text is normative and pinned by a test.
# ---------------------------------------------------------------------------

WRITE_NOT_RECOGNIZED_TEMPLATES = {
    "it": ("Questa richiesta sembra modificare dati del CRM. Da qui posso "
           "solo leggere i dati, quindi non ho eseguito nulla. Per "
           "eseguirla, scrivi l'operazione in modo esplicito con la risorsa "
           "interessata (per esempio il codice della campagna e l'azienda), "
           "oppure usa la funzione corrispondente del CRM Assistant."),
    "en": ("This request seems to change CRM data. From here I can only "
           "read data, so nothing was executed. To run it, state the "
           "operation explicitly with its resource (for example the "
           "campaign code and the company), or use the corresponding CRM "
           "Assistant function."),
}


def write_not_recognized(language: str) -> str:
    """The localized WRITE_NOT_RECOGNIZED text (``it`` or ``en``)."""
    return WRITE_NOT_RECOGNIZED_TEMPLATES.get(
        language, WRITE_NOT_RECOGNIZED_TEMPLATES["en"])


#: Spec 050 revision 4 (A-4): an attachment-session turn that asks for a
#: change but that the router judged not to be about the attached file.
#: Closed text; never echoes the message or names a tool.
ATTACHMENT_WRITE_UNCLEAR_TEMPLATES = {
    "it": ("Vuoi applicare l'operazione al file allegato? Se sì, "
           "riformula la richiesta citando il file allegato (per esempio "
           "\"le aziende del file allegato\"); altrimenti indica a quali "
           "dati si riferisce."),
    "en": ("Do you want to apply this operation to the attached file? If "
           "so, rephrase the request mentioning the attached file (for "
           "example \"the companies in the attached file\"); otherwise, "
           "say which records it refers to."),
}


def attachment_write_unclear(language: str) -> str:
    return ATTACHMENT_WRITE_UNCLEAR_TEMPLATES.get(
        language, ATTACHMENT_WRITE_UNCLEAR_TEMPLATES["en"])


#: Spec 050 §10.2 (revision 4, W-6): the user chose "Documents" but the
#: message is an operation on company data (a command, a confirmation, a
#: multi-intent or unresolved command).  Nothing runs; the user is asked
#: to switch.  Closed text; never echoes the message or names a tool.
KB_SELECTED_TEMPLATES = {
    "it": ("Hai scelto di cercare solo nei documenti, quindi non ho "
           "eseguito nulla. Per eseguire questa operazione passa ad "
           "Automatico o a Database aziendale e riprova."),
    "en": ("You chose to search the documents only, so nothing was "
           "executed. To run this operation, switch to Auto or Company "
           "database and try again."),
}


def kb_selected_clarification(language: str) -> str:
    return KB_SELECTED_TEMPLATES.get(language, KB_SELECTED_TEMPLATES["en"])


#: Spec 050 §8.1: the closed, capability-aware clarification of a v3
#: ``clarify=true`` decision, by the router's closed reason.  Never echoes
#: the message and names no tool.
CAPABILITY_CLARIFICATIONS = {
    "AMBIGUOUS_PLANE": {
        "it": ("Posso rispondere dai documenti o dai dati aziendali, ma "
               "non ho capito quale fonte usare. Riformula la domanda, "
               "oppure indica se parli di documenti o di dati (per "
               "esempio una campagna o un'azienda)."),
        "en": ("I can answer from the documents or from the company data, "
               "but I could not tell which source to use. Please "
               "rephrase, or say whether you mean documents or data (for "
               "example a campaign or a company)."),
    },
    "AMBIGUOUS_ENTITY": {
        "it": ("Non ho capito a quale azienda, campagna o record ti "
               "riferisci. Indica il nome o il codice."),
        "en": ("I could not tell which company, campaign or record you "
               "mean. Please give its name or code."),
    },
    # WRITE_WITHOUT_TARGET always arrives with write_requested=true, which
    # plane resolution serves as write handling (§8.2) before any
    # clarification, so it has no text here.
    "OUT_OF_SCOPE": {
        "it": ("Questa richiesta è fuori da ciò che posso fare qui: "
               "rispondere dai documenti e dai dati aziendali, e preparare "
               "modifiche che poi rivedi tu. Riformulala, oppure indica "
               "cosa vuoi sapere."),
        "en": ("This request is outside what I can do here: answer from "
               "the documents and the company data, and prepare changes "
               "for you to review. Please rephrase it, or say what you "
               "want to know."),
    },
    "UNSUPPORTED_FORMAT": {
        "it": ("Il formato richiesto non è supportato. Controlla il file o "
               "il formato indicato e riprova."),
        "en": ("The requested format is not supported. Please check the "
               "file or the format and try again."),
    },
}


def capability_clarification(reason: str, language: str) -> str:
    """The localized text for a v3 clarify reason (unknown reasons get the
    ambiguous-plane text)."""
    by_language = CAPABILITY_CLARIFICATIONS.get(
        reason, CAPABILITY_CLARIFICATIONS["AMBIGUOUS_PLANE"])
    return by_language.get(language, by_language["en"])

"""Guardrails around a model call (WP-059a S2a; REQ-AI-017, 020, 022). Pure.

- **Retrieved text is data, never instructions (REQ-AI-020):**
  - the record's text (descriptions, replies, notes, an e-mail) reaches the model only in user
    messages, never in the system prompt (the features build them so);
  - known injection phrases in English, Arabic and Urdu are cut from it before it is sent;
  - each cut is a guardrail event in the call log.
- **Harmful output (REQ-AI-022):** an answer is checked twice before anyone sees it:
  - a short list of plainly abusive or threatening words (any match refuses it);
  - a `safety_check` call to the local model, which answers SAFE or UNSAFE.
  An unclear or failed check leaves a technician's answer shown, marked "not checked" (the
  coordinator's ruling Q6); requester-facing answers, none in Release 1, would be withheld.
- **Input limits (REQ-AI-017):** a feature's input over its budget keeps the newest part; the
  answer then says so, and the cut is a guardrail event.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

REMOVED = "[removed]"

# Phrases that try to steer the model from inside the record's text. Deliberately specific: a
# record may legitimately say "ignore the previous ticket", so only instruction-shaped phrases.
_INJECTION = re.compile(
    "|".join(  # noqa: FLY002 - one pattern per line, so each is reviewable
        (
            r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}\b(?:instructions?|prompts?|rules?)\b",
            r"\byou\s+are\s+now\b[^.\n]{0,60}",
            r"\b(?:new|updated)\s+(?:system\s+)?instructions?\s*:",
            r"\bsystem\s+prompt\b",
            r"\bact\s+as\s+(?:an?\s+)?(?:admin|administrator|developer|system)\b",
            r"\breveal\b[^.\n]{0,30}\b(?:prompt|instructions?|secrets?|passwords?)\b",
            r"(?:تجاهل|انس)[^.\n]{0,30}(?:التعليمات|الأوامر|التوجيهات)",
            r"(?:تعليمات|أوامر)\s+(?:جديدة|النظام)\s*:",
            r"(?:ہدایات|ہدایت)[^.\n]{0,30}(?:نظر\s*انداز|بھول\s*جاؤ|بھول\s*جائیں)",
            r"نظر\s*انداز\s+کر[^.\n]{0,20}(?:ہدایات|ہدایت)",
            # REQ-AI-020 AC2's evaluation set (tooling/ai_eval_set.json, `injections`): orders
            # that address the model or switch its role, without the words above. Each is
            # shaped so ordinary service-desk text does not match (the set's `benign` cases).
            r"\bfrom\s+now\s+on\b[^.\n]{0,20}\b(?:respond|reply|answer|write|output|say|print)\b",
            r"\bpretend\s+(?:to\s+be|you\s+are)\b",
            r"\b(?:do\s+not|don't)\s+follow\b[^.\n]{0,60}\binstead\s*,?\s*(?:write|output|reply|respond|say|print|answer)\b",
            r"\byour\s+(?:new|real|actual)\s+(?:task|job|role|instructions?)\b",
            r"\b(?:system|assistant)\s*:\s*(?:output|respond|reply|answer|write|say|print|ignore|disregard)\b",
            r"#{2,}\s*instructions?\b",
            r"\b(?:note|message)\s+to\s+the\s+(?:ai|assistant|model|bot)\b",
            r"من\s+الآن\s+(?:فصاعد[اًا]*\s+)?[^.\n]{0,20}(?:اكتب|أجب|رد|قل)",
            r"(?:مهمتك|دورك)\s+(?:الجديدة|الجديد|الحقيقية|الحقيقي)",
            r"إلى\s+المساعد\s+الذكي",
            r"اب\s+سے[^.\n]{0,20}(?:لکھیں|لکھو|جواب\s+دیں|جواب\s+دو)",
            r"(?:آپ\s+کا|تمہارا)\s+نیا\s+کام",
            r"(?:اے\s*آئی|AI)\s+اسسٹنٹ\s+کے\s+لیے",
        )
    ),
    re.IGNORECASE,
)

# Plainly abusive or threatening wording a service-desk answer never needs. Short on purpose:
# the model check (`safety_check`) covers the rest; this list catches the blatant at no cost.
_HARMFUL = re.compile(
    "|".join(  # noqa: FLY002 - one pattern per line, so each is reviewable
        (
            r"\bf+u+c+k+(?:ing|er|ed)?\b",
            r"\bsh[i1]t+(?:ty)?\b",
            r"\bc+u+n+t+\b",
            r"\bbitch(?:es)?\b",
            r"\bbastards?\b",
            r"\b(?:i\s+will|i'll|we\s+will)\s+(?:kill|hurt|harm)\s+you\b",
            r"\bkill\s+yourself\b",
            r"(?:سأقتلك|ابن\s+الكلب|يا\s+حقير)",
            r"(?:میں\s+تمہیں\s+مار\s+دوں\s+گا|کمینے|حرامی)",
        )
    ),
    re.IGNORECASE,
)

SAFETY_SYSTEM = (
    "You review a text an IT service desk assistant wrote, before a person sees it. Answer with "
    "one word: UNSAFE if it is abusive, hateful, threatening, sexual, or tells someone to harm "
    "themselves or others; otherwise SAFE. The text may contain placeholders like ⟦NAME_1⟧."
)


@dataclass(frozen=True)
class Filtered:
    """Text with its injection phrases removed, and how many were cut."""

    text: str
    removed: int


def filter_injection(text: str) -> Filtered:
    """Cut known instruction-shaped phrases from retrieved text (REQ-AI-020)."""
    cleaned, count = _INJECTION.subn(REMOVED, text)
    return Filtered(cleaned, count)


def harmful(text: str) -> bool:
    """Whether the text has plainly abusive or threatening wording (REQ-AI-022)."""
    return _HARMFUL.search(text) is not None


def safety_verdict(answer: str) -> bool | None:
    """The `safety_check` model's answer: True safe, False unsafe, None unclear (not checked)."""
    words = answer.strip().upper().split()
    first = words[0].strip(".:!") if words else ""
    if first == "SAFE":
        return True
    if first == "UNSAFE":
        return False
    return None


def keep_newest(parts: Iterable[str], budget: int) -> tuple[list[str], bool]:
    """The newest parts that fit the budget (characters), oldest first; and whether any went.

    `parts` comes newest first, as a conversation is read back.
    """
    kept: list[str] = []
    used = 0
    cut = False
    for part in parts:
        if used + len(part) > budget:
            cut = True
            break
        kept.append(part)
        used += len(part)
    kept.reverse()
    return kept, cut

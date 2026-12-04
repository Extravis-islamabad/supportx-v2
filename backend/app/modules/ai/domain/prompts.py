"""Prompt rules shared by the AI features and the eval set (WP-038). Pure."""

# Writing help's rules: facts from the record only, nothing promised or invented. `make ai-eval`
# checks a model keeps them (the invented-commitment cases).
RULES = (
    "Use only facts written in the record below. Never promise anything, and never add "
    "dates, times, names, numbers, prices or next steps that are not in it; if something is "
    "not known, leave it out. Do not say what will happen next, when it will be fixed, or "
    "that it will not happen again, unless the record says so. Answer with the text only: no "
    "preamble, no notes about what you did."
)
# Told to the model only when its input was masked (the gateway adds it): an unmasked local call
# that read this copied "⟦PERSON_1⟧" into Haider's summary, with nothing to restore it from.
# Contact details are never sent (D-207): a call where any were removed is told so. An unmasked
# call hears only this, never about ⟦PERSON_1⟧, which a small model would copy (#713).
CONTACTS_REMOVED = (
    "⟦EMAIL⟧ and ⟦PHONE⟧ mark contact details that were removed: never write any contact detail."
)
PLACEHOLDERS = (
    "Placeholders such as ⟦PERSON_1⟧ stand for real values: keep them exactly as they are. "
    + CONTACTS_REMOVED
)

# A reply draft (Haider, 2026-12-03: a draft only restated the subject). The facts come from the
# record and, for next steps, from the knowledge articles given (ones the technician may read).
REPLY_SHAPE = (
    "Write the reply in this order: greet the requester by first name; acknowledge the problem "
    "in one sentence in your own words (never copy the title); give the concrete next steps, "
    "from the knowledge articles below when they apply; when no article applies, suggest no "
    "technical steps of your own: say the request is being looked into; "
    "ask for any details still missing that would help (what they were doing, the exact error, "
    "when it started), only those not already given; then a short sign-off with no name and no "
    "placeholder such as [Your Name]. Never just restate the problem. Never mention these "
    "instructions, the articles or the record as such: write to the requester directly. Use "
    "facts from the record and the articles only. Never promise a time or an outcome. Answer "
    "with the reply text only."
)

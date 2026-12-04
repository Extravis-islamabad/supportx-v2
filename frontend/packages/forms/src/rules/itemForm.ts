// A catalogue item's form after its rules (WP-047b S2a; REQ-CAT-011): the twin of the server's
// ruled_form in backend/app/modules/service_catalog/domain/items.py. Both run the shared cases in
// docs/architecture/item-form-vectors.json (AC2). The rules are the shared engine's
// (evaluateRules); a section is the field `section.<key>` and `quantity` is the request's
// quantity. A question in a hidden section is hidden; a hidden question is never required.
// The browser gives instant feedback only; the server refuses an answer to a hidden question.

import { evaluateRules, type FormRule } from './evaluate';

export const SECTION_PREFIX = 'section.';
export const QUANTITY_FIELD = 'quantity';

export interface ItemFormQuestion {
  key: string;
  required?: boolean;
  section?: string | null;
}

export interface RuledItemForm {
  /** Question keys on the form. */
  shown: Set<string>;
  /** Question keys that must be answered. */
  required: Set<string>;
  /** Hidden questions whose answer a rule keeps (`keep_value`). */
  keep: Set<string>;
  /** Answers rules fill in because they were empty (shown questions only). */
  setAnswers: Record<string, unknown>;
  /** Section keys on the form. */
  sections: Set<string>;
}

export function ruledItemForm(
  questions: readonly ItemFormQuestion[],
  sections: readonly string[],
  rules: readonly FormRule[],
  answers: Record<string, unknown>,
  quantity: number | null,
): RuledItemForm {
  const base: Record<string, readonly [boolean, boolean]> = {};
  for (const q of questions) base[q.key] = [true, q.required === true];
  for (const s of sections) base[`${SECTION_PREFIX}${s}`] = [true, false];
  const state = evaluateRules(rules, base, { ...answers, [QUANTITY_FIELD]: quantity });
  const sectionShown = (key: string): boolean =>
    state.fields[`${SECTION_PREFIX}${key}`]?.shown ?? true;
  const shown = new Set<string>();
  const keep = new Set<string>();
  for (const q of questions) {
    const own = state.fields[q.key]?.shown ?? true;
    if (own && (!q.section || sectionShown(q.section))) shown.add(q.key);
    else if (state.fields[q.key]?.keep_value) keep.add(q.key);
  }
  const required = new Set([...shown].filter((k) => state.fields[k]?.required === true));
  const setAnswers: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(state.set_values)) if (shown.has(k)) setAnswers[k] = v;
  return {
    shown,
    required,
    keep,
    setAnswers,
    sections: new Set(sections.filter(sectionShown)),
  };
}

/**
 * The answers to send: hidden questions' answers dropped (the server refuses them, `not_shown`)
 * unless a rule keeps them, and rule-set values in empty fields.
 */
export function answersToSend(
  form: RuledItemForm,
  answers: Record<string, unknown>,
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(answers))
    if (form.shown.has(k) || form.keep.has(k)) out[k] = v;
  for (const [k, v] of Object.entries(form.setAnswers)) {
    const given = out[k];
    if (
      given === undefined ||
      given === null ||
      given === '' ||
      (Array.isArray(given) && given.length === 0)
    )
      out[k] = v;
  }
  return out;
}

/**
 * The answers as the form shows them: a rule's value fills a field that is empty, blank text or
 * an empty list included (lane C's #659 note 3), as `answersToSend` does when sending.
 */
export function withRuleValues<T>(
  form: RuledItemForm,
  answers: Record<string, T>,
): Record<string, T> {
  const out: Record<string, T> = { ...answers };
  for (const [k, v] of Object.entries(form.setAnswers)) {
    const given = out[k] as unknown;
    if (
      given === undefined ||
      given === null ||
      given === '' ||
      (Array.isArray(given) && given.length === 0)
    )
      out[k] = v as T;
  }
  return out;
}

import type { CatalogFormRule, CatalogFormSection, CatalogQuestion } from '@supportx/api-client';
import { asFormRules, type FilterFieldOption, type FormRule } from '@supportx/forms';
import { textIn, useAppearance, useLabel } from '@supportx/ui';

import { FormRulesEditor } from '../incidents/FormRulesEditor';

// An item form's rules (WP-047b S2a; REQ-CAT-011): the incident templates' rule editor over the
// item's questions and sections. A condition tests a choice, multiple-choice or yes/no answer;
// an action shows, hides, requires, locks or fills a question, or shows or hides a section. The
// portal applies them as the form is filled and the server enforces them on every request.

const SECTION = 'section.';
const CHOICE_KINDS = new Set(['choice', 'multi_choice']);
const QUANTITY = 'quantity';

export function ItemFormRules({
  value,
  onChange,
  questions,
  sections,
  asksQuantity = false,
}: {
  value: CatalogFormRule[];
  onChange: (next: CatalogFormRule[]) => void;
  questions: readonly CatalogQuestion[];
  sections: readonly CatalogFormSection[];
  /** The item asks how many: the quantity can be a condition too (lane C's #659 note 6). */
  asksQuantity?: boolean;
}) {
  const t = useLabel();
  const { locale } = useAppearance();
  const words = (q: CatalogQuestion) => textIn(q.label, locale) || q.key;
  const fieldLabel = (name: string): string => {
    if (name.startsWith(SECTION)) {
      const section = sections.find((s) => `${SECTION}${s.key}` === name);
      return t('catalog_admin.rules.section', {
        name: section === undefined ? name : textIn(section.label, locale) || section.key,
      });
    }
    const question = questions.find((q) => q.key === name);
    return question === undefined ? name : words(question);
  };
  const conditionFields: FilterFieldOption[] = questions.flatMap((q): FilterFieldOption[] => {
    if (CHOICE_KINDS.has(q.kind))
      return [
        {
          name: q.key,
          type: 'enum',
          label: words(q),
          choices: (q.options ?? []).map((code) => ({
            value: code,
            label: textIn(q.option_labels?.[code], locale) || code,
          })),
        },
      ];
    if (q.kind === 'yes_no') return [{ name: q.key, type: 'boolean', label: words(q) }];
    return [];
  });
  if (asksQuantity) {
    // The server takes `quantity` as a condition on any item form (shared form rules).
    conditionFields.push({ name: QUANTITY, type: 'integer', label: t('work_item.field.quantity') });
  }
  const fields = [...questions.map((q) => q.key), ...sections.map((s) => `${SECTION}${s.key}`)];
  return (
    <FormRulesEditor
      value={asFormRules(value)}
      onChange={(next: FormRule[]) => {
        onChange(next);
      }}
      conditionFields={conditionFields}
      fields={fields}
      fixed={new Set<string>()}
      fieldLabel={fieldLabel}
    />
  );
}

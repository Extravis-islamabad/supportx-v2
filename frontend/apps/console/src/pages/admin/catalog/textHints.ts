import { useLabel } from '@supportx/ui';

/**
 * A box's hint: "Summary in Arabic" for the field it is (QA P4-01), with the language named in
 * the interface's language (QA P4-11); "Name in Arabic" when no field is given.
 */
export function useTextIn() {
  const t = useLabel();
  return (what: string | undefined, lang: string) =>
    what === undefined
      ? t(`settings.name_in.${lang}`)
      : t('catalog_admin.text_in', { what, language: t(`catalog_admin.lang.${lang}`) });
}

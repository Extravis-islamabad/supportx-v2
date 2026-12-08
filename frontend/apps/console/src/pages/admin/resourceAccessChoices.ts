import { useMemo } from 'react';

import {
  useAssetProductTypes,
  useAssetStates,
  useCiStates,
  useCiTypes,
  useUnits,
  type AccessResource,
} from '@supportx/api-client';
import { useAccess, useAppearance, useLabel } from '@supportx/ui';

import { nameOf as ciName } from '../cmdb/names';
import { nameOf as storedName } from './assets/shared';

// ADR-053: the choices of a fine-grained rule's criteria, by resource and key, shared by the
// Records tab (the rule form and its summary) and a person's "rules that apply" view. The same
// key can mean other rows per resource (`state_ids`: asset states or CI states, REQ-CMDB-029).

export interface Option {
  value: string;
  label: string;
}

export type Choices = Record<AccessResource, Record<string, Option[] | undefined>>;

/**
 * Each criterion's choices: types, states, sites, groups (ceilings come from the server). A
 * criterion whose list the viewer may not read (or that is still loading) is `undefined`.
 */
export function useRuleChoices(): Choices {
  const t = useLabel();
  const { locale } = useAppearance();
  const { can } = useAccess();
  const seesCis = can('cmdb.view');
  const seesAssets = can('assets.view');
  const ciTypes = useCiTypes(seesCis);
  const ciStates = useCiStates(seesCis);
  const productTypes = useAssetProductTypes(seesAssets);
  const assetStates = useAssetStates(seesAssets);
  const sites = useUnits('sites', can('sites.view'));
  const groups = useUnits('groups', can('groups.view'));
  return useMemo(() => {
    const units = (found: readonly { id: string; name: string }[] | undefined) =>
      found?.map((u) => ({ value: u.id, label: u.name }));
    const siteOptions = units(sites.data);
    const groupOptions = units(groups.data);
    return {
      ci: {
        type_ids: ciTypes.data?.items.map((x) => ({
          value: x.id,
          label: ciName(t, locale, x, 'cmdb_ci_type'),
        })),
        state_ids: ciStates.data?.items.map((x) => ({
          value: x.id,
          label: ciName(t, locale, x, 'cmdb_ci_state'),
        })),
        site_ids: siteOptions,
        owner_group_ids: groupOptions,
        managed_by_group_ids: groupOptions,
      },
      asset: {
        product_type_ids: productTypes.data?.map((x) => ({
          value: x.id,
          label: storedName(x.names, locale),
        })),
        state_ids: assetStates.data?.map((x) => ({
          value: x.id,
          label: storedName(x.names, locale),
        })),
        site_ids: siteOptions,
        managed_by_group_ids: groupOptions,
      },
    };
  }, [
    ciTypes.data,
    ciStates.data,
    productTypes.data,
    assetStates.data,
    sites.data,
    groups.data,
    t,
    locale,
  ]);
}

/**
 * One criterion's value as text: the names of its IDs ("No longer exists" for one not found), a
 * ceiling's label, or `undefined` when the names can't be read here (the key alone is shown).
 */
export function criterionText(
  t: (key: string) => string,
  list: (items: string[]) => string,
  options: Option[] | undefined,
  value: unknown,
): string | undefined {
  if (!Array.isArray(value)) return t(`cmdb_impact.${String(value)}`);
  if (options === undefined) return undefined;
  return list(
    value.map(
      (v) =>
        options.find((o) => o.value === String(v))?.label ?? t('resource_access.unknown_value'),
    ),
  );
}

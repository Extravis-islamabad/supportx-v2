import { useQueryClient } from '@tanstack/react-query';
import {
  ApartmentOutlined,
  EnvironmentOutlined,
  LaptopOutlined,
  TeamOutlined,
} from '@ant-design/icons';
import { Alert, App, Button, Flex, List, Modal, Result, TreeSelect, Typography } from 'antd';
import { useEffect, useMemo, useState } from 'react';
import { Navigate, useNavigate, useParams, useSearchParams } from 'react-router';

import {
  monitoringKeys,
  queryKeys,
  useChangeCiType,
  useCi,
  useCiLinked,
  useCiHistory,
  useCiStates,
  useCiTypes,
  useCiTypeChangePreview,
  useCopyCi,
  useCustomFields,
  useDeleteCi,
  useMonetxLinks,
  useUpdateCi,
  ApiError,
  type Ci,
} from '@supportx/api-client';
import { applyServerErrors, useForm, zodResolver } from '@supportx/forms';
import { useListFormat } from '@supportx/labels';
import { refreshQueries, useRecordChannel, useTenantChannel } from '@supportx/realtime';
import {
  ConflictDialog,
  HeaderActions,
  MonetxLink,
  isSafeExternalUrl,
  NoAccess,
  NotInPlan,
  PropertiesPanel,
  PropertyList,
  ChipValue,
  LevelMeter,
  PersonValue,
  RecordHeader,
  RecordPage,
  ToneTag,
  Tabs,
  WriteButton,
  reportError,
  restrictionOf,
  useAccess,
  useLicence,
  useAppearance,
  useDateTime,
  useConflict,
  useLabel,
  usePageCrumbs,
} from '@supportx/ui';

import { RaiseDialog } from '../assets/RaiseFromAsset';
import type { RaiseKind } from '../assets/raise';
import { CustomFieldValue } from '../customFields/fields';
import { fieldName, filled as hasValue } from '../customFields/values';
import { useCmdbRight } from './rights';
import { CiFields } from './CiForm';
import { CiMergeDrawer } from './CiMergeDrawer';
import { errorFields, patchOf, schema, valuesOf, type Values } from './form';
import { CoveringContracts } from '../contracts/CoveringContracts';
import { AssociationsTab } from './AssociationsTab';
import { DowntimesTab } from './DowntimesTab';
import { ImpactTab } from './map/ImpactTab';
import { MapTab } from './map/MapTab';
import { useSubscribersSection } from './useSubscribersSection';
import { CI_RAISE_KINDS, ciRaisePath } from './raise';
import { VersionsTab } from './map/VersionsTab';
import { nameOf, typeTree } from './names';
import { refText } from './refNames';
import { SourceLabel } from './SourceLabel';
import { impactLevel, impactTone, IMPACT_LEVELS, stateTone } from './look';
import { CiHealthChip } from './health/CiHealthChip';
import { healthShown } from './health/words';
import { useLiveCiHealth } from './health/useLiveCiHealth';
import { useOpenProblemsSection } from './health/OpenProblems';

// The record's tabs (template A): its details and history, its map (WP-053 S2) and its versions.
const TABS = [
  'details',
  'map',
  'impact',
  'downtimes',
  'associations',
  'history',
  'contracts',
  'versions',
] as const;
type TabKey = (typeof TABS)[number];

/** The CI's references, named in the properties panel (CMDB polish). */
const REFERENCES = [
  'site_id',
  'owner_user_id',
  'owner_group_id',
  'managed_by_group_id',
  'asset_id',
] as const;

/** A reference as the #914 panel shows one (R4-16): a person with an avatar, others with icons. */
function refValue(name: (typeof REFERENCES)[number], text: string, known: boolean) {
  switch (name) {
    case 'owner_user_id':
      // No avatar for someone who no longer exists: the words say so.
      return known ? <PersonValue name={text} testId={`ci-panel-${name}`} /> : <bdi>{text}</bdi>;
    case 'site_id':
      return (
        <ChipValue icon={<EnvironmentOutlined />} testId={`ci-panel-${name}`}>
          {text}
        </ChipValue>
      );
    case 'asset_id':
      return (
        <ChipValue icon={<LaptopOutlined />} testId={`ci-panel-${name}`}>
          {text}
        </ChipValue>
      );
    case 'managed_by_group_id':
      return (
        <ChipValue icon={<ApartmentOutlined />} testId={`ci-panel-${name}`}>
          {text}
        </ChipValue>
      );
    default:
      return (
        <ChipValue icon={<TeamOutlined />} testId={`ci-panel-${name}`}>
          {text}
        </ChipValue>
      );
  }
}

// A CI's address holds its UUID: anything else is "not found" at once, never sent to the API,
// whose 422 read as "Some fields need your attention" (R5-1).
const UUID_LIKE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** One configuration item (template A, D-147): live, edited in place, with its history. */
export function CiPage() {
  const { id = '' } = useParams();
  const t = useLabel();
  const { can } = useAccess();
  const { has, isAdmin } = useLicence();
  const valid = UUID_LIKE.test(id);
  const found = useCi(valid ? id : undefined);
  const queryClient = useQueryClient();
  const shown = [
    queryKeys.cmdb.detail(id),
    queryKeys.cmdb.history(id),
    // A relationship added or removed gives the CI a new version (WP-053 S2).
    queryKeys.cmdb.versions(id),
    // A business service's subscribers changed (0185): its own section refetches.
    queryKeys.cmdb.subscribers(id),
    // Its downtimes changed or moved state as time passed (S5b): the tab refetches.
    queryKeys.cmdb.downtimes(id),
    // A work item linked or unlinked, or a linked one changed status (S5c): counts and lists.
    queryKeys.cmdb.linked(id),
  ];
  useRecordChannel(
    'ci',
    valid ? id : undefined,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched every one
      // Its health from MonetX changed (REQ-CMDB-012): only the health is read again.
      const fields = message.fields ?? [];
      if (fields.includes('health')) refreshQueries(queryClient, monitoringKeys.health);
      if (fields.length > 0 && fields.every((f) => f === 'health')) return;
      for (const key of shown) void queryClient.invalidateQueries({ queryKey: key });
    },
    { covers: [...shown, monitoringKeys.health] },
  );
  if (!has('cmdb')) return <NotInPlan titleKey="nav.cmdb" isAdmin={isAdmin} />;
  if (!can('cmdb.view')) return <NoAccess titleKey="nav.cmdb" />;
  if (!valid) {
    return (
      <div data-testid="ci-not-found">
        <Result status="404" title={t('errors.cmdb_ci_not_found')} />
      </div>
    );
  }
  if (found.isPending) return null;
  // A merged CI's ID opens its survivor, when the reader may see it (REQ-CMDB-017 AC2).
  const survivor =
    found.error instanceof ApiError && found.error.code === 'cmdb_ci_merged'
      ? found.error.params.survivor_id
      : undefined;
  if (typeof survivor === 'string') return <Navigate to={`/cmdb/${survivor}`} replace />;
  if (found.isError) return <Result status="404" title={t('errors.cmdb_ci_not_found')} />;
  // Never keyed by version: someone else's save must not throw away an open edit (lane C's
  // #524 review); the edit resolves through the ConflictDialog instead.
  return <CiRecord ci={found.data} />;
}

function CiRecord({ ci }: { ci: Ci }) {
  const t = useLabel();
  // The path in the top bar and the tab's title: CMDB › CI-12, as on other records (R4-15).
  usePageCrumbs([{ label: t('nav.cmdb'), path: '/cmdb' }, { label: ci.display_id }]);
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const { locale } = useAppearance();
  const may = useCmdbRight();
  const subscribers = useSubscribersSection(ci);
  // S5c: the Associations tab, only once work items offer the links (else "not available").
  // CiRecord renders only after CiPage's licence and view checks, so it asks unconditionally.
  const linked = useCiLinked(ci.id);
  const types = useCiTypes();
  const states = useCiStates();
  // A fresh copy opens in its editor (R5-4): it carries the source's name, so the person names
  // it before two CIs read alike in lists, pickers and the map.
  const [editing, setEditing] = useState(
    () => new URLSearchParams(window.location.search).get('edit') === 'copy',
  );
  const [moving, setMoving] = useState(false);
  const [merging, setMerging] = useState(false);
  const [raising, setRaising] = useState<RaiseKind>();
  const { can } = useAccess();
  const queryClient = useQueryClient();
  // REQ-INT-047: the same device in MonetX, only when the server returns a link (AC2). A changed
  // template or device mapping is heard on the tenant channel and the link refetches.
  const monetx = useMonetxLinks({ ciIds: [ci.id] });
  const monetxUrl = monetx.data?.cis[ci.id];
  useTenantChannel(
    (event) => {
      if (event.type === 'monitoring.connections_changed') {
        refreshQueries(queryClient, monitoringKeys.allLinks);
      }
    },
    { covers: [monitoringKeys.allLinks] },
  );
  // The CI as it read when the edit began: its version is the one the save sends (If-Match).
  const [opened, setOpened] = useState<Ci>(ci);
  const conflict = useConflict();
  const update = useUpdateCi(ci.id);
  const copy = useCopyCi(ci.id);
  const remove = useDeleteCi(ci.id);
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: valuesOf(ci) });
  // Live changes show at once while nobody edits; an open edit keeps what the person typed.
  useEffect(() => {
    if (!editing) form.reset(valuesOf(ci));
  }, [ci, editing, form]);
  const typeOf = types.data?.items.find((x) => x.id === ci.type_id);
  const stateOf = states.data?.items.find((x) => x.id === ci.state_id);
  const dateTime = useDateTime();
  // Its live health from MonetX (REQ-CMDB-012); the record channel above says when it changed.
  const healthIds = useMemo(() => [ci.id], [ci.id]);
  const health = useLiveCiHealth(healthIds, { listen: false });
  // REQ-CMDB-012: its open MonetX problems, read again whenever its health answer changes.
  const problems = useOpenProblemsSection(ci.id, health.byId.get(ci.id));
  const [params, setParams] = useSearchParams();
  // The copy's "open the editor" marker is used once, then leaves the address (R5-4).
  useEffect(() => {
    if (params.get('edit') !== 'copy') return;
    const rest = new URLSearchParams(params);
    rest.delete('edit');
    setParams(rest, { replace: true });
  }, [params, setParams]);
  const asked = params.get('tab');
  // The contracts tab without contracts.view falls back to the details, never an empty tab.
  const tab: TabKey =
    TABS.find((key) => key === asked && (key !== 'contracts' || can('contracts.view'))) ??
    'details';

  const headerChips = [
    stateOf === undefined ? null : (
      <ToneTag key="state" tone={stateTone(stateOf)} testId="ci-header-state">
        {nameOf(t, locale, stateOf, 'cmdb_ci_state')}
      </ToneTag>
    ),
    ci.business_impact === null ? null : (
      <ToneTag key="impact" tone={impactTone(ci.business_impact)} testId="ci-header-impact">
        {t('cmdb.header.impact', { impact: t(`cmdb_impact.${ci.business_impact}`) })}
      </ToneTag>
    ),
    health.unavailable || healthShown(health.byId.get(ci.id)) ? (
      <CiHealthChip
        key="health"
        health={health.byId.get(ci.id)}
        unavailable={health.unavailable}
        focusable
      />
    ) : null,
  ].filter((chip) => chip !== null);

  const save = (version: number) =>
    form.handleSubmit((values) => {
      update.mutate(
        { changes: patchOf(values, opened.custom), version },
        {
          onSuccess: () => {
            setEditing(false);
            void message.success(t('cmdb.saved'));
          },
          onError: (error) => {
            if (conflict.take(error)) return;
            if (!applyServerErrors(error, form.setError, errorFields(error))) reportError(error);
          },
        },
      );
    })();

  const details = editing ? (
    <Flex vertical gap={16}>
      <CiFields form={form} typeLocked readOnly={ci.read_only_fields} />
      <Flex gap={8} justify="end">
        <Button
          onClick={() => {
            setEditing(false);
            form.reset(valuesOf(ci));
          }}
        >
          {t('actions.cancel')}
        </Button>
        <WriteButton
          type="primary"
          loading={update.isPending}
          onClick={() => {
            void save(opened.version);
          }}
          data-testid="ci-save"
        >
          {t('actions.save')}
        </WriteButton>
      </Flex>
    </Flex>
  ) : (
    <Flex vertical gap={16}>
      {ci.description !== null && (
        <Typography.Paragraph style={{ whiteSpace: 'pre-wrap' }}>
          <bdi>{ci.description}</bdi>
        </Typography.Paragraph>
      )}
      <CiCustomValues ci={ci} />
    </Flex>
  );

  return (
    <RecordPage
      testId="ci-record"
      header={
        <RecordHeader
          typeLabel={typeOf === undefined ? undefined : nameOf(t, locale, typeOf, 'cmdb_ci_type')}
          displayId={ci.display_id}
          title={ci.name}
          tags={
            // Its state and business impact, as incidents show theirs (R5-UX-31); the MonetX
            // health only for a CI MonetX watches. No chips at all: no empty row (lane C, #938).
            headerChips.length === 0 ? undefined : (
              <Flex gap={4} wrap>
                {headerChips}
              </Flex>
            )
          }
          // Where the CI came from, said as such (R5-UX-32: "Added by hand" alone read oddly).
          meta={[t('cmdb.header.source', { source: t(`cmdb_ci_source.${ci.source}`) })]}
        />
      }
      actions={
        <HeaderActions
          testId="ci-actions"
          primary={
            ci.can_edit && !editing ? (
              <WriteButton
                type="primary"
                onClick={() => {
                  setOpened(ci);
                  setEditing(true);
                  // The edit is on the details tab.
                  if (tab !== 'details') setParams({ tab: 'details' }, { replace: true });
                }}
                data-testid="ci-edit"
              >
                {t('actions.edit')}
              </WriteButton>
            ) : undefined
          }
          buttons={
            monetxUrl === undefined || !isSafeExternalUrl(monetxUrl)
              ? []
              : [
                  {
                    key: 'monetx',
                    node: <MonetxLink url={monetxUrl} testId="ci-monetx-link" />,
                    overflow: {
                      key: 'monetx',
                      label: t('monitoring.open_in_monetx'),
                      testId: 'ci-monetx-link-more',
                      onClick: () => {
                        window.open(monetxUrl, '_blank', 'noopener,noreferrer');
                      },
                    },
                  },
                ]
          }
          more={[
            // Raise a work item about this CI (WP-053 S5c; REQ-CMDB-019): only the kinds the
            // person may create; the form opens with the CI linked (lane A's `?ci=`, #638).
            ...CI_RAISE_KINDS.filter(([, permission]) => can(permission)).map(([kind]) => ({
              key: `raise-${kind}`,
              label: t(`cmdb.raise.${kind}`),
              testId: `ci-raise-${kind}`,
              onClick: () => {
                setRaising(kind);
              },
            })),
            ...(may('add')
              ? [
                  {
                    key: 'copy',
                    label: t('cmdb.action.copy'),
                    testId: 'ci-copy',
                    onClick: () => {
                      copy.mutate(crypto.randomUUID(), {
                        onSuccess: (made) => {
                          void message.success(t('cmdb.copied', { id: made.display_id }));
                          void navigate(`/cmdb/${made.id}?edit=copy`);
                        },
                        onError: reportError,
                      });
                    },
                  },
                ]
              : []),
            ...(ci.can_edit
              ? [
                  {
                    key: 'type',
                    label: t('cmdb.action.change_type'),
                    testId: 'ci-change-type',
                    onClick: () => {
                      setMoving(true);
                    },
                  },
                ]
              : []),
            ...(can('cmdb.manage')
              ? [
                  {
                    key: 'merge',
                    label: t('cmdb.action.merge'),
                    testId: 'ci-merge',
                    onClick: () => {
                      setMerging(true);
                    },
                  },
                ]
              : []),
            ...(ci.can_delete
              ? [
                  {
                    key: 'delete',
                    label: t('cmdb.action.delete'),
                    danger: true,
                    testId: 'ci-delete',
                    onClick: () => {
                      modal.confirm({
                        title: t('cmdb.delete_confirm', { name: ci.name }),
                        content: t('cmdb.delete_confirm_detail'),
                        okText: t('cmdb.action.delete'),
                        okButtonProps: { danger: true, 'data-testid': 'ci-delete-ok' },
                        cancelText: t('actions.cancel'),
                        onOk: () =>
                          remove.mutateAsync(ci.version).then(() => {
                            void message.success(t('cmdb.deleted', { id: ci.display_id }));
                            void navigate('/cmdb');
                          }, reportError),
                      });
                    },
                  },
                ]
              : []),
          ]}
        />
      }
      panel={
        <PropertiesPanel
          testId="ci-panel"
          sections={[
            {
              key: 'properties',
              title: t('cmdb.section.properties'),
              children: (
                <PropertyList
                  items={[
                    {
                      key: 'state',
                      label: (
                        <SourceLabel ci={ci} field="state_id">
                          {t('cmdb.field.state_id')}
                        </SourceLabel>
                      ),
                      content:
                        stateOf === undefined ? null : (
                          <ToneTag tone={stateTone(stateOf)} testId="ci-panel-state" wrap>
                            {nameOf(t, locale, stateOf, 'cmdb_ci_state')}
                          </ToneTag>
                        ),
                      filled: true,
                    },
                    {
                      key: 'impact',
                      label: (
                        <SourceLabel ci={ci} field="business_impact">
                          {t('cmdb.field.business_impact')}
                        </SourceLabel>
                      ),
                      content:
                        ci.business_impact === null ? null : (
                          <LevelMeter
                            level={impactLevel(ci.business_impact)}
                            of={IMPACT_LEVELS.length}
                            testId="ci-panel-impact"
                          >
                            {t(`cmdb_impact.${ci.business_impact}`)}
                          </LevelMeter>
                        ),
                      filled: ci.business_impact !== null,
                    },
                    {
                      key: 'criticality',
                      label: (
                        <SourceLabel ci={ci} field="criticality">
                          {t('cmdb.field.criticality')}
                        </SourceLabel>
                      ),
                      content:
                        ci.criticality === null ? null : (
                          <LevelMeter
                            level={impactLevel(ci.criticality)}
                            of={IMPACT_LEVELS.length}
                            testId="ci-panel-criticality"
                          >
                            {t(`cmdb_impact.${ci.criticality}`)}
                          </LevelMeter>
                        ),
                      filled: ci.criticality !== null,
                    },
                    // The CI's references by the names the server gave this reader (CMDB
                    // polish): one it may not see says so, an empty one is listed as empty.
                    ...REFERENCES.map((name) => {
                      const id = ci[name];
                      const ref = id === null ? undefined : ci.names?.[id];
                      return ref?.restricted === true
                        ? {
                            key: name,
                            label: t(`cmdb.field.${name}`),
                            content: null,
                            filled: true,
                            restricted: 'hidden' as const,
                          }
                        : {
                            key: name,
                            label: (
                              <SourceLabel ci={ci} field={name}>
                                {t(`cmdb.field.${name}`)}
                              </SourceLabel>
                            ),
                            content:
                              id === null
                                ? null
                                : refValue(
                                    name,
                                    refText(t, ci.names, id),
                                    ref !== undefined && !ref.gone && ref.label != null,
                                  ),
                            filled: id !== null,
                          };
                    }),
                    {
                      key: 'updated',
                      label: t('cmdb.field.updated_at'),
                      content: <bdi>{dateTime.format(ci.updated_at)}</bdi>,
                      filled: true,
                    },
                  ]}
                />
              ),
            },
            ...(subscribers === null ? [] : [subscribers]),
            ...(problems === null ? [] : [problems]),
          ]}
        />
      }
    >
      <Tabs
        activeKey={tab}
        onChange={(key) => {
          setParams({ tab: key }, { replace: true });
        }}
        items={[
          { key: 'details', label: t('cmdb.tab.details'), children: details },
          {
            key: 'map',
            label: t('cmdb.tab.map'),
            // Mounted only while open: the map follows its channel only when someone looks.
            children: tab === 'map' ? <MapTab ci={ci} /> : null,
          },
          {
            key: 'impact',
            label: t('cmdb.tab.impact'),
            children: tab === 'impact' ? <ImpactTab ciId={ci.id} /> : null,
          },
          {
            key: 'downtimes',
            label: t('cmdb.tab.downtimes'),
            children: tab === 'downtimes' ? <DowntimesTab ciId={ci.id} /> : null,
          },
          ...(linked.data === undefined
            ? []
            : [
                {
                  key: 'associations',
                  label: t('cmdb.tab.associations'),
                  children:
                    tab === 'associations' ? (
                      <AssociationsTab ciId={ci.id} summary={linked.data} />
                    ) : null,
                },
              ]),
          // Its own tab, as on other records, not under the details (R5-UX-32).
          {
            key: 'history',
            // Its count, as the record carries it (live with the record channel).
            label:
              ci.history_count > 0
                ? t('cmdb.tab.history_count', { count: ci.history_count })
                : t('cmdb.tab.history'),
            children: tab === 'history' ? <CiHistory id={ci.id} /> : null,
          },
          // WP-054 S1: the contracts covering it, from procurement (REQ-CON-004).
          ...(can('contracts.view')
            ? [
                {
                  key: 'contracts',
                  label: t('nav.contracts'),
                  children: tab === 'contracts' ? <CoveringContracts kind="ci" id={ci.id} /> : null,
                },
              ]
            : []),
          {
            key: 'versions',
            label: t('cmdb.tab.versions'),
            children: tab === 'versions' ? <VersionsTab ciId={ci.id} /> : null,
          },
        ]}
        data-testid="ci-tabs"
      />
      <ConflictDialog
        open={conflict.open}
        error={conflict.error}
        opened={opened}
        latest={ci}
        fieldLabel={(field) => t(`cmdb.field.${field}`)}
        onReload={() => {
          conflict.clear();
          setOpened(ci);
          setEditing(false);
          form.reset(valuesOf(ci));
        }}
        onKeepMine={() => {
          const version = conflict.latestVersion ?? ci.version;
          conflict.clear();
          setOpened(ci);
          void save(version);
        }}
      />
      {raising !== undefined && (
        <RaiseDialog
          kind={raising}
          testPrefix="ci"
          title={t(`cmdb.raise.title_${raising}`)}
          hint={t('cmdb.raise.hint')}
          pathOf={(template) => ciRaisePath(raising, template, ci.id)}
          onClose={() => {
            setRaising(undefined);
          }}
        />
      )}
      {merging && (
        <CiMergeDrawer
          ci={ci}
          onClose={() => {
            setMerging(false);
          }}
        />
      )}
      {moving && (
        <ChangeType
          ci={ci}
          onClose={() => {
            setMoving(false);
          }}
        />
      )}
    </RecordPage>
  );
}

/**
 * The CI's custom values (0175): the fields of its type and the types above it, each by its name
 * in the person's language. Masked ones say so (ADR-047); hidden ones never reach the page.
 */
function CiCustomValues({ ci }: { ci: Ci }) {
  const { locale } = useAppearance();
  const fields = useCustomFields('ci', false, true, { typeId: ci.type_id });
  const shown = (fields.data ?? []).filter(
    (f) => hasValue(ci.custom[f.key]) || ci.masked_fields.includes(`custom.${f.key}`),
  );
  if (shown.length === 0) return null;
  return (
    <PropertyList
      testId="ci-custom-values"
      items={shown.map((f) => ({
        key: f.key,
        label: (
          <SourceLabel ci={ci} field={`custom.${f.key}`}>
            <bdi dir="auto">{fieldName(f, locale)}</bdi>
          </SourceLabel>
        ),
        content: <CustomFieldValue field={f} value={ci.custom[f.key]} />,
        filled: true,
        // The shared row says "masked" itself (ADR-047), as records of other kinds do.
        restricted: restrictionOf(ci, `custom.${f.key}`),
        testId: `ci-custom-${f.key}`,
      }))}
    />
  );
}

/**
 * Move the CI to another type (REQ-CMDB-003). The preview names the custom values the new type
 * would drop (0175); the move then asks to confirm, and history names the fields, never values.
 */
function ChangeType({ ci, onClose }: { ci: Ci; onClose: () => void }) {
  const t = useLabel();
  const { message } = App.useApp();
  const { locale } = useAppearance();
  const list = useListFormat();
  const types = useCiTypes();
  const change = useChangeCiType(ci.id);
  const [typeId, setTypeId] = useState<string>();
  const preview = useCiTypeChangePreview(ci.id, typeId);
  const dropped = preview.data?.dropped ?? [];
  const blocked = preview.data?.blocked === true;
  const tree = useMemo(
    () => typeTree(types.data?.items ?? [], (x) => nameOf(t, locale, x, 'cmdb_ci_type')),
    [types.data, t, locale],
  );
  return (
    <Modal
      open
      title={t('cmdb.action.change_type')}
      onCancel={onClose}
      okText={dropped.length > 0 ? t('cmdb.action.change_type_drop') : t('cmdb.action.change_type')}
      okButtonProps={{
        disabled: typeId === undefined || preview.isPending || blocked,
        danger: dropped.length > 0,
        // A danger button that drops values is outlined, not filled: the dark theme's red fill
        // with white text is below 4.5:1 (axe, run 44411932381; as the erasure screens).
        ...(dropped.length > 0 ? { type: 'default' as const } : {}),
        loading: change.isPending,
        ...({ 'data-testid': 'ci-change-type-ok' } as Record<string, string>),
      }}
      onOk={() => {
        if (typeId === undefined) return;
        change.mutate(
          { typeId, version: ci.version, confirmDropped: dropped.length > 0 },
          {
            onSuccess: () => {
              void message.success(t('cmdb.type_changed'));
              onClose();
            },
            onError: (error) => {
              // Someone added a value meanwhile: show the fresh preview instead of a toast.
              if (error instanceof ApiError && error.code === 'cmdb_ci_type_change_drops_fields') {
                void preview.refetch();
                return;
              }
              reportError(error);
            },
          },
        );
      }}
    >
      <Flex vertical gap={12}>
        <TreeSelect
          aria-label={t('cmdb.field.type_id')}
          treeDefaultExpandAll
          value={typeId}
          onChange={(next: string) => {
            setTypeId(next);
          }}
          treeData={tree}
          // Inside the dialog, so the list moves with it: opened during the dialog's zoom, a list
          // on the page body was placed against the half-scaled field (lane C, #550).
          getPopupContainer={(node: HTMLElement) => node.parentElement ?? document.body}
          style={{ width: '100%' }}
          data-testid="ci-new-type"
        />
        {blocked && (
          <Alert
            type="error"
            showIcon
            role="alert"
            message={t('cmdb.change_type_blocked')}
            data-testid="ci-change-type-blocked"
          />
        )}
        {!blocked && dropped.length > 0 && (
          <Alert
            type="warning"
            showIcon
            role="status"
            message={t('cmdb.change_type_drops', { count: dropped.length })}
            description={
              <bdi dir="auto" data-testid="ci-change-type-dropped">
                {list(dropped.map((d) => fieldName({ labels: d.labels }, locale)))}
              </bdi>
            }
            data-testid="ci-change-type-drops"
          />
        )}
      </Flex>
    </Modal>
  );
}

function CiHistory({ id }: { id: string }) {
  const t = useLabel();
  const list = useListFormat();
  // The person's own time zone, as every other history (lane C, #524).
  const dates = useDateTime();
  const history = useCiHistory(id);
  const { locale } = useAppearance();
  // Fields removed since are named too: old saves still mention them (0175).
  const custom = useCustomFields('ci', true);
  const fieldLabel = (field: string) => {
    if (!field.startsWith('custom.')) return t(`cmdb.field.${field}`);
    const found = custom.data?.find((f) => `custom.${f.key}` === field);
    return found === undefined ? t('cmdb.field.custom_field') : fieldName(found, locale);
  };
  const entries = history.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <List
      data-testid="ci-history"
      dataSource={entries}
      renderItem={(entry) => (
        <List.Item>
          <Typography.Text>
            {/* Each part isolated, so right to left never splits a date around a name. */}
            <bdi>{t(`change_kind.${entry.kind}`)}</bdi> ·{' '}
            <bdi>{entry.actor_name ?? t(`actor_type.${entry.actor_type}`)}</bdi> ·{' '}
            <bdi>{dates.format(entry.occurred_at)}</bdi>
            {entry.changes.length > 0 && (
              <>
                {' · '}
                {/* Each field once: "Relationship, Relationship" read as noise (R5-UX-32). */}
                <bdi>{list([...new Set(entry.changes.map((c) => fieldLabel(c.field)))])}</bdi>
              </>
            )}
          </Typography.Text>
        </List.Item>
      )}
    />
  );
}

import { EyeOutlined } from '@ant-design/icons';
import {
  Alert,
  App,
  Button,
  Card,
  Checkbox,
  DatePicker,
  Flex,
  Form,
  Input,
  InputNumber,
  Popover,
  Radio,
  Segmented,
  Select,
  Space,
  Switch,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router';

import {
  ApiError,
  useCatalogCategories,
  useDiscardCatalogItemChanges,
  usePublishCatalogItem,
  useWorkingCatalogItem,
  useCreateCatalogItem,
  useIncidentTemplates,
  useSlaPolicies,
  useUnits,
  useUpdateCatalogItem,
  useWorkflows,
  type CatalogItem,
  type CatalogItemInput,
  type Labels,
} from '@supportx/api-client';
import {
  ConflictDialog,
  NoAccess,
  FormPage,
  RichTextField,
  lengthLimit,
  reportError,
  textIn,
  useAccess,
  pickerFormat,
  useAppearance,
  useLabel,
  useLicence,
  WriteButton,
  Tabs,
} from '@supportx/ui';

import { UserPicker } from '../../incidents/pickers';
import { fieldMessages, refusalMessages } from '../incidents/helpers';
import { LabelsFields, Problems } from '../incidents/shared';
import { BusinessServicePicker } from './BusinessServicePicker';
import { AudienceEditor } from './AudienceEditor';
import { StatusTag } from './CatalogAdminPage';
import { ICONS } from './icons';
import { PlanEditor } from './PlanEditor';
import { ItemVersions } from './ItemVersions';
import { PreviewDrawer } from './PreviewDrawer';
import { EscalateToField } from './EscalateToField';
import { blankStage, stageOf } from './stages';
import { PerLanguage } from './PerLanguage';
import { useTextIn } from './textHints';
import { StagesEditor } from './StagesEditor';
import { QuestionsEditor } from './QuestionsEditor';
import { FormSectionsEditor } from './FormSectionsEditor';
import { ItemFormRules } from './ItemFormRules';
import { categoryPaths } from './tree';

const LANGUAGES = ['en', 'ar', 'ur'] as const;
const PRIORITIES = ['p1', 'p2', 'p3', 'p4'] as const;
// REQ-CAT-015: who may see and request it.
const TABS = [
  'details',
  'form',
  'approval',
  'assignment',
  'fulfilment',
  'audience',
  'life',
] as const;
type Tab = (typeof TABS)[number] | 'versions'; // versions: published items only (S4a)
// The fields publishing needs, by their name on the form and the tab they are on: a refusal
// names the field and opens its tab, never a bare "This field is required." (QA10-P3-08).
const FIELD_PLACES: Record<string, { label: string; tab: Tab }> = {
  names: { label: 'catalog_admin.names', tab: 'details' },
  category_id: { label: 'catalog_admin.category', tab: 'details' },
  template_id: { label: 'catalog_admin.template', tab: 'details' },
  group_id: { label: 'catalog_admin.group', tab: 'assignment' },
};

/** What the form edits: the input fields, starting from the item (or empty for a new one). */
type Draft = CatalogItemInput & { names: Labels };

function draftOf(item: CatalogItem | undefined): Draft {
  if (item === undefined) {
    return {
      names: {},
      summaries: {},
      descriptions: {},
      keywords: {},
      questions: [],
      form_sections: [],
      form_rules: [],
      plan: [],
      audience: 'everyone',
      kind: 'service',
      auto_fulfil: true,
      requesters_see_approval: true,
      default_priority: 'p3',
    };
  }
  return {
    names: item.names,
    summaries: item.summaries,
    descriptions: item.descriptions,
    keywords: item.keywords,
    icon: item.icon,
    category_id: item.category_id,
    extra_category_ids: item.extra_category_ids,
    kind: item.kind,
    template_id: item.template_id,
    audience: item.audience,
    owner_id: item.owner_id,
    // WP-047b S3 (REQ-CAT-029)
    business_service_id: item.business_service_id ?? null,
    featured: item.featured,
    subject_template: item.subject_template,
    requesters_see_approval: item.requesters_see_approval,
    questions: item.questions,
    // WP-047b S2a (REQ-CAT-011)
    form_sections: item.form_sections ?? [],
    form_rules: item.form_rules ?? [],
    approval: item.approval,
    plan: item.plan,
    default_priority: item.default_priority,
    requester_sets_priority: item.requester_sets_priority,
    sla_policy_id: item.sla_policy_id,
    group_id: item.group_id,
    technician_id: item.technician_id,
    technician_after_approval: item.technician_after_approval,
    count_approval_time: item.count_approval_time,
    auto_fulfil: item.auto_fulfil,
    max_quantity: item.max_quantity ?? null,
    asks_needed_by: item.asks_needed_by,
    // REQ-CAT-022: a limit is sent whole (all three, or all null)
    request_limit: item.request_limit ?? null,
    request_limit_days: item.request_limit_days ?? null,
    over_limit: item.over_limit ?? null,
    // WP-047b S1 (REQ-CAT-020, -021)
    price: item.price ?? null,
    price_period: item.price_period,
    internal_cost: item.internal_cost ?? null,
    charge_to: item.charge_to,
    charge_question_key: item.charge_question_key ?? null,
    publish_at: item.publish_at,
    retire_at: item.retire_at,
  };
}

/** A translated text's place in words ("Question 2: help"), never its path (rule d). */
function fieldWords(t: ReturnType<typeof useLabel>, path: string): string {
  const [part, index, field] = path.split('.');
  const n = Number(index) + 1;
  if (part === 'questions' && field === 'option_labels') {
    return t('catalog_admin.where.option', { n });
  }
  if (part === 'questions') return t(`catalog_admin.where.question_${field ?? 'label'}`, { n });
  if (part === 'plan') return t('catalog_admin.where.task', { n });
  return t(`catalog_admin.field.${part ?? ''}`);
}

/** The fields of `draft` that differ from `item` (a PATCH sends only what changed). */
function changes(draft: Draft, item: CatalogItem): CatalogItemInput {
  const base = draftOf(item) as Record<string, unknown>;
  return Object.fromEntries(
    Object.entries(draft).filter(([k, v]) => compared(k, v) !== compared(k, base[k])),
  );
}

/** A field as compared: the editor marks every block `dir="auto"` when it loads (no change). */
function compared(field: string, value: unknown): string {
  const text = value === undefined ? '' : JSON.stringify(value);
  return field === 'descriptions' ? text.replaceAll(' dir=\\"auto\\"', '') : text;
}

/**
 * One catalog item (WP-031 plan D4): everything it decides, tab by tab, each saying in one line
 * what it controls; the status and its planned changes; a preview as a requester sees the form.
 * Saving sends only what changed, with If-Match; a stale save shows who changed what (409).
 */
export function CatalogItemPage() {
  const { can } = useAccess();
  const licence = useLicence();
  const { id } = useParams();
  if (!licence.has('service_request') || !can('catalog_items.manage')) {
    return <NoAccess titleKey="nav.admin_catalog" />;
  }
  return <ItemEditor key={id} id={id === 'new' ? undefined : id} />;
}

function ItemEditor({ id }: { id: string | undefined }) {
  const t = useLabel();
  const licence = useLicence();
  const { locale } = useAppearance();
  const { message } = App.useApp();
  const navigate = useNavigate();
  // The working copy (WP-047b S4a): a published item's edits wait here until they are published;
  // requesters and requests read the live item meanwhile.
  const loaded = useWorkingCatalogItem(id);
  const publish = usePublishCatalogItem();
  const discard = useDiscardCatalogItemChanges();
  const item = loaded.data;
  const [draft, setDraft] = useState<Draft>(() => draftOf(item));
  const [tab, setTab] = useState<Tab>('details');
  const [problems, setProblems] = useState<string[]>([]);
  const [conflict, setConflict] = useState<ApiError | null>(null);
  const [preview, setPreview] = useState(false);
  const [key] = useState(() => crypto.randomUUID());
  const create = useCreateCatalogItem();
  const update = useUpdateCatalogItem();
  // The form follows the item it was opened on; a change someone else saves arrives live but
  // never overwrites typing: the next save meets the 409 and the conflict dialog.
  const [opened, setOpened] = useState<CatalogItem | undefined>(item);
  if (item !== undefined && opened === undefined) {
    // The item arrived after the first render: start the form from it (React's "adjust state
    // while rendering" pattern, not an effect).
    setOpened(item);
    setDraft(draftOf(item));
  }
  const set = (next: Partial<Draft>) => {
    setDraft((d) => ({ ...d, ...next }));
  };
  const dirty = item === undefined || Object.keys(changes(draft, opened ?? item)).length > 0;

  const failed = (error: unknown) => {
    if (error instanceof ApiError && error.isConflict) {
      setConflict(error);
      return;
    }
    const placed =
      error instanceof ApiError && error.status === 422
        ? error.fieldErrors.map((f) => {
            const place = FIELD_PLACES[f.field.replace(/^body\./, '').split('.')[0] ?? ''];
            const words = t(f.message_key, f.params ?? {});
            return { place, words: place === undefined ? words : `${t(place.label)}: ${words}` };
          })
        : [];
    const shown = refusalMessages(
      t,
      error,
      placed.length > 0 ? placed.map((p) => p.words) : fieldMessages(t, error),
    );
    const first = placed.find((p) => p.place !== undefined)?.place;
    if (first !== undefined) setTab(first.tab);
    if (shown.length > 0) {
      setProblems(shown);
      // Seen at once, wherever the person had scrolled to.
      // Guarded: browsers without it (jsdom in tests) simply don't scroll.
      requestAnimationFrame(() => {
        const box = document.querySelector('[data-testid="cat-item-problems"]');
        if (box !== null && typeof box.scrollIntoView === 'function') {
          box.scrollIntoView({ block: 'nearest' });
        }
      });
    } else reportError(error);
  };

  const save = (extra: CatalogItemInput = {}) => {
    setProblems([]);
    if (item === undefined) {
      create.mutate(
        { body: { ...draft, ...extra }, key },
        {
          onSuccess: (made) => {
            void message.success(t('catalog_admin.saved'));
            void navigate(`/admin/catalog/items/${made.id}`, { replace: true });
          },
          onError: failed,
        },
      );
      return;
    }
    update.mutate(
      {
        id: item.id,
        body: { ...changes(draft, opened ?? item), ...extra },
        version: (opened ?? item).version,
      },
      {
        onSuccess: (saved) => {
          setDraft(draftOf(saved));
          setOpened(saved);
          void message.success(t('catalog_admin.saved'));
        },
        onError: failed,
      },
    );
  };

  if (id !== undefined && loaded.isLoading) return null;
  const busy = create.isPending || update.isPending;
  const missing = item?.missing_translations ?? [];
  // Template B's frame (D-147): Save in the sticky footer with Cancel before it, never in the
  // header or the middle of the form; Preview and the item's state stay in the header.
  return (
    <FormPage
      testId="cat-item"
      width="full"
      title={textIn(draft.names, locale) || t('catalog_admin.new_item')}
      back={{ label: t('nav.admin_catalog'), onClick: () => void navigate('/admin/catalog') }}
      cancel={
        <Button onClick={() => void navigate('/admin/catalog')} data-testid="cat-cancel">
          {t('actions.cancel')}
        </Button>
      }
      primary={
        <WriteButton
          type="primary"
          loading={busy}
          disabled={!dirty}
          whyDisabled={t('why.nothing_changed')}
          onClick={() => {
            save();
          }}
          data-testid="cat-save"
        >
          {t('actions.save')}
        </WriteButton>
      }
      extra={
        <Space wrap>
          {item !== undefined && <StatusTag item={item} />}
          {missing.length > 0 && (
            <Popover
              content={
                <ul style={{ margin: 0, paddingInlineStart: 18 }} data-testid="cat-missing-list">
                  {missing.map((m) => (
                    <li key={`${m.field}-${m.language}`}>
                      {t('catalog_admin.missing_item', {
                        field: fieldWords(t, m.field),
                        language: t(`catalog_admin.lang.${m.language}`),
                      })}
                    </li>
                  ))}
                </ul>
              }
            >
              <Button size="small" data-testid="cat-missing">
                {t('catalog_admin.missing', { count: missing.length })}
              </Button>
            </Popover>
          )}
          <Button
            icon={<EyeOutlined />}
            onClick={() => {
              setPreview(true);
            }}
            data-testid="cat-preview"
          >
            {t('catalog_admin.preview')}
          </Button>
        </Space>
      }
    >
      <Problems problems={problems} testId="cat-item-problems" />
      {item?.unpublished === true && (
        // REQ-CAT-025 AC3: saved edits wait here; requesters see the live item until published.
        <Alert
          type="info"
          showIcon
          data-testid="cat-unpublished"
          message={t('catalog_versions.unpublished_title')}
          description={t('catalog_versions.unpublished_body', {
            number: item.published_version ?? 1,
          })}
          action={
            <Space direction="vertical">
              <WriteButton
                size="small"
                type="primary"
                loading={publish.isPending}
                disabled={dirty}
                whyDisabled={t('catalog_versions.save_first')}
                onClick={() => {
                  publish.mutate(
                    { id: item.id, version: item.version },
                    {
                      onSuccess: (live) => {
                        void message.success(
                          t('catalog_versions.published', { number: live.published_version ?? 1 }),
                        );
                        setOpened(live);
                        setDraft(draftOf(live));
                      },
                      onError: failed,
                    },
                  );
                }}
                data-testid="cat-publish-changes"
              >
                {t('catalog_versions.publish')}
              </WriteButton>
              <WriteButton
                size="small"
                loading={discard.isPending}
                onClick={() => {
                  discard.mutate(
                    { id: item.id, version: item.version },
                    {
                      onSuccess: (live) => {
                        void message.success(t('catalog_versions.discarded'));
                        setOpened(live);
                        setDraft(draftOf(live));
                      },
                      onError: failed,
                    },
                  );
                }}
                data-testid="cat-discard-changes"
              >
                {t('catalog_versions.discard')}
              </WriteButton>
            </Space>
          }
        />
      )}
      <Tabs
        activeKey={tab}
        onChange={(next) => {
          setTab(next as Tab);
        }}
        items={[
          ...TABS.map((key) => ({
            key,
            label: t(`catalog_admin.tab.${key}`),
            children: (
              <Card size="small">
                <Typography.Paragraph type="secondary">
                  {t(`catalog_admin.tab.${key}_help`)}
                </Typography.Paragraph>
                {key === 'details' && <DetailsTab draft={draft} set={set} />}
                {key === 'form' && (
                  <Flex vertical gap={16}>
                    <QuestionsEditor
                      value={draft.questions ?? []}
                      onChange={(questions) => {
                        set({ questions });
                      }}
                      disabled={draft.kind === 'incident_template'}
                      priced={licence.has('catalog')}
                      sections={draft.form_sections ?? []}
                    />
                    {draft.kind !== 'incident_template' && (
                      <>
                        <FormSectionsEditor
                          value={draft.form_sections ?? []}
                          onChange={(form_sections) => {
                            // A removed section's questions leave it (the server refuses an
                            // unknown section); a rule still naming it is shown as a problem.
                            const keys = new Set(form_sections.map((s) => s.key));
                            set({
                              form_sections,
                              questions: (draft.questions ?? []).map((q) =>
                                q.section != null && !keys.has(q.section)
                                  ? { ...q, section: null }
                                  : q,
                              ),
                            });
                          }}
                          disabled={false}
                        />
                        <ItemFormRules
                          value={draft.form_rules ?? []}
                          onChange={(form_rules) => {
                            set({ form_rules });
                          }}
                          questions={draft.questions ?? []}
                          sections={draft.form_sections ?? []}
                        />
                      </>
                    )}
                    <Form layout="vertical" component="div">
                      <Form.Item
                        label={t('catalog_admin.subject_template')}
                        help={t('catalog_admin.subject_template_help')}
                      >
                        <Input
                          value={draft.subject_template ?? ''}
                          count={lengthLimit(200)}
                          onChange={(event) => {
                            set({ subject_template: event.target.value || null });
                          }}
                          data-testid="cat-subject-template"
                        />
                      </Form.Item>
                    </Form>
                  </Flex>
                )}
                {key === 'approval' && (
                  <ApprovalTab
                    draft={draft}
                    set={set}
                    linkOnlyRefusals={item?.link_only_refusals ?? []}
                  />
                )}
                {key === 'assignment' && <AssignmentTab draft={draft} set={set} />}
                {key === 'fulfilment' && (
                  <Flex vertical gap={16}>
                    <PlanEditor
                      value={draft.plan ?? []}
                      onChange={(plan) => {
                        set({ plan });
                      }}
                      disabled={draft.kind === 'incident_template'}
                      questions={draft.questions ?? []}
                      licensed={licence.has('catalog')}
                    />
                    <FulfilmentWorkflow draft={draft} set={set} licensed={licence.has('catalog')} />
                    <Flex align="center" gap={12}>
                      <Switch
                        checked={draft.auto_fulfil ?? true}
                        onChange={(auto_fulfil) => {
                          set({ auto_fulfil });
                        }}
                        aria-label={t('catalog_admin.auto_fulfil')}
                      />
                      <Typography.Text>{t('catalog_admin.auto_fulfil')}</Typography.Text>
                    </Flex>
                    <RequestOptions draft={draft} set={set} />
                    <PriceOptions draft={draft} set={set} />
                  </Flex>
                )}
                {key === 'audience' && item !== undefined && (
                  <AudienceEditor
                    kind="item"
                    id={item.id}
                    onSaved={(version) => {
                      // My own save moved the item's version: the next save (Publish) carries it,
                      // never a false "someone else changed this" (QA P4-03).
                      setOpened((was) => (was === undefined ? was : { ...was, version }));
                    }}
                  />
                )}
                {key === 'life' && (
                  <LifeTab
                    item={item}
                    draft={draft}
                    set={set}
                    busy={busy}
                    onStatus={(status) => {
                      save({ status });
                    }}
                  />
                )}
              </Card>
            ),
          })),
          // REQ-CAT-025: the versions of an item that has been published.
          ...(item?.published_version != null
            ? [
                {
                  key: 'versions',
                  label: t('catalog_versions.tab'),
                  children: (
                    <Card size="small">
                      <ItemVersions
                        item={item}
                        dirty={dirty}
                        onRestored={(restored) => {
                          setOpened(restored);
                          setDraft(draftOf(restored));
                        }}
                      />
                    </Card>
                  ),
                },
              ]
            : []),
        ]}
      />
      {preview && (
        <PreviewDrawer
          draft={draft}
          onClose={() => {
            setPreview(false);
          }}
        />
      )}
      <ConflictDialog
        open={conflict !== null}
        error={conflict}
        fieldLabel={(field) => t(`catalog_admin.field.${field}`)}
        opened={opened}
        latest={item}
        onReload={() => {
          // Discard mine: the form shows what is saved now.
          setConflict(null);
          void loaded.refetch().then((fresh) => {
            if (fresh.data !== undefined) {
              setDraft(draftOf(fresh.data));
              setOpened(fresh.data);
            }
          });
        }}
        onKeepMine={() => {
          // Keep mine on top of the latest: the next save carries the new version.
          setConflict(null);
          void loaded.refetch().then((fresh) => {
            if (fresh.data !== undefined) setOpened(fresh.data);
          });
        }}
      />
    </FormPage>
  );
}

interface TabProps {
  draft: Draft;
  set: (next: Partial<Draft>) => void;
}

/**
 * What the request form asks besides the questions (WP-047a S1): a quantity up to a maximum
 * (REQ-SR-014, Professional: shown only with the catalogue feature, and refused by the server
 * without it) and when it is needed (REQ-SR-015).
 */
const PERIODS = ['once', 'month', 'year'] as const;
const CHARGE_TO = ['requested_for_department', 'question'] as const;

/**
 * The item's price and charge-back (WP-047b S1; REQ-CAT-020, -021; Professional): a price once or
 * per month or year, an internal cost when it differs, and who a fulfilled request charges (the
 * requested-for person's department, or a form answer naming a cost centre). Base currency only
 * (D-164); requesters see prices only when the tenant shows them (D-184).
 */
function PriceOptions({ draft, set }: TabProps) {
  const t = useLabel();
  const { locale } = useAppearance();
  const licensed = useLicence().has('catalog');
  const asked = (draft.questions ?? []).filter((q) => q.kind === 'text' || q.kind === 'choice');
  const priced = draft.price != null || draft.internal_cost != null;
  if (!licensed && !priced && (draft.charge_to ?? 'requested_for_department') === CHARGE_TO[0]) {
    return null;
  }
  return (
    <Flex vertical gap={12} data-testid="catalog-price">
      <Typography.Text strong>{t('catalog_admin.price.title')}</Typography.Text>
      <Flex gap={12} wrap align="center">
        <InputNumber<string>
          stringMode
          min="0"
          step="0.01"
          precision={2}
          style={{ width: 180 }}
          placeholder={t('catalog_admin.price.price')}
          aria-label={t('catalog_admin.price.price')}
          disabled={!licensed}
          value={draft.price == null ? null : String(draft.price)}
          onChange={(value) => {
            set({ price: value === null || value === '' ? null : value });
          }}
          data-testid="catalog-price-amount"
        />
        <Select
          style={{ width: 160 }}
          aria-label={t('catalog_admin.price.period')}
          disabled={!licensed}
          value={draft.price_period ?? 'once'}
          options={PERIODS.map((p) => ({ value: p, label: t(`price_period.${p}`) }))}
          onChange={(price_period: (typeof PERIODS)[number]) => {
            set({ price_period });
          }}
          data-testid="catalog-price-period"
        />
        <InputNumber<string>
          stringMode
          min="0"
          step="0.01"
          precision={2}
          style={{ width: 180 }}
          placeholder={t('catalog_admin.price.internal_cost')}
          aria-label={t('catalog_admin.price.internal_cost')}
          disabled={!licensed}
          value={draft.internal_cost == null ? null : String(draft.internal_cost)}
          onChange={(value) => {
            set({ internal_cost: value === null || value === '' ? null : value });
          }}
          data-testid="catalog-internal-cost"
        />
      </Flex>
      <Flex gap={12} wrap align="center">
        <Select
          style={{ minWidth: 280 }}
          aria-label={t('catalog_admin.price.charge_to')}
          disabled={!licensed}
          value={draft.charge_to ?? 'requested_for_department'}
          options={CHARGE_TO.map((c) => ({ value: c, label: t(`catalog_charge_to.${c}`) }))}
          onChange={(charge_to: (typeof CHARGE_TO)[number]) => {
            set({ charge_to, charge_question_key: null });
          }}
          data-testid="catalog-charge-to"
        />
        {draft.charge_to === 'question' && (
          <Select
            style={{ minWidth: 220 }}
            aria-label={t('catalog_admin.price.charge_question')}
            placeholder={t('catalog_admin.price.charge_question')}
            value={draft.charge_question_key ?? undefined}
            options={asked.map((q) => ({ value: q.key, label: textIn(q.label, locale) || q.key }))}
            onChange={(charge_question_key: string) => {
              set({ charge_question_key });
            }}
            data-testid="catalog-charge-question"
          />
        )}
      </Flex>
      <Typography.Text type="secondary">{t('catalog_admin.price.help')}</Typography.Text>
    </Flex>
  );
}

/**
 * The item's own fulfilment workflow (WP-047a S5; REQ-SR-053, Professional): a service request
 * workflow, started when the plan would. Listed for those who may manage workflows; the server
 * checks the choice again (a published item needs one published and switched on).
 */
function FulfilmentWorkflow({ draft, set, licensed }: TabProps & { licensed: boolean }) {
  const t = useLabel();
  const mayManage = useAccess().can('workflows.manage');
  const flows = useWorkflows('service_request', licensed && mayManage);
  if (!licensed && draft.workflow_id == null) return null;
  return (
    <Flex vertical gap={4} data-testid="cat-fulfilment-workflow">
      <Typography.Text strong>{t('catalog_admin.workflow.title')}</Typography.Text>
      <Select
        allowClear
        style={{ maxWidth: 420 }}
        aria-label={t('catalog_admin.workflow.title')}
        placeholder={t('catalog_admin.workflow.none')}
        disabled={!mayManage}
        value={draft.workflow_id ?? undefined}
        options={(flows.data ?? []).map((flow) => ({
          value: flow.id,
          label:
            flow.published_version == null || !flow.enabled
              ? t('catalog_admin.workflow.not_ready', { name: flow.name })
              : flow.name,
        }))}
        onChange={(workflow_id: string | undefined) => {
          set({ workflow_id: workflow_id ?? null });
        }}
        data-testid="cat-workflow"
      />
      <Typography.Text type="secondary">{t('catalog_admin.workflow.help')}</Typography.Text>
    </Flex>
  );
}

function RequestOptions({ draft, set }: TabProps) {
  const t = useLabel();
  const hasCatalog = useLicence().has('catalog');
  const asksQuantity = draft.max_quantity != null;
  return (
    <Flex vertical gap={12} data-testid="catalog-request-options">
      {(hasCatalog || asksQuantity) && (
        <Flex align="center" gap={12} wrap>
          <Switch
            checked={asksQuantity}
            disabled={!hasCatalog && !asksQuantity}
            onChange={(on) => {
              set({ max_quantity: on ? 10 : null });
            }}
            aria-label={t('catalog_admin.asks_quantity')}
            data-testid="catalog-asks-quantity"
          />
          <Typography.Text>{t('catalog_admin.asks_quantity')}</Typography.Text>
          {asksQuantity && (
            <Typography.Text type="secondary">{t('catalog_admin.max_quantity')}</Typography.Text>
          )}
          {asksQuantity && (
            <InputNumber
              min={1}
              max={10_000}
              precision={0}
              value={draft.max_quantity ?? 1}
              onChange={(value) => {
                set({ max_quantity: value ?? 1 });
              }}
              aria-label={t('catalog_admin.max_quantity')}
              data-testid="catalog-max-quantity"
            />
          )}
        </Flex>
      )}
      <Flex align="center" gap={12}>
        <Switch
          checked={draft.asks_needed_by ?? false}
          onChange={(asks_needed_by) => {
            set({ asks_needed_by });
          }}
          aria-label={t('catalog_admin.asks_needed_by')}
          data-testid="catalog-asks-needed-by"
        />
        <Typography.Text>{t('catalog_admin.asks_needed_by')}</Typography.Text>
      </Flex>
      {/* REQ-CAT-022: how often one person may request it, and what happens over that. */}
      <Flex align="center" gap={12} wrap>
        <Switch
          checked={draft.request_limit != null}
          onChange={(on) => {
            set(
              on
                ? { request_limit: 1, request_limit_days: 365, over_limit: 'refuse' }
                : { request_limit: null, request_limit_days: null, over_limit: null },
            );
          }}
          aria-label={t('catalog_admin.request_limit')}
          data-testid="catalog-request-limit"
        />
        <Typography.Text>{t('catalog_admin.request_limit')}</Typography.Text>
        {draft.request_limit != null && (
          <>
            <InputNumber
              min={1}
              max={100}
              precision={0}
              value={draft.request_limit}
              onChange={(value) => {
                set({ request_limit: value ?? 1 });
              }}
              aria-label={t('catalog_admin.request_limit_count')}
              data-testid="catalog-request-limit-count"
            />
            <Typography.Text>{t('catalog_admin.request_limit_per')}</Typography.Text>
            <InputNumber
              min={1}
              max={3650}
              precision={0}
              value={draft.request_limit_days ?? 365}
              onChange={(value) => {
                set({ request_limit_days: value ?? 365 });
              }}
              aria-label={t('catalog_admin.request_limit_days')}
              data-testid="catalog-request-limit-days"
            />
            <Typography.Text>{t('catalog_admin.request_limit_days')}</Typography.Text>
            <Select
              value={draft.over_limit ?? 'refuse'}
              onChange={(over_limit: 'refuse' | 'extra_approval') => {
                set({ over_limit });
              }}
              aria-label={t('catalog_admin.over_limit')}
              options={(['refuse', 'extra_approval'] as const).map((v) => ({
                value: v,
                label: t(`catalog_over_limit.${v}`),
              }))}
              style={{ minWidth: 220 }}
              data-testid="catalog-over-limit"
            />
          </>
        )}
      </Flex>
    </Flex>
  );
}

function DetailsTab({ draft, set }: TabProps) {
  const t = useLabel();
  const hintIn = useTextIn();
  const { locale } = useAppearance();
  const categories = useCatalogCategories();
  const templates = useIncidentTemplates(draft.kind === 'incident_template');
  const paths = useMemo(
    () => categoryPaths(categories.data ?? [], locale),
    [categories.data, locale],
  );
  const categoryOptions = (categories.data ?? []).map((c) => ({
    value: c.id,
    label: paths.get(c.id),
  }));
  const [descriptionLang, setDescriptionLang] = useState<(typeof LANGUAGES)[number]>('en');
  return (
    <Form layout="vertical" component="div">
      <LabelsFields
        value={draft.names}
        onChange={(names) => {
          set({ names });
        }}
        testId="cat-name"
        autoFocus={false}
      />
      <Form.Item label={t('catalog_admin.summary')} help={t('catalog_admin.summary_help')}>
        <PerLanguage
          value={draft.summaries}
          onChange={(summaries) => {
            set({ summaries });
          }}
          testId="cat-summary"
          what={t('catalog_admin.summary')}
          limit={300}
          area
        />
      </Form.Item>
      <Form.Item label={t('catalog_admin.description')} help={t('catalog_admin.description_help')}>
        {/* The language of the text, by its name (QA10V-23: it said "Name in …"). */}
        <Segmented<(typeof LANGUAGES)[number]>
          value={descriptionLang}
          onChange={setDescriptionLang}
          aria-label={t('catalog_admin.description')}
          options={LANGUAGES.map((lang) => ({
            value: lang,
            label: t(`catalog_admin.lang.${lang}`),
          }))}
          style={{ marginBottom: 8 }}
          data-testid="cat-description-lang"
        />
        <div dir={descriptionLang === 'en' ? 'ltr' : 'rtl'} lang={descriptionLang}>
          <RichTextField
            key={descriptionLang}
            label={`${t('catalog_admin.description')} (${t(`catalog_admin.lang.${descriptionLang}`)})`}
            value={draft.descriptions?.[descriptionLang] ?? ''}
            onChange={(html) => {
              set({ descriptions: { ...(draft.descriptions ?? {}), [descriptionLang]: html } });
            }}
            testId={`cat-description-${descriptionLang}`}
          />
        </div>
      </Form.Item>
      <Flex gap={16} wrap>
        <Form.Item label={t('catalog_admin.category')} required style={{ minWidth: 260 }}>
          <Select
            allowClear
            value={draft.category_id ?? undefined}
            onChange={(category_id: string | undefined) => {
              set({ category_id: category_id ?? null });
            }}
            options={categoryOptions}
            aria-label={t('catalog_admin.category')}
            data-testid="cat-category"
          />
        </Form.Item>
        <Form.Item
          label={t('catalog_admin.extra_categories')}
          help={t('catalog_admin.extra_categories_help')}
          style={{ minWidth: 260, flex: 1 }}
        >
          <Select
            mode="multiple"
            maxCount={5}
            value={draft.extra_category_ids ?? []}
            onChange={(extra_category_ids: string[]) => {
              set({ extra_category_ids });
            }}
            options={categoryOptions.filter((o) => o.value !== draft.category_id)}
            aria-label={t('catalog_admin.extra_categories')}
          />
        </Form.Item>
        <Form.Item label={t('catalog_admin.icon')} style={{ minWidth: 200 }}>
          <Select
            allowClear
            value={draft.icon ?? undefined}
            onChange={(icon: string | undefined) => {
              set({ icon: icon ?? null });
            }}
            options={ICONS.map((code) => ({ value: code, label: t(`catalog_icon.${code}`) }))}
            aria-label={t('catalog_admin.icon')}
          />
        </Form.Item>
      </Flex>
      <Form.Item label={t('catalog_admin.keywords')} help={t('catalog_admin.keywords_help')}>
        <Flex vertical gap={8}>
          {LANGUAGES.map((lang) => (
            <Select
              key={lang}
              mode="tags"
              tokenSeparators={[',', '،']}
              placeholder={hintIn(t('catalog_admin.keywords'), lang)}
              aria-label={hintIn(t('catalog_admin.keywords'), lang)}
              value={draft.keywords?.[lang] ?? []}
              onChange={(words: string[]) => {
                set({ keywords: { ...(draft.keywords ?? {}), [lang]: words } });
              }}
              open={false}
              data-testid={`cat-keywords-${lang}`}
            />
          ))}
        </Flex>
      </Form.Item>
      <Flex gap={16} wrap>
        <Form.Item label={t('catalog_admin.audience')} help={t('catalog_admin.audience_help')}>
          <Radio.Group
            value={draft.audience ?? 'everyone'}
            onChange={(event) => {
              set({ audience: event.target.value as Draft['audience'] });
            }}
            options={(['everyone', 'technicians'] as const).map((a) => ({
              value: a,
              label: t(`catalog_item_audience.${a}`),
            }))}
          />
        </Form.Item>
        <Form.Item label={t('catalog_admin.featured')}>
          <Switch
            checked={draft.featured ?? false}
            onChange={(featured) => {
              set({ featured });
            }}
            aria-label={t('catalog_admin.featured')}
            data-testid="cat-featured"
          />
        </Form.Item>
        <Form.Item label={t('catalog_admin.business_service')} style={{ minWidth: 260 }}>
          <BusinessServicePicker
            value={draft.business_service_id ?? null}
            onChange={(business_service_id) => {
              set({ business_service_id });
            }}
          />
        </Form.Item>
        <Form.Item label={t('catalog_admin.owner')} style={{ minWidth: 260 }}>
          <UserPicker
            value={draft.owner_id ?? null}
            onChange={(owner_id) => {
              set({ owner_id });
            }}
            testId="cat-owner"
            ariaLabel={t('catalog_admin.owner')}
          />
        </Form.Item>
      </Flex>
      <Form.Item label={t('catalog_admin.kind')} help={t('catalog_admin.kind_help')}>
        <Radio.Group
          value={draft.kind ?? 'service'}
          onChange={(event) => {
            set({ kind: event.target.value as Draft['kind'] });
          }}
          options={(['service', 'incident_template'] as const).map((k) => ({
            value: k,
            label: t(`catalog_item_kind.${k}`),
          }))}
          data-testid="cat-kind"
        />
      </Form.Item>
      {draft.kind === 'incident_template' && (
        <Form.Item label={t('catalog_admin.template')} required>
          <Select
            value={draft.template_id ?? undefined}
            onChange={(template_id: string) => {
              set({ template_id });
            }}
            options={(templates.data ?? [])
              .filter((tpl) => tpl.for_requesters && !tpl.disabled)
              .map((tpl) => ({
                value: tpl.id,
                label: tpl.labels ? textIn(tpl.labels, locale) : (tpl.code ?? tpl.id),
              }))}
            aria-label={t('catalog_admin.template')}
            data-testid="cat-template"
          />
        </Form.Item>
      )}
    </Form>
  );
}

function ApprovalTab({
  draft,
  set,
  linkOnlyRefusals,
}: TabProps & { linkOnlyRefusals: readonly string[] }) {
  const t = useLabel();
  const licence = useLicence();
  const approval = draft.approval ?? null;
  const approvers = approval?.approvers ?? [];
  const manager = approvers.some((a) => a.kind === 'requested_for_manager');
  const people = approvers.filter((a) => a.kind === 'person');
  // WP-047a S2a: an item with stages edits them as a list (REQ-SR-029..032, Professional).
  const stages = approval?.stages ?? [];
  const staged = stages.length > 0;
  const put = (next: Partial<NonNullable<Draft['approval']>>) => {
    set({
      approval: {
        approvers: [],
        comments_required: false,
        self_approval: false,
        rule: 'any',
        escalate_to: 'backup',
        link_only: false,
        ...(approval ?? {}),
        ...next,
      },
    });
  };
  return (
    <Form layout="vertical" component="div">
      <Form.Item label={t('catalog_admin.approval.needed')}>
        <Switch
          checked={approval !== null}
          onChange={(on) => {
            set({
              approval: on
                ? {
                    approvers: [{ kind: 'requested_for_manager', person_id: null }],
                    comments_required: false,
                    self_approval: false,
                    rule: 'any',
                    escalate_to: 'backup',
                    link_only: false,
                  }
                : null,
            });
          }}
          aria-label={t('catalog_admin.approval.needed')}
          data-testid="cat-approval-on"
        />
      </Form.Item>
      {approval !== null && staged && (
        <StagesEditor
          stages={stages}
          questions={draft.questions ?? []}
          licensed={licence.has('catalog')}
          onChange={(next) => {
            put({ stages: next });
          }}
        />
      )}
      {approval !== null && !staged && licence.has('catalog') && (
        <WriteButton
          style={{ marginBottom: 16 }}
          onClick={() => {
            put({ stages: [stageOf(approval), blankStage()] });
          }}
          data-testid="cat-stages-start"
        >
          {t('catalog_admin.stages.start')}
        </WriteButton>
      )}
      {approval !== null && (
        <>
          {!staged && (
            <>
              <Form.Item label={t('catalog_admin.approval.who')}>
                <Flex vertical gap={8}>
                  <Switch
                    checked={manager}
                    onChange={(on) => {
                      put({
                        approvers: on
                          ? [{ kind: 'requested_for_manager', person_id: null }, ...people]
                          : people,
                      });
                    }}
                    aria-label={t('catalog_approver_kind.requested_for_manager')}
                    checkedChildren={t('catalog_approver_kind.requested_for_manager')}
                    unCheckedChildren={t('catalog_approver_kind.requested_for_manager')}
                    data-testid="cat-approval-manager"
                  />
                  {people.map((p, i) => (
                    <Flex key={p.person_id ?? i} gap={8}>
                      <UserPicker
                        value={p.person_id ?? null}
                        onChange={(person_id) => {
                          const next = [...people];
                          next[i] = { kind: 'person', person_id };
                          put({
                            approvers: [
                              ...(manager
                                ? [{ kind: 'requested_for_manager' as const, person_id: null }]
                                : []),
                              ...next,
                            ],
                          });
                        }}
                        testId={`cat-approver-${String(i)}`}
                        ariaLabel={t('catalog_approver_kind.person')}
                      />
                    </Flex>
                  ))}
                  <WriteButton
                    size="small"
                    style={{ alignSelf: 'flex-start' }}
                    disabled={approvers.length >= 10}
                    whyDisabled={t('why.max_approvers', { max: 10 })}
                    onClick={() => {
                      put({ approvers: [...approvers, { kind: 'person', person_id: null }] });
                    }}
                    data-testid="cat-approver-add"
                  >
                    {t('catalog_admin.approval.add_person')}
                  </WriteButton>
                </Flex>
              </Form.Item>
              <Form.Item label={t('catalog_admin.approval.backup')} style={{ maxWidth: 360 }}>
                <UserPicker
                  value={approval.backup_id ?? null}
                  onChange={(backup_id) => {
                    put({ backup_id });
                  }}
                  testId="cat-approval-backup"
                  ariaLabel={t('catalog_admin.approval.backup')}
                />
              </Form.Item>
              <EscalateToField
                value={approval.escalate_to}
                onChange={(escalate_to) => {
                  put({ escalate_to });
                }}
                testId="cat-approval-escalate-to"
              />
            </>
          )}
          {/* WP-047a S3b (REQ-SR-041, Essentials): request values whose change restarts approval;
              marked questions restart it too (the Form tab). */}
          <Form.Item
            label={t('catalog_admin.approval.restart_on')}
            extra={t('catalog_admin.approval.restart_on_help')}
          >
            <Checkbox.Group
              value={approval.restart_on ?? []}
              onChange={(restart_on) => {
                put({ restart_on });
              }}
              options={(['quantity', 'requested_for'] as const).map((code) => ({
                value: code,
                label: t(`restart_on.${code}`),
              }))}
              data-testid="cat-approval-restart-on"
            />
          </Form.Item>
          {/* D-244 (Haider 12-25): approval from the e-mailed link without signing in, only on
              an item that issues nothing, grants nothing and costs nothing. The server refuses
              it otherwise; the reasons (as last saved) show here and keep it off. */}
          <Form.Item
            label={t('catalog_admin.approval.link_only')}
            extra={t('catalog_admin.approval.link_only_help')}
          >
            <Flex vertical gap={4}>
              <Switch
                checked={approval.link_only}
                disabled={!approval.link_only && linkOnlyRefusals.length > 0}
                onChange={(link_only) => {
                  put({ link_only });
                }}
                aria-label={t('catalog_admin.approval.link_only')}
                data-testid="cat-approval-link-only"
                style={{ alignSelf: 'flex-start' }}
              />
              {linkOnlyRefusals.map((code) => (
                <Typography.Text key={code} type="secondary" data-testid="cat-link-only-refusal">
                  {t(`catalog_admin.approval.link_only_why.${code}`)}
                </Typography.Text>
              ))}
            </Flex>
          </Form.Item>
          <Flex gap={24} wrap>
            {!staged && (
              <>
                <SwitchRow
                  label={t('catalog_admin.approval.comments_required')}
                  checked={approval.comments_required}
                  onChange={(comments_required) => {
                    put({ comments_required });
                  }}
                />
                <SwitchRow
                  label={t('catalog_admin.approval.self_approval')}
                  checked={approval.self_approval}
                  onChange={(self_approval) => {
                    put({ self_approval });
                  }}
                />
              </>
            )}
            <SwitchRow
              label={t('catalog_admin.approval.requesters_see')}
              checked={draft.requesters_see_approval ?? true}
              onChange={(requesters_see_approval) => {
                set({ requesters_see_approval });
              }}
            />
            <SwitchRow
              label={t('catalog_admin.approval.technician_after')}
              checked={draft.technician_after_approval ?? false}
              onChange={(technician_after_approval) => {
                set({ technician_after_approval });
              }}
            />
          </Flex>
        </>
      )}
      {/* REQ-SR-029..032 are Professional: Essentials keeps today's one stage (S2a). */}
      {!licence.has('catalog') && (
        <Alert
          type="info"
          showIcon
          style={{ marginTop: 16 }}
          message={t('catalog_admin.approval.advanced')}
          description={t('catalog_admin.approval.advanced_upgrade')}
          data-testid="cat-approval-advanced"
        />
      )}
    </Form>
  );
}

function SwitchRow({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (on: boolean) => void;
}) {
  return (
    <Flex align="center" gap={8}>
      <Switch checked={checked} onChange={onChange} aria-label={label} />
      <Typography.Text>{label}</Typography.Text>
    </Flex>
  );
}

function AssignmentTab({ draft, set }: TabProps) {
  const t = useLabel();
  const groups = useUnits('groups');
  const policies = useSlaPolicies('service_request');
  return (
    <Form layout="vertical" component="div">
      <Flex gap={16} wrap>
        <Form.Item label={t('catalog_admin.priority')} style={{ minWidth: 200 }}>
          <Select
            value={draft.default_priority ?? undefined}
            onChange={(default_priority: string) => {
              set({ default_priority });
            }}
            options={PRIORITIES.map((p) => ({ value: p, label: t(`priority.${p}`) }))}
            aria-label={t('catalog_admin.priority')}
          />
        </Form.Item>
        <Form.Item label={t('catalog_admin.requester_sets_priority')}>
          <Switch
            checked={draft.requester_sets_priority ?? false}
            onChange={(requester_sets_priority) => {
              set({ requester_sets_priority });
            }}
            aria-label={t('catalog_admin.requester_sets_priority')}
          />
        </Form.Item>
      </Flex>
      <Flex gap={16} wrap>
        <Form.Item
          label={t('catalog_admin.group')}
          required
          help={t('catalog_admin.group_help')}
          style={{ minWidth: 260 }}
        >
          <Select
            allowClear
            value={draft.group_id ?? undefined}
            onChange={(group_id: string | undefined) => {
              set({ group_id: group_id ?? null });
            }}
            options={(groups.data ?? [])
              .filter((g) => !g.disabled || g.id === draft.group_id)
              .map((g) => ({ value: g.id, label: g.name }))}
            aria-label={t('catalog_admin.group')}
            data-testid="cat-group"
          />
        </Form.Item>
        <Form.Item label={t('catalog_admin.technician')} style={{ minWidth: 260 }}>
          <UserPicker
            value={draft.technician_id ?? null}
            onChange={(technician_id) => {
              set({ technician_id });
            }}
            testId="cat-technician"
            ariaLabel={t('catalog_admin.technician')}
          />
        </Form.Item>
      </Flex>
      <Form.Item label={t('catalog_admin.sla')} help={t('catalog_admin.sla_help')}>
        <Select
          allowClear
          style={{ maxWidth: 360 }}
          value={draft.sla_policy_id ?? undefined}
          onChange={(sla_policy_id: string | undefined) => {
            set({ sla_policy_id: sla_policy_id ?? null });
          }}
          options={(policies.data ?? []).map((p) => ({
            value: p.id,
            label: p.name,
            disabled: !p.enabled,
          }))}
          aria-label={t('catalog_admin.sla')}
        />
      </Form.Item>
      <SwitchRow
        label={t('catalog_admin.count_approval_time')}
        checked={draft.count_approval_time ?? false}
        onChange={(count_approval_time) => {
          set({ count_approval_time });
        }}
      />
    </Form>
  );
}

function LifeTab({
  item,
  draft,
  set,
  busy,
  onStatus,
}: TabProps & {
  item: CatalogItem | undefined;
  busy: boolean;
  onStatus: (status: CatalogItem['status']) => void;
}) {
  const t = useLabel();
  // The person's date and time format (lane C's QA10-P3-14), as the shared date fields show it.
  const { dates } = useAppearance();
  const timeFormat = dates.timeFormat === '12h' ? 'hh:mm A' : 'HH:mm';
  const status = item?.status ?? 'draft';
  return (
    <Form layout="vertical" component="div">
      <Flex gap={8} wrap style={{ marginBottom: 16 }}>
        {status !== 'published' && (
          <WriteButton
            type="primary"
            loading={busy}
            onClick={() => {
              onStatus('published');
            }}
            data-testid="cat-publish"
          >
            {t(status === 'retired' ? 'catalog_admin.publish_again' : 'catalog_admin.publish')}
          </WriteButton>
        )}
        {status === 'published' && (
          <WriteButton
            loading={busy}
            onClick={() => {
              onStatus('retired');
            }}
            data-testid="cat-retire"
          >
            {t('catalog_admin.retire')}
          </WriteButton>
        )}
      </Flex>
      <Flex gap={16} wrap>
        {status === 'draft' && (
          <Form.Item
            label={t('catalog_admin.publish_at')}
            help={t('catalog_admin.publish_at_help')}
          >
            <DatePicker
              showTime={{ format: timeFormat }}
              format={pickerFormat(dates, true)}
              value={draft.publish_at ? dayjs(draft.publish_at) : null}
              onChange={(value: dayjs.Dayjs | null) => {
                set({ publish_at: value ? value.toISOString() : null });
              }}
              aria-label={t('catalog_admin.publish_at')}
              data-testid="cat-publish-at"
            />
          </Form.Item>
        )}
        {status !== 'retired' && (
          <Form.Item label={t('catalog_admin.retire_at')}>
            <DatePicker
              showTime={{ format: timeFormat }}
              format={pickerFormat(dates, true)}
              value={draft.retire_at ? dayjs(draft.retire_at) : null}
              onChange={(value: dayjs.Dayjs | null) => {
                set({ retire_at: value ? value.toISOString() : null });
              }}
              aria-label={t('catalog_admin.retire_at')}
              data-testid="cat-retire-at"
            />
          </Form.Item>
        )}
      </Flex>
      <Typography.Text type="secondary">{t('catalog_admin.life_help')}</Typography.Text>
    </Form>
  );
}

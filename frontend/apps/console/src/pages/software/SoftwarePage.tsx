import { useQueryClient } from '@tanstack/react-query';
import {
  Button,
  Checkbox,
  Flex,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Segmented,
  Select,
  Table,
} from 'antd';
import { useState } from 'react';
import { useSearchParams } from 'react-router';

import {
  softwareKeys,
  useSoftwareCategories,
  useSoftwareChange,
  useSoftwareManufacturers,
  useSoftwareTitles,
  useSoftwareTypes,
  type SoftwareCategory,
  type SoftwareManufacturer,
  type SoftwareTitle,
  type SoftwareTitleView,
  type SoftwareType,
} from '@supportx/api-client';
import { useTenantChannel } from '@supportx/realtime';
import {
  CellText,
  EmptyText,
  ListPage,
  NoAccess,
  PageHeader,
  Tabs,
  lengthLimit,
  reportError,
  ToneTag,
  useAccess,
  useLabel,
  WriteButton,
} from '@supportx/ui';

import { Problems } from '../admin/incidents/shared';
import { useAssetSaveProblems } from '../assets/problems';
import { ComplianceTab } from './ComplianceTab';
import { InstallationsTab } from './InstallationsTab';
import { LicencesTab } from './LicencesTab';
import { SuiteMembers } from './SuiteMembers';

const VIEWS: SoftwareTitleView[] = ['all', 'suites', 'unidentified', 'prohibited'];
const MEANINGS = ['managed', 'prohibited', 'freeware', 'shareware', 'excluded', 'unidentified'];

/** A type's name: the built-in ones by their meaning's label, the admins' own by their name. */
function useTypeName() {
  const t = useLabel();
  return (type: SoftwareType | undefined) =>
    type === undefined
      ? ''
      : type.system
        ? t(`software_meaning.${type.meaning}`)
        : (type.name ?? t(`software_meaning.${type.meaning}`));
}

const manufacturerName = (m: SoftwareManufacturer | undefined) =>
  m === undefined ? '' : (m.display_name ?? m.name);

/**
 * The software catalogue (WP-065 L1; REQ-SAM-001..004): titles by view, with their manufacturer,
 * type and category; manufacturers (with merge), categories and types. Another person's change
 * arrives live on the tenant channel (`assets.software_changed`, rule 5c).
 */
const TABS = [
  'licences',
  'compliance',
  'installations',
  'titles',
  'manufacturers',
  'categories',
  'types',
];
const LICENCE_PARAMS = ['order', 'licence'];

export function SoftwarePage() {
  const t = useLabel();
  const access = useAccess();
  const queryClient = useQueryClient();
  const allowed = access.can('software.view');
  // A link may open a tab (`?tab=licences`, e.g. from a purchase order's receipt, lane B's B3-2).
  const [params, setParams] = useSearchParams();
  const asked = params.get('tab');
  const tab = asked !== null && TABS.includes(asked) ? asked : 'licences';
  useTenantChannel(
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched it
      if (message.type === 'assets.software_changed') {
        void queryClient.invalidateQueries({ queryKey: softwareKeys.all });
      }
    },
    { covers: [softwareKeys.all] },
  );
  if (!allowed) return <NoAccess titleKey="nav.software" />;
  return (
    <ListPage testId="software-page" header={<PageHeader title={t('nav.software')} />}>
      <Tabs
        destroyOnHidden
        activeKey={tab}
        onChange={(key) => {
          setParams(
            (now) => {
              const next = new URLSearchParams(now);
              next.set('tab', key);
              // The licences tab's own filters stay with it.
              if (key !== 'licences')
                LICENCE_PARAMS.forEach((name) => {
                  next.delete(name);
                });
              return next;
            },
            { replace: true },
          );
        }}
        items={[
          { key: 'licences', label: t('software.tab.licences'), children: <LicencesTab /> },
          {
            key: 'compliance',
            label: t('software.tab.compliance'),
            children: <ComplianceTab />,
          },
          {
            key: 'installations',
            label: t('software.tab.installations'),
            children: <InstallationsTab />,
          },
          { key: 'titles', label: t('software.tab.titles'), children: <Titles /> },
          {
            key: 'manufacturers',
            label: t('software.tab.manufacturers'),
            children: <Manufacturers />,
          },
          { key: 'categories', label: t('software.tab.categories'), children: <Categories /> },
          { key: 'types', label: t('software.tab.types'), children: <Types /> },
        ]}
      />
    </ListPage>
  );
}

interface TitleDraft {
  name: string;
  version_label: string;
  manufacturer_id: string | null;
  category_id: string | null;
  type_id: string | null;
  is_suite: boolean;
  description: string;
  cost: number | null;
}

const draftOf = (title: SoftwareTitle | null): TitleDraft => ({
  name: title?.name ?? '',
  version_label: title?.version_label ?? '',
  manufacturer_id: title?.manufacturer_id ?? null,
  category_id: title?.category_id ?? null,
  type_id: title?.type_id ?? null,
  is_suite: title?.is_suite ?? false,
  description: title?.description ?? '',
  cost: title?.cost === undefined || title.cost === null ? null : Number(title.cost),
});

function Titles() {
  const t = useLabel();
  const access = useAccess();
  const typeName = useTypeName();
  const [view, setView] = useState<SoftwareTitleView>('all');
  const [q, setQ] = useState('');
  const titles = useSoftwareTitles(view, q);
  const manufacturers = useSoftwareManufacturers();
  const categories = useSoftwareCategories();
  const types = useSoftwareTypes();
  const change = useSoftwareChange();
  const { problems, show, clear } = useAssetSaveProblems();
  const [editing, setEditing] = useState<{
    title: SoftwareTitle | null;
    draft: TitleDraft;
    key: string;
  }>();
  const canManage = access.can('software.manage');
  const seesCost = access.can('assets.view_financials');
  const [membersOf, setMembersOf] = useState<SoftwareTitle>();
  const live = (manufacturers.data ?? []).filter((m) => m.merged_into_id == null);
  const byManufacturer = new Map((manufacturers.data ?? []).map((m) => [m.id, m]));
  const byCategory = new Map((categories.data ?? []).map((c) => [c.id, c]));
  const byType = new Map((types.data ?? []).map((k) => [k.id, k]));
  const rows = titles.data?.pages.flatMap((p) => p.items) ?? [];
  const open = (title: SoftwareTitle | null) => {
    clear();
    setEditing({ title, draft: draftOf(title), key: crypto.randomUUID() });
  };
  const save = () => {
    if (editing === undefined) return;
    const d = editing.draft;
    const blank = (v: string) => (v.trim() === '' ? null : v.trim());
    const all = {
      name: d.name.trim(),
      version_label: blank(d.version_label),
      manufacturer_id: d.manufacturer_id,
      category_id: d.category_id,
      type_id: d.type_id,
      is_suite: d.is_suite,
      description: blank(d.description),
      ...(seesCost ? { cost: d.cost === null ? null : d.cost.toFixed(2) } : {}),
    };
    const close = () => {
      setEditing(undefined);
    };
    if (editing.title === null) {
      change.mutate(
        { kind: 'create_title', key: editing.key, body: all },
        { onSuccess: close, onError: show },
      );
      return;
    }
    const before = draftOf(editing.title);
    const body = Object.fromEntries(
      Object.entries(all).filter(([field]) => {
        const k = field as keyof TitleDraft;
        return d[k] !== before[k];
      }),
    );
    change.mutate(
      { kind: 'title', id: editing.title.id, version: editing.title.version, body },
      { onSuccess: close, onError: show },
    );
  };
  const set = (patch: Partial<TitleDraft>) => {
    if (editing !== undefined) setEditing({ ...editing, draft: { ...editing.draft, ...patch } });
  };
  return (
    <>
      <Flex gap={12} wrap justify="space-between" style={{ marginBottom: 12 }}>
        <Flex gap={12} wrap>
          <Segmented<SoftwareTitleView>
            value={view}
            onChange={setView}
            options={VIEWS.map((v) => ({ value: v, label: t(`software.view.${v}`) }))}
            data-testid="software-views"
          />
          <Input.Search
            allowClear
            placeholder={t('software.search')}
            aria-label={t('software.search')}
            onSearch={(value) => {
              setQ(value.trim());
            }}
            style={{ width: 260, maxWidth: '100%' }}
            data-testid="software-search"
          />
        </Flex>
        {canManage && (
          <WriteButton
            type="primary"
            onClick={() => {
              open(null);
            }}
            data-testid="software-title-add"
          >
            {t('software.add_title')}
          </WriteButton>
        )}
      </Flex>
      <Table<SoftwareTitle>
        size="small"
        rowKey="id"
        pagination={false}
        loading={titles.isLoading}
        dataSource={rows}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: <EmptyText>{t('software.no_titles')}</EmptyText> }}
        columns={[
          {
            key: 'name',
            title: t('software.field.name'),
            render: (_: unknown, title: SoftwareTitle) => (
              <Flex gap={8} align="center">
                {canManage ? (
                  <Button
                    type="link"
                    style={{ padding: 0 }}
                    onClick={() => {
                      open(title);
                    }}
                    data-testid={`software-title-${title.id}`}
                  >
                    <CellText title={title.name}>{title.name}</CellText>
                  </Button>
                ) : (
                  <CellText title={title.name}>{title.name}</CellText>
                )}
                {title.is_suite && <ToneTag tone="default">{t('software.suite')}</ToneTag>}
                {/* BID-045: a suite's members, by name; changed with software.manage. */}
                {title.is_suite && (
                  <Button
                    type="link"
                    size="small"
                    onClick={() => {
                      setMembersOf(title);
                    }}
                    data-testid={`software-members-${title.id}`}
                  >
                    {t('software.members.open')}
                  </Button>
                )}
              </Flex>
            ),
          },
          {
            key: 'version',
            title: t('software.field.version_label'),
            render: (_: unknown, title: SoftwareTitle) => (
              <bdi dir="ltr">{title.version_label ?? ''}</bdi>
            ),
          },
          {
            key: 'manufacturer',
            title: t('software.field.manufacturer'),
            render: (_: unknown, title: SoftwareTitle) => (
              <CellText>
                {manufacturerName(
                  title.manufacturer_id == null
                    ? undefined
                    : byManufacturer.get(title.manufacturer_id),
                )}
              </CellText>
            ),
          },
          {
            key: 'type',
            title: t('software.field.type'),
            render: (_: unknown, title: SoftwareTitle) => {
              const type = byType.get(title.type_id);
              return (
                <ToneTag tone={type?.meaning === 'prohibited' ? 'error' : 'default'}>
                  <span data-testid={`software-type-${title.id}`}>{typeName(type)}</span>
                </ToneTag>
              );
            },
          },
          {
            key: 'category',
            title: t('software.field.category'),
            render: (_: unknown, title: SoftwareTitle) => (
              <CellText>
                {title.category_id == null ? '' : (byCategory.get(title.category_id)?.name ?? '')}
              </CellText>
            ),
          },
        ]}
      />
      {titles.hasNextPage && (
        <Flex justify="center" style={{ marginTop: 12 }}>
          <Button
            loading={titles.isFetchingNextPage}
            onClick={() => {
              void titles.fetchNextPage();
            }}
          >
            {t('assets.admin.load_more')}
          </Button>
        </Flex>
      )}
      {membersOf !== undefined && (
        <SuiteMembers
          suite={membersOf}
          canManage={canManage}
          onClose={() => {
            setMembersOf(undefined);
          }}
        />
      )}
      <Modal
        open={editing !== undefined}
        width={640}
        title={editing?.title === null ? t('software.add_title') : t('software.edit_title')}
        okText={t('actions.save')}
        cancelText={t('actions.cancel')}
        onOk={save}
        onCancel={() => {
          setEditing(undefined);
        }}
        confirmLoading={change.isPending}
        destroyOnHidden
        footer={(buttons) => (
          <Flex justify="space-between" gap={8}>
            <span>
              {editing?.title != null && (
                <Popconfirm
                  title={t('software.delete_confirm', { name: editing.title.name })}
                  okText={t('actions.delete')}
                  cancelText={t('actions.cancel')}
                  onConfirm={() => {
                    const title = editing.title;
                    if (title === null) return;
                    change.mutate(
                      { kind: 'delete_title', id: title.id, version: title.version },
                      {
                        onSuccess: () => {
                          setEditing(undefined);
                        },
                        onError: show,
                      },
                    );
                  }}
                >
                  <Button danger data-testid="software-title-delete">
                    {t('actions.delete')}
                  </Button>
                </Popconfirm>
              )}
            </span>
            <Flex gap={8}>{buttons}</Flex>
          </Flex>
        )}
        data-testid="software-title-dialog"
      >
        {editing !== undefined && (
          <Form layout="vertical">
            <Problems problems={problems} testId="software-title-problems" />
            <Form.Item label={t('software.field.name')} htmlFor="software-name" required>
              <Input
                id="software-name"
                dir="auto"
                count={lengthLimit(200)}
                value={editing.draft.name}
                onChange={(event) => {
                  set({ name: event.target.value });
                }}
                data-testid="software-title-name"
              />
            </Form.Item>
            <Form.Item label={t('software.field.version_label')} htmlFor="software-version">
              <Input
                id="software-version"
                dir="ltr"
                count={lengthLimit(100)}
                value={editing.draft.version_label}
                onChange={(event) => {
                  set({ version_label: event.target.value });
                }}
              />
            </Form.Item>
            <Form.Item label={t('software.field.manufacturer')} htmlFor="software-manufacturer">
              <Select
                id="software-manufacturer"
                allowClear
                showSearch
                optionFilterProp="label"
                value={editing.draft.manufacturer_id}
                options={live.map((m) => ({ value: m.id, label: manufacturerName(m) }))}
                onChange={(value: string | undefined) => {
                  set({ manufacturer_id: value ?? null });
                }}
                data-testid="software-title-manufacturer"
              />
            </Form.Item>
            <Form.Item label={t('software.field.type')} htmlFor="software-type">
              <Select
                id="software-type"
                allowClear
                value={editing.draft.type_id}
                placeholder={t('software_meaning.unidentified')}
                options={(types.data ?? []).map((k) => ({ value: k.id, label: typeName(k) }))}
                onChange={(value: string | undefined) => {
                  set({ type_id: value ?? null });
                }}
                data-testid="software-title-type"
              />
            </Form.Item>
            <Form.Item label={t('software.field.category')} htmlFor="software-category">
              <Select
                id="software-category"
                allowClear
                value={editing.draft.category_id}
                options={(categories.data ?? []).map((c) => ({ value: c.id, label: c.name }))}
                onChange={(value: string | undefined) => {
                  set({ category_id: value ?? null });
                }}
              />
            </Form.Item>
            {seesCost && (
              <Form.Item label={t('software.field.cost')} htmlFor="software-cost">
                <InputNumber
                  id="software-cost"
                  min={0}
                  precision={2}
                  style={{ width: '100%' }}
                  value={editing.draft.cost}
                  onChange={(value) => {
                    set({ cost: value });
                  }}
                />
              </Form.Item>
            )}
            <Form.Item label={t('software.field.description')} htmlFor="software-description">
              <Input.TextArea
                id="software-description"
                dir="auto"
                rows={2}
                count={lengthLimit(2000)}
                value={editing.draft.description}
                onChange={(event) => {
                  set({ description: event.target.value });
                }}
              />
            </Form.Item>
            <Checkbox
              checked={editing.draft.is_suite}
              onChange={(event) => {
                set({ is_suite: event.target.checked });
              }}
            >
              {t('software.field.is_suite')}
            </Checkbox>
          </Form>
        )}
      </Modal>
    </>
  );
}

/** One "add by name" dialog, shared by manufacturers and categories. */
function AddByName({
  open,
  titleKey,
  testId,
  pending,
  problems,
  onSave,
  onClose,
}: {
  open: boolean;
  titleKey: 'software.add_manufacturer' | 'software.add_category';
  testId: string;
  pending: boolean;
  problems: string[];
  onSave: (name: string) => void;
  onClose: () => void;
}) {
  const t = useLabel();
  const [name, setName] = useState('');
  return (
    <Modal
      open={open}
      title={t(titleKey)}
      okText={t('actions.save')}
      cancelText={t('actions.cancel')}
      onOk={() => {
        if (name.trim() !== '') onSave(name.trim());
      }}
      onCancel={onClose}
      afterClose={() => {
        setName('');
      }}
      confirmLoading={pending}
      destroyOnHidden
      data-testid={`${testId}-dialog`}
    >
      <Problems problems={problems} testId={`${testId}-problems`} />
      <Form layout="vertical">
        <Form.Item label={t('software.field.name')} htmlFor={`${testId}-name`} required>
          <Input
            id={`${testId}-name`}
            dir="auto"
            count={lengthLimit(200)}
            value={name}
            onChange={(event) => {
              setName(event.target.value);
            }}
            data-testid={`${testId}-name`}
          />
        </Form.Item>
      </Form>
    </Modal>
  );
}

function Manufacturers() {
  const t = useLabel();
  const access = useAccess();
  const manufacturers = useSoftwareManufacturers();
  const change = useSoftwareChange();
  const { problems, show, clear } = useAssetSaveProblems();
  const [adding, setAdding] = useState<string>();
  const [merging, setMerging] = useState<{ merged: SoftwareManufacturer; into?: string }>();
  const canConfigure = access.can('software.configure');
  const live = (manufacturers.data ?? []).filter((m) => m.merged_into_id == null);
  return (
    <>
      {canConfigure && (
        <Flex justify="end" style={{ marginBottom: 12 }}>
          <WriteButton
            type="primary"
            onClick={() => {
              clear();
              setAdding(crypto.randomUUID());
            }}
            data-testid="software-manufacturer-add"
          >
            {t('software.add_manufacturer')}
          </WriteButton>
        </Flex>
      )}
      <Table<SoftwareManufacturer>
        size="small"
        rowKey="id"
        pagination={false}
        loading={manufacturers.isLoading}
        dataSource={live}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: <EmptyText>{t('software.no_manufacturers')}</EmptyText> }}
        columns={[
          {
            key: 'name',
            title: t('software.field.name'),
            render: (_: unknown, m: SoftwareManufacturer) => (
              <CellText title={manufacturerName(m)}>{manufacturerName(m)}</CellText>
            ),
          },
          {
            key: 'actions',
            title: <span className="sr-only">{t('assets.admin.actions')}</span>,
            render: (_: unknown, m: SoftwareManufacturer) =>
              canConfigure &&
              live.length > 1 && (
                <Flex justify="end">
                  <Button
                    type="link"
                    onClick={() => {
                      clear();
                      setMerging({ merged: m });
                    }}
                    data-testid={`software-manufacturer-merge-${m.id}`}
                  >
                    {t('software.merge')}
                  </Button>
                </Flex>
              ),
          },
        ]}
      />
      <AddByName
        open={adding !== undefined}
        titleKey="software.add_manufacturer"
        testId="software-manufacturer"
        pending={change.isPending}
        problems={problems}
        onClose={() => {
          setAdding(undefined);
        }}
        onSave={(name) => {
          if (adding === undefined) return;
          change.mutate(
            { kind: 'create_manufacturer', key: adding, name },
            {
              onSuccess: () => {
                setAdding(undefined);
              },
              onError: show,
            },
          );
        }}
      />
      <Modal
        open={merging !== undefined}
        title={t('software.merge_title', { name: manufacturerName(merging?.merged) })}
        okText={t('software.merge')}
        cancelText={t('actions.cancel')}
        okButtonProps={{ disabled: merging?.into === undefined }}
        confirmLoading={change.isPending}
        onCancel={() => {
          setMerging(undefined);
        }}
        onOk={() => {
          if (merging?.into === undefined) return;
          change.mutate(
            {
              kind: 'merge',
              survivorId: merging.into,
              mergedId: merging.merged.id,
              mergedVersion: merging.merged.version,
            },
            {
              onSuccess: () => {
                setMerging(undefined);
              },
              onError: show,
            },
          );
        }}
        destroyOnHidden
        data-testid="software-merge-dialog"
      >
        <Problems problems={problems} testId="software-merge-problems" />
        <p>{t('software.merge_help')}</p>
        <Form layout="vertical">
          <Form.Item label={t('software.merge_into')} htmlFor="software-merge-into" required>
            <Select
              id="software-merge-into"
              showSearch
              optionFilterProp="label"
              value={merging?.into}
              options={live
                .filter((m) => m.id !== merging?.merged.id)
                .map((m) => ({ value: m.id, label: manufacturerName(m) }))}
              onChange={(value: string) => {
                if (merging !== undefined) setMerging({ ...merging, into: value });
              }}
              data-testid="software-merge-into"
            />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

function Categories() {
  const t = useLabel();
  const access = useAccess();
  const categories = useSoftwareCategories();
  const change = useSoftwareChange();
  const { problems, show, clear } = useAssetSaveProblems();
  const [adding, setAdding] = useState<string>();
  const canConfigure = access.can('software.configure');
  return (
    <>
      {canConfigure && (
        <Flex justify="end" style={{ marginBottom: 12 }}>
          <WriteButton
            type="primary"
            onClick={() => {
              clear();
              setAdding(crypto.randomUUID());
            }}
            data-testid="software-category-add"
          >
            {t('software.add_category')}
          </WriteButton>
        </Flex>
      )}
      <Table<SoftwareCategory>
        size="small"
        rowKey="id"
        pagination={false}
        loading={categories.isLoading}
        dataSource={categories.data ?? []}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: <EmptyText>{t('software.no_categories')}</EmptyText> }}
        columns={[
          {
            key: 'name',
            title: t('software.field.name'),
            render: (_: unknown, c: SoftwareCategory) => (
              <CellText title={c.name}>{c.name}</CellText>
            ),
          },
          {
            key: 'actions',
            title: <span className="sr-only">{t('assets.admin.actions')}</span>,
            render: (_: unknown, c: SoftwareCategory) =>
              canConfigure && (
                <Flex justify="end">
                  <Popconfirm
                    title={t('assets.admin.delete_confirm', { name: c.name })}
                    okText={t('actions.delete')}
                    cancelText={t('actions.cancel')}
                    onConfirm={() => {
                      change.mutate(
                        { kind: 'delete_category', id: c.id, version: c.version },
                        { onError: reportError },
                      );
                    }}
                  >
                    <Button type="link" danger>
                      {t('actions.delete')}
                    </Button>
                  </Popconfirm>
                </Flex>
              ),
          },
        ]}
      />
      <AddByName
        open={adding !== undefined}
        titleKey="software.add_category"
        testId="software-category"
        pending={change.isPending}
        problems={problems}
        onClose={() => {
          setAdding(undefined);
        }}
        onSave={(name) => {
          if (adding === undefined) return;
          change.mutate(
            { kind: 'create_category', key: adding, name },
            {
              onSuccess: () => {
                setAdding(undefined);
              },
              onError: show,
            },
          );
        }}
      />
    </>
  );
}

function Types() {
  const t = useLabel();
  const access = useAccess();
  const typeName = useTypeName();
  const types = useSoftwareTypes();
  const change = useSoftwareChange();
  const { problems, show, clear } = useAssetSaveProblems();
  const [adding, setAdding] = useState<{ key: string; name: string; meaning?: string }>();
  const canConfigure = access.can('software.configure');
  return (
    <>
      {canConfigure && (
        <Flex justify="end" style={{ marginBottom: 12 }}>
          <WriteButton
            type="primary"
            onClick={() => {
              clear();
              setAdding({ key: crypto.randomUUID(), name: '' });
            }}
            data-testid="software-type-add"
          >
            {t('software.add_type')}
          </WriteButton>
        </Flex>
      )}
      <Table<SoftwareType>
        size="small"
        rowKey="id"
        pagination={false}
        loading={types.isLoading}
        dataSource={types.data ?? []}
        scroll={{ x: 'max-content' }}
        columns={[
          {
            key: 'name',
            title: t('software.field.name'),
            render: (_: unknown, k: SoftwareType) => (
              <Flex gap={8} align="center">
                <CellText>{typeName(k)}</CellText>
                {k.system && <ToneTag tone="default">{t('software.built_in')}</ToneTag>}
              </Flex>
            ),
          },
          {
            key: 'meaning',
            title: t('software.field.meaning'),
            render: (_: unknown, k: SoftwareType) => t(`software_meaning.${k.meaning}`),
          },
          {
            key: 'actions',
            title: <span className="sr-only">{t('assets.admin.actions')}</span>,
            render: (_: unknown, k: SoftwareType) =>
              canConfigure &&
              !k.system && (
                <Flex justify="end">
                  <Popconfirm
                    title={t('assets.admin.delete_confirm', { name: typeName(k) })}
                    okText={t('actions.delete')}
                    cancelText={t('actions.cancel')}
                    onConfirm={() => {
                      change.mutate(
                        { kind: 'delete_type', id: k.id, version: k.version },
                        { onError: reportError },
                      );
                    }}
                  >
                    <Button type="link" danger>
                      {t('actions.delete')}
                    </Button>
                  </Popconfirm>
                </Flex>
              ),
          },
        ]}
      />
      <Modal
        open={adding !== undefined}
        title={t('software.add_type')}
        okText={t('actions.save')}
        cancelText={t('actions.cancel')}
        okButtonProps={{ disabled: adding?.meaning === undefined || adding.name.trim() === '' }}
        confirmLoading={change.isPending}
        onCancel={() => {
          setAdding(undefined);
        }}
        onOk={() => {
          if (adding?.meaning === undefined) return;
          change.mutate(
            {
              kind: 'create_type',
              key: adding.key,
              name: adding.name.trim(),
              meaning: adding.meaning,
            },
            {
              onSuccess: () => {
                setAdding(undefined);
              },
              onError: show,
            },
          );
        }}
        destroyOnHidden
        data-testid="software-type-dialog"
      >
        <Problems problems={problems} testId="software-type-problems" />
        {adding !== undefined && (
          <Form layout="vertical">
            <Form.Item label={t('software.field.name')} htmlFor="software-type-name" required>
              <Input
                id="software-type-name"
                dir="auto"
                count={lengthLimit(200)}
                value={adding.name}
                onChange={(event) => {
                  setAdding({ ...adding, name: event.target.value });
                }}
                data-testid="software-type-name"
              />
            </Form.Item>
            <Form.Item label={t('software.field.meaning')} htmlFor="software-type-meaning" required>
              <Select
                id="software-type-meaning"
                value={adding.meaning}
                options={MEANINGS.map((m) => ({ value: m, label: t(`software_meaning.${m}`) }))}
                onChange={(value: string) => {
                  setAdding({ ...adding, meaning: value });
                }}
                data-testid="software-type-meaning"
              />
            </Form.Item>
          </Form>
        )}
      </Modal>
    </>
  );
}

import { useQueryClient } from '@tanstack/react-query';
import { App, Button, Flex, Form, Input, Modal, Select, Table } from 'antd';
import { useState } from 'react';

import {
  queryKeys,
  useVendorCategories,
  useVendorCategoryChange,
  type VendorCategory,
} from '@supportx/api-client';
import { useTenantChannel } from '@supportx/realtime';
import {
  ListPage,
  NoAccess,
  PageHeader,
  ToneTag,
  WriteButton,
  lengthLimit,
  reportError,
  useAccess,
  useAppearance,
  useLabel,
  usePageCrumbs,
} from '@supportx/ui';

import { colourTone } from './look';
import { categoryName, categoryTone } from './vendorLook';

const COLOURS = ['grey', 'blue', 'teal', 'green', 'amber', 'red', 'purple'] as const;
type Colour = (typeof COLOURS)[number];

interface Draft {
  api_name: string;
  name_en: string;
  name_ar?: string;
  name_ur?: string;
  colour: Colour;
}

/**
 * Vendor categories (item 34, VMQA-84 S1; Haider Q1, Q3): anyone with vendors.manage keeps them
 * with a colour. A built-in keeps its label; any can be recoloured or retired (off vendors that
 * don't have it yet); a tenant's own one no vendor has can be removed (the server refuses
 * otherwise). Live: another person's change arrives on the tenant broadcast.
 */
export function VendorCategoriesPage() {
  const t = useLabel();
  const { locale } = useAppearance();
  const { can } = useAccess();
  const { message, modal } = App.useApp();
  const allowed = can('vendors.manage');
  const types = useVendorCategories(allowed);
  const change = useVendorCategoryChange();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<VendorCategory | 'new' | null>(null);
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [form] = Form.useForm<Draft>();
  usePageCrumbs([
    { label: t('assets.record.vendors'), path: '/assets/vendors' },
    { label: t('vendor.categories_admin.title') },
  ]);
  useTenantChannel(
    (event) => {
      if (event.covered === true) return; // a refresh: `covers` refetched them
      if (event.type === 'procurement.vendor_categories_changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.vendors.categories });
      }
    },
    { covers: [queryKeys.vendors.categories] },
  );
  if (!allowed) return <NoAccess titleKey="vendor.categories_admin.title" />;

  const open = (row: VendorCategory | 'new') => {
    setEditing(row);
    form.setFieldsValue(
      row === 'new'
        ? { api_name: '', name_en: '', name_ar: '', name_ur: '', colour: 'grey' }
        : {
            api_name: row.api_name,
            name_en: row.names.en ?? '',
            name_ar: row.names.ar ?? '',
            name_ur: row.names.ur ?? '',
            colour: row.colour as Colour,
          },
    );
  };
  const close = () => {
    setEditing(null);
    form.resetFields();
  };
  const names = (draft: Draft): Record<string, string> => {
    const out: Record<string, string> = { en: draft.name_en.trim() };
    if (draft.name_ar?.trim()) out.ar = draft.name_ar.trim();
    if (draft.name_ur?.trim()) out.ur = draft.name_ur.trim();
    return out;
  };
  const done = {
    onSuccess: () => {
      void message.success(t('vendor.categories_admin.saved'));
      setKey(crypto.randomUUID());
      close();
    },
    onError: (error: unknown) => {
      setKey(crypto.randomUUID());
      reportError(error);
    },
  };
  const builtIn = editing !== null && editing !== 'new' && editing.built_in;

  return (
    <ListPage
      testId="vendor-categories"
      header={
        <PageHeader
          title={t('vendor.categories_admin.title')}
          extra={
            <WriteButton
              type="primary"
              onClick={() => {
                open('new');
              }}
              data-testid="vendor-categories-new"
            >
              {t('vendor.categories_admin.new')}
            </WriteButton>
          }
        />
      }
    >
      <Table<VendorCategory>
        rowKey="id"
        loading={types.isPending}
        dataSource={types.data ?? []}
        pagination={false}
        data-testid="vendor-categories-table"
        columns={[
          {
            key: 'name',
            title: t('vendor.categories_admin.category'),
            render: (_, row) => (
              <ToneTag tone={categoryTone(row)}>{categoryName(t, locale, row)}</ToneTag>
            ),
          },
          {
            key: 'state',
            title: t('contract.types.state'),
            render: (_, row) =>
              row.is_active ? t('contract.types.active') : t('contract.types.retired'),
          },
          {
            key: 'actions',
            title: t('contract.items_actions'),
            render: (_, row) => (
              <Flex gap={8} wrap>
                <Button
                  size="small"
                  onClick={() => {
                    open(row);
                  }}
                  data-testid={`vendor-category-edit-${row.api_name}`}
                >
                  {t('actions.edit')}
                </Button>
                <Button
                  size="small"
                  onClick={() => {
                    change.mutate(
                      {
                        kind: 'update',
                        id: row.id,
                        version: row.version,
                        body: { is_active: !row.is_active },
                      },
                      { onError: reportError },
                    );
                  }}
                  data-testid={`vendor-category-active-${row.api_name}`}
                >
                  {row.is_active ? t('contract.types.retire') : t('contract.types.bring_back')}
                </Button>
                {!row.built_in && (
                  <Button
                    size="small"
                    danger
                    onClick={() => {
                      const shown = categoryName(t, locale, row);
                      modal.confirm({
                        title: t('vendor.categories_admin.remove_confirm', { name: shown }),
                        okText: t('contract.types.remove'),
                        okButtonProps: { danger: true },
                        cancelText: t('actions.cancel'),
                        onOk: () =>
                          change
                            .mutateAsync({ kind: 'delete', id: row.id, version: row.version })
                            .then(() => {
                              void message.success(
                                t('vendor.categories_admin.removed', { name: shown }),
                              );
                            }, reportError),
                      });
                    }}
                    data-testid={`vendor-category-remove-${row.api_name}`}
                  >
                    {t('contract.types.remove')}
                  </Button>
                )}
              </Flex>
            ),
          },
        ]}
      />
      {editing !== null && (
        <Modal
          open
          title={
            editing === 'new' ? t('vendor.categories_admin.new') : t('vendor.categories_admin.edit')
          }
          onCancel={close}
          okText={t('actions.save')}
          okButtonProps={{ loading: change.isPending }}
          onOk={() => {
            form.submit();
          }}
        >
          <Form<Draft>
            form={form}
            layout="vertical"
            onFinish={(draft) => {
              if (editing === 'new') {
                change.mutate(
                  {
                    kind: 'create',
                    body: {
                      api_name: draft.api_name.trim(),
                      names: names(draft),
                      colour: draft.colour,
                      position: 100, // after the built-ins, as the server's default
                    },
                    key,
                  },
                  done,
                );
                return;
              }
              change.mutate(
                {
                  kind: 'update',
                  id: editing.id,
                  version: editing.version,
                  // A built-in keeps its label: only its colour changes here.
                  body: builtIn
                    ? { colour: draft.colour }
                    : { names: names(draft), colour: draft.colour },
                },
                done,
              );
            }}
          >
            <Form.Item
              name="api_name"
              label={t('contract.types.code')}
              rules={[{ required: true, pattern: /^[a-z][a-z0-9_]{1,62}$/ }]}
            >
              {/* The code is the category's stable key: set once, never renamed. */}
              <Input disabled={editing !== 'new'} data-testid="vendor-category-code" />
            </Form.Item>
            {!builtIn && (
              <>
                <Form.Item
                  name="name_en"
                  label={t('contract.types.name_en')}
                  rules={[{ required: true }]}
                >
                  <Input count={lengthLimit(100)} data-testid="vendor-category-name-en" />
                </Form.Item>
                <Flex gap={12}>
                  <Form.Item name="name_ar" label={t('contract.types.name_ar')} style={{ flex: 1 }}>
                    <Input dir="rtl" count={lengthLimit(100)} />
                  </Form.Item>
                  <Form.Item name="name_ur" label={t('contract.types.name_ur')} style={{ flex: 1 }}>
                    <Input dir="rtl" count={lengthLimit(100)} />
                  </Form.Item>
                </Flex>
              </>
            )}
            <Form.Item name="colour" label={t('contract.types.colour')}>
              <Select<Colour>
                data-testid="vendor-category-colour"
                options={COLOURS.map((c) => ({
                  value: c,
                  // The colour as its own tag, with its name: never colour alone.
                  label: <ToneTag tone={colourTone(c)}>{t(`contract_type_colour.${c}`)}</ToneTag>,
                }))}
              />
            </Form.Item>
          </Form>
        </Modal>
      )}
    </ListPage>
  );
}

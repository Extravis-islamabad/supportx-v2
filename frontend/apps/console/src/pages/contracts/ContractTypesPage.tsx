import { useQueryClient } from '@tanstack/react-query';
import { App, Button, Flex, Form, Input, Modal, Select, Table } from 'antd';
import { useState } from 'react';

import {
  queryKeys,
  useContractTypes,
  useCreateContractType,
  useDeleteContractType,
  useUpdateContractType,
  type ContractType,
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

import { colourTone, typeName, typeTone } from './look';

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
 * Contract types (REQ-CON-002): admins keep them with a colour. A built-in keeps its label (its
 * names never change); any type can be recoloured or retired (off new contracts only); a tenant's
 * own type no contract uses can be removed (AC2, the server refuses otherwise). Live: another
 * admin's change arrives on the tenant broadcast.
 */
export function ContractTypesPage() {
  const t = useLabel();
  const { locale } = useAppearance();
  const { can } = useAccess();
  const { message, modal } = App.useApp();
  const allowed = can('contracts.configure');
  const types = useContractTypes(allowed);
  const create = useCreateContractType();
  const update = useUpdateContractType();
  const remove = useDeleteContractType();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<ContractType | 'new' | null>(null);
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [form] = Form.useForm<Draft>();
  usePageCrumbs([
    { label: t('nav.contracts'), path: '/assets/contracts' },
    { label: t('contract.types.title') },
  ]);
  useTenantChannel(
    (event) => {
      if (event.covered === true) return; // a refresh: `covers` refetched them
      if (event.type === 'procurement.contract_types_changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.contracts.types });
      }
    },
    { covers: [queryKeys.contracts.types] },
  );
  if (!allowed) return <NoAccess titleKey="contract.types.title" />;

  const open = (row: ContractType | 'new') => {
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
      void message.success(t('contract.types.saved'));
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
      testId="contract-types"
      header={
        <PageHeader
          title={t('contract.types.title')}
          extra={
            <WriteButton
              type="primary"
              onClick={() => {
                open('new');
              }}
              data-testid="contract-types-new"
            >
              {t('contract.types.new')}
            </WriteButton>
          }
        />
      }
    >
      <Table<ContractType>
        rowKey="id"
        loading={types.isPending}
        dataSource={types.data ?? []}
        pagination={false}
        data-testid="contract-types-table"
        columns={[
          {
            key: 'name',
            title: t('contract.field.type_id'),
            render: (_, row) => <ToneTag tone={typeTone(row)}>{typeName(t, locale, row)}</ToneTag>,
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
                  data-testid={`contract-type-edit-${row.api_name}`}
                >
                  {t('actions.edit')}
                </Button>
                <Button
                  size="small"
                  onClick={() => {
                    update.mutate(
                      { id: row.id, version: row.version, changes: { is_active: !row.is_active } },
                      { onError: reportError },
                    );
                  }}
                  data-testid={`contract-type-active-${row.api_name}`}
                >
                  {row.is_active ? t('contract.types.retire') : t('contract.types.bring_back')}
                </Button>
                {!row.built_in && (
                  <Button
                    size="small"
                    danger
                    onClick={() => {
                      const shown = typeName(t, locale, row);
                      modal.confirm({
                        title: t('contract.types.remove_confirm', { name: shown }),
                        okText: t('contract.types.remove'),
                        okButtonProps: { danger: true },
                        cancelText: t('actions.cancel'),
                        onOk: () =>
                          remove.mutateAsync({ id: row.id, version: row.version }).then(() => {
                            void message.success(t('contract.types.removed', { name: shown }));
                          }, reportError),
                      });
                    }}
                    data-testid={`contract-type-remove-${row.api_name}`}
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
          title={editing === 'new' ? t('contract.types.new') : t('contract.types.edit')}
          onCancel={close}
          okText={t('actions.save')}
          okButtonProps={{ loading: create.isPending || update.isPending }}
          onOk={() => {
            form.submit();
          }}
        >
          <Form<Draft>
            form={form}
            layout="vertical"
            onFinish={(draft) => {
              if (editing === 'new') {
                create.mutate(
                  {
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
              update.mutate(
                {
                  id: editing.id,
                  version: editing.version,
                  // A built-in keeps its label: only its colour changes here.
                  changes: builtIn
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
              {/* The code is the type's stable key: set once, never renamed. */}
              <Input disabled={editing !== 'new'} data-testid="contract-type-code" />
            </Form.Item>
            {!builtIn && (
              <>
                <Form.Item
                  name="name_en"
                  label={t('contract.types.name_en')}
                  rules={[{ required: true }]}
                >
                  <Input count={lengthLimit(200)} data-testid="contract-type-name-en" />
                </Form.Item>
                <Flex gap={12}>
                  <Form.Item name="name_ar" label={t('contract.types.name_ar')} style={{ flex: 1 }}>
                    <Input dir="rtl" count={lengthLimit(200)} />
                  </Form.Item>
                  <Form.Item name="name_ur" label={t('contract.types.name_ur')} style={{ flex: 1 }}>
                    <Input dir="rtl" count={lengthLimit(200)} />
                  </Form.Item>
                </Flex>
              </>
            )}
            <Form.Item name="colour" label={t('contract.types.colour')}>
              <Select<Colour>
                data-testid="contract-type-colour"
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

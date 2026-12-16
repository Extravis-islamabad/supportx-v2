import { App, Button, Flex, Form, Input, Modal, Switch, Table } from 'antd';
import { useState } from 'react';

import {
  ApiError,
  useCostCentres,
  useCreateCostCentre,
  useDeleteCostCentre,
  useKnownUser,
  useUpdateCostCentre,
  type CostCentre,
} from '@supportx/api-client';
import {
  ToneTag,
  WriteButton,
  lengthLimit,
  loadedEmpty,
  reportError,
  useAppearance,
  useLabel,
} from '@supportx/ui';

import { UserPicker } from '../incidents/pickers';
import { typedCode } from './look';

interface Draft {
  code: string;
  en: string;
  ar: string;
  ur: string;
  owner_id: string | null;
  is_active: boolean;
}

function draftOf(centre: CostCentre | undefined): Draft {
  return {
    code: centre?.code ?? '',
    en: centre?.names.en ?? '',
    ar: centre?.names.ar ?? '',
    ur: centre?.names.ur ?? '',
    owner_id: centre?.owner_id ?? null,
    is_active: centre?.is_active ?? true,
  };
}

/**
 * Admin › Organisation › Cost centres (WP-065 B7; D-231): each with its code, names and
 * financial owner; retired ones stay on their records and are off new ones. Removing one a
 * record uses is refused with the count (retire it instead).
 */
export function CostCentresTab() {
  const t = useLabel();
  const { locale } = useAppearance();
  const { message, modal } = App.useApp();
  const centres = useCostCentres(true);
  const remove = useDeleteCostCentre();
  const [editing, setEditing] = useState<CostCentre | 'new' | null>(null);
  return (
    <Flex vertical gap={12} data-testid="cost-centres">
      <Flex justify="end">
        <WriteButton
          type="primary"
          onClick={() => {
            setEditing('new');
          }}
          data-testid="cost-centres-new"
        >
          {t('cost_centre.action.new')}
        </WriteButton>
      </Flex>
      <div role="region" aria-label={t('organization.cost_centres')} tabIndex={0}>
        <Table<CostCentre>
          rowKey="id"
          pagination={false}
          data-testid="cost-centres-table"
          loading={centres.isPending}
          dataSource={centres.data ?? []}
          locale={{ emptyText: loadedEmpty(centres.isPending, t('cost_centre.empty')) }}
          columns={[
            {
              key: 'code',
              title: t('cost_centre.field.code'),
              render: (_, row) => <strong dir="auto">{typedCode(row)}</strong>,
            },
            {
              key: 'name',
              title: t('cost_centre.field.names'),
              render: (_, row) => <bdi>{row.names[locale] ?? row.names.en}</bdi>,
            },
            {
              key: 'owner',
              title: t('cost_centre.field.owner_id'),
              render: (_, row) => <OwnerName id={row.owner_id} />,
            },
            {
              key: 'active',
              title: t('cost_centre.field.is_active'),
              render: (_, row) =>
                row.is_active ? null : <ToneTag tone="default">{t('cost_centre.retired')}</ToneTag>,
            },
            {
              key: 'actions',
              width: 1,
              render: (_, row) => (
                <Flex gap={4}>
                  <Button
                    size="small"
                    onClick={() => {
                      setEditing(row);
                    }}
                    data-testid={`cost-centre-edit-${typedCode(row)}`}
                  >
                    {t('actions.edit')}
                  </Button>
                  <Button
                    size="small"
                    danger
                    onClick={() => {
                      modal.confirm({
                        title: t('cost_centre.delete_confirm', { code: typedCode(row) }),
                        okText: t('cost_centre.action.delete'),
                        okButtonProps: { danger: true },
                        cancelText: t('actions.cancel'),
                        onOk: () =>
                          remove
                            .mutateAsync({ id: row.id, version: row.version })
                            .then(() => {
                              void message.success(
                                t('cost_centre.deleted', { code: typedCode(row) }),
                              );
                            })
                            .catch(reportError),
                      });
                    }}
                    data-testid={`cost-centre-delete-${typedCode(row)}`}
                  >
                    {t('cost_centre.action.delete')}
                  </Button>
                </Flex>
              ),
            },
          ]}
        />
      </div>
      {editing !== null && (
        <CostCentreDialog
          centre={editing === 'new' ? undefined : editing}
          onClose={() => {
            setEditing(null);
          }}
        />
      )}
    </Flex>
  );
}

function OwnerName({ id }: { id: string | null }) {
  const found = useKnownUser(id);
  if (id === null) return null;
  return <bdi>{found.data?.display_name ?? ''}</bdi>;
}

function CostCentreDialog({ centre, onClose }: { centre?: CostCentre; onClose: () => void }) {
  const t = useLabel();
  const { message } = App.useApp();
  const [form] = Form.useForm<Draft>();
  const create = useCreateCostCentre();
  const update = useUpdateCostCentre();
  const [key] = useState(() => crypto.randomUUID());
  const save = (draft: Draft) => {
    const names = Object.fromEntries(
      (['en', 'ar', 'ur'] as const)
        .map((lang) => [lang, draft[lang].trim()] as const)
        .filter(([, v]) => v !== ''),
    );
    const sent =
      centre === undefined
        ? create.mutateAsync({
            key,
            body: { code: draft.code.trim(), names, owner_id: draft.owner_id },
          })
        : update.mutateAsync({
            id: centre.id,
            version: centre.version,
            changes: {
              code: draft.code.trim(),
              names,
              owner_id: draft.owner_id,
              is_active: draft.is_active,
            },
          });
    sent
      .then(() => {
        void message.success(t('cost_centre.saved'));
        onClose();
      })
      .catch((error: unknown) => {
        if (error instanceof ApiError && error.fieldErrors.length > 0) {
          form.setFields(
            error.fieldErrors.map((f) => ({
              name: f.field.replace(/^body\./, '').replace(/^names$/, 'en') as keyof Draft,
              errors: [t(f.message_key, f.params)],
            })),
          );
          return;
        }
        reportError(error);
      });
  };
  return (
    <Modal
      open
      title={t(centre === undefined ? 'cost_centre.action.new' : 'cost_centre.action.edit')}
      okText={t('actions.save')}
      cancelText={t('actions.cancel')}
      confirmLoading={create.isPending || update.isPending}
      onOk={() => {
        form.submit();
      }}
      onCancel={onClose}
      destroyOnHidden
      data-testid="cost-centre-dialog"
      okButtonProps={{ 'data-testid': 'cost-centre-save' }}
    >
      <Form<Draft> form={form} layout="vertical" initialValues={draftOf(centre)} onFinish={save}>
        <Form.Item
          name="code"
          label={t('cost_centre.field.code')}
          rules={[{ required: true, whitespace: true }]}
        >
          <Input count={lengthLimit(60)} dir="auto" data-testid="cost-centre-code" />
        </Form.Item>
        <Form.Item
          name="en"
          label={t('cost_centre.name_in', { language: t('locale.en') })}
          rules={[{ required: true, whitespace: true }]}
        >
          <Input count={lengthLimit(200)} data-testid="cost-centre-name-en" />
        </Form.Item>
        <Form.Item name="ar" label={t('cost_centre.name_in', { language: t('locale.ar') })}>
          <Input count={lengthLimit(200)} dir="rtl" />
        </Form.Item>
        <Form.Item name="ur" label={t('cost_centre.name_in', { language: t('locale.ur') })}>
          <Input count={lengthLimit(200)} dir="rtl" />
        </Form.Item>
        <Form.Item
          name="owner_id"
          label={t('cost_centre.field.owner_id')}
          extra={t('cost_centre.owner_help')}
        >
          <UserPicker
            value={null}
            onChange={() => undefined}
            ariaLabel={t('cost_centre.field.owner_id')}
            testId="cost-centre-owner"
          />
        </Form.Item>
        {centre !== undefined && (
          <Form.Item
            name="is_active"
            label={t('cost_centre.field.is_active')}
            valuePropName="checked"
          >
            <Switch data-testid="cost-centre-active" />
          </Form.Item>
        )}
      </Form>
    </Modal>
  );
}

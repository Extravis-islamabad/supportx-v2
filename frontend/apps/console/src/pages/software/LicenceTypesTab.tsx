import { Alert, Button, Checkbox, Flex, Form, Input, Modal, Popconfirm, Select, Table } from 'antd';
import { useState } from 'react';

import {
  useSoftwareLicenceChange,
  useSoftwareLicenceTypes,
  type SoftwareLicenceType,
} from '@supportx/api-client';
import { CellText, ToneTag, WriteButton, lengthLimit, useAccess, useLabel } from '@supportx/ui';

import { problemText } from '../assets/problemText';

// BID-046: the tenant's licence types beside the 11 built-in ones (REQ-SAM-009). Reading needs
// software.view; adding, changing and removing an own type needs software.configure. Built-in
// types are read-only (the server refuses them too), and a type in use can't be removed (the
// server's refusal, in words). Live with the rest of the catalogue (assets.software_changed).

const TRACKED_BY = ['computer', 'user', 'user_or_device'] as const;
const ALLOWANCES = ['single', 'volume', 'unlimited', 'oem', 'per_user', 'concurrent'] as const;
type TrackedBy = (typeof TRACKED_BY)[number];
type Allowance = (typeof ALLOWANCES)[number];

interface TypeDraft {
  key: string;
  row: SoftwareLicenceType | null;
  name: string;
  tracked_by: TrackedBy;
  allowance: Allowance;
  perpetual: boolean;
  free: boolean;
  options: string[];
}

function draftOf(row: SoftwareLicenceType | null): TypeDraft {
  return {
    key: crypto.randomUUID(),
    row,
    name: row?.name ?? '',
    tracked_by: row?.tracked_by ?? 'computer',
    allowance: row?.allowance ?? 'volume',
    perpetual: row?.perpetual ?? true,
    free: row?.free ?? false,
    options: [...(row?.options ?? [])],
  };
}

export function LicenceTypesTab() {
  const t = useLabel();
  const access = useAccess();
  const types = useSoftwareLicenceTypes();
  const change = useSoftwareLicenceChange();
  const canConfigure = access.can('software.configure');
  const [editing, setEditing] = useState<TypeDraft>();
  const [problem, setProblem] = useState<string | null>(null);
  const nameOf = (row: SoftwareLicenceType) =>
    row.system && row.code !== null ? t(`software_licence_type.${row.code}`) : (row.name ?? '');
  const failed = (error: unknown) => {
    setProblem(problemText(t, error) ?? t('software.licence_types.failed'));
  };
  const save = () => {
    if (editing === undefined) return;
    setProblem(null);
    const body = {
      name: editing.name.trim(),
      tracked_by: editing.tracked_by,
      allowance: editing.allowance,
      perpetual: editing.perpetual,
      free: editing.free,
      options: editing.options.map((o) => o.trim()).filter((o) => o !== ''),
    };
    const done = {
      onSuccess: () => {
        setEditing(undefined);
      },
      onError: failed,
    };
    if (editing.row === null) {
      change.mutate({ kind: 'create_type', key: editing.key, body }, done);
    } else {
      change.mutate(
        { kind: 'update_type', id: editing.row.id, version: editing.row.version, body },
        done,
      );
    }
  };
  return (
    <>
      {!canConfigure && (
        <Alert
          type="info"
          showIcon
          message={t('software.licence_types.read_only')}
          style={{ marginBottom: 12 }}
        />
      )}
      {problem !== null && editing === undefined && (
        <Alert
          type="error"
          showIcon
          message={problem}
          style={{ marginBottom: 12 }}
          data-testid="licence-types-problem"
        />
      )}
      {canConfigure && (
        <Flex justify="end" style={{ marginBottom: 12 }}>
          <WriteButton
            type="primary"
            onClick={() => {
              setProblem(null);
              setEditing(draftOf(null));
            }}
            data-testid="licence-type-add"
          >
            {t('software.licence_types.add')}
          </WriteButton>
        </Flex>
      )}
      <Table<SoftwareLicenceType>
        size="small"
        rowKey="id"
        pagination={false}
        loading={types.isLoading}
        dataSource={types.data ?? []}
        scroll={{ x: 'max-content' }}
        data-testid="licence-types"
        columns={[
          {
            key: 'name',
            title: t('software.field.name'),
            render: (_: unknown, row: SoftwareLicenceType) => (
              <Flex gap={8} align="center">
                <CellText>{nameOf(row)}</CellText>
                {row.system && <ToneTag tone="default">{t('software.built_in')}</ToneTag>}
              </Flex>
            ),
          },
          {
            key: 'tracked',
            title: t('software.licence_types.tracked_by'),
            render: (_: unknown, row: SoftwareLicenceType) =>
              t(`software_licence_tracked_by.${row.tracked_by}`),
          },
          {
            key: 'allowance',
            title: t('software.licence_types.allowance'),
            render: (_: unknown, row: SoftwareLicenceType) =>
              t(`software_licence_allowance.${row.allowance}`),
          },
          {
            key: 'terms',
            title: t('software.licence_types.terms'),
            render: (_: unknown, row: SoftwareLicenceType) => (
              <Flex gap={4} wrap>
                {row.perpetual && (
                  <ToneTag tone="default">{t('software.licence_types.perpetual')}</ToneTag>
                )}
                {row.free && <ToneTag tone="default">{t('software.licence_types.free')}</ToneTag>}
              </Flex>
            ),
          },
          {
            key: 'actions',
            title: <span className="sr-only">{t('assets.admin.actions')}</span>,
            render: (_: unknown, row: SoftwareLicenceType) =>
              canConfigure &&
              !row.system && (
                <Flex justify="end" gap={4}>
                  <Button
                    type="link"
                    onClick={() => {
                      setProblem(null);
                      setEditing(draftOf(row));
                    }}
                    data-testid={`licence-type-edit-${row.id}`}
                  >
                    {t('actions.edit')}
                  </Button>
                  <Popconfirm
                    title={t('assets.admin.delete_confirm', { name: nameOf(row) })}
                    okText={t('actions.delete')}
                    cancelText={t('actions.cancel')}
                    onConfirm={() => {
                      setProblem(null);
                      change.mutate(
                        { kind: 'delete_type', id: row.id, version: row.version },
                        { onError: failed },
                      );
                    }}
                  >
                    <Button type="link" danger data-testid={`licence-type-delete-${row.id}`}>
                      {t('actions.delete')}
                    </Button>
                  </Popconfirm>
                </Flex>
              ),
          },
        ]}
      />
      <Modal
        open={editing !== undefined}
        title={
          editing?.row == null
            ? t('software.licence_types.add')
            : t('software.licence_types.edit', { name: editing.row.name ?? '' })
        }
        okText={t('actions.save')}
        cancelText={t('actions.cancel')}
        okButtonProps={{ disabled: editing === undefined || editing.name.trim() === '' }}
        confirmLoading={change.isPending}
        onCancel={() => {
          setEditing(undefined);
          setProblem(null);
        }}
        onOk={save}
        destroyOnHidden
        data-testid="licence-type-dialog"
      >
        {editing !== undefined && (
          <Form layout="vertical" component="div">
            {problem !== null && (
              <Alert type="error" showIcon message={problem} style={{ marginBottom: 12 }} />
            )}
            <Form.Item label={t('software.field.name')} htmlFor="licence-type-name" required>
              <Input
                id="licence-type-name"
                dir="auto"
                count={lengthLimit(200)}
                value={editing.name}
                onChange={(event) => {
                  setEditing({ ...editing, name: event.target.value });
                }}
                data-testid="licence-type-name"
              />
            </Form.Item>
            <Flex gap={12} wrap>
              <Form.Item
                label={t('software.licence_types.tracked_by')}
                htmlFor="licence-type-tracked"
                style={{ flex: '1 1 200px' }}
              >
                <Select<TrackedBy>
                  id="licence-type-tracked"
                  value={editing.tracked_by}
                  onChange={(tracked_by) => {
                    setEditing({ ...editing, tracked_by });
                  }}
                  options={TRACKED_BY.map((v) => ({
                    value: v,
                    label: t(`software_licence_tracked_by.${v}`),
                  }))}
                  aria-label={t('software.licence_types.tracked_by')}
                />
              </Form.Item>
              <Form.Item
                label={t('software.licence_types.allowance')}
                htmlFor="licence-type-allowance"
                style={{ flex: '1 1 200px' }}
              >
                <Select<Allowance>
                  id="licence-type-allowance"
                  value={editing.allowance}
                  onChange={(allowance) => {
                    setEditing({ ...editing, allowance });
                  }}
                  options={ALLOWANCES.map((v) => ({
                    value: v,
                    label: t(`software_licence_allowance.${v}`),
                  }))}
                  aria-label={t('software.licence_types.allowance')}
                />
              </Form.Item>
            </Flex>
            <Flex gap={16} wrap style={{ marginBottom: 16 }}>
              <Checkbox
                checked={editing.perpetual}
                onChange={(event) => {
                  setEditing({ ...editing, perpetual: event.target.checked });
                }}
              >
                {t('software.licence_types.perpetual')}
              </Checkbox>
              <Checkbox
                checked={editing.free}
                onChange={(event) => {
                  setEditing({ ...editing, free: event.target.checked });
                }}
              >
                {t('software.licence_types.free')}
              </Checkbox>
            </Flex>
            <Form.Item
              label={t('software.licence_types.options')}
              extra={t('software.licence_types.options_help')}
              htmlFor="licence-type-options"
            >
              <Select<string[]>
                id="licence-type-options"
                mode="tags"
                value={editing.options}
                onChange={(options) => {
                  setEditing({ ...editing, options });
                }}
                open={false}
                aria-label={t('software.licence_types.options')}
              />
            </Form.Item>
          </Form>
        )}
      </Modal>
    </>
  );
}

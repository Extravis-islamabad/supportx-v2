import { Alert, Button, Card, Checkbox, Flex, Form, Input, Modal, Popconfirm, Table } from 'antd';
import { useState } from 'react';

import {
  ApiError,
  useVendorContactChange,
  useVendorContacts,
  type VendorContact,
} from '@supportx/api-client';
import { EmptyText, lengthLimit, reportError, ToneTag, useLabel, WriteButton } from '@supportx/ui';

// Item 34 (VMQA-84 S1): a vendor's contacts, several, one primary. Contacts are people: a
// support session gets e-mail and phone withheld (`masked`), shown as "Hidden", never a blank.
// Erasing one (Haider Q4) blanks its personal data for good, after a confirm; the client asks
// for a recent sign-in when the server wants one.

const TEXT = [
  ['name', 120],
  ['job_title', 120],
  ['email', 254],
  ['phone', 120],
  ['notes', 2000],
] as const;
type Field = (typeof TEXT)[number][0];
type Draft = Record<Field, string> & { is_primary: boolean };

interface Editing {
  contact: VendorContact | null;
  draft: Draft;
  key: string;
}

const draftOf = (contact: VendorContact | null): Draft => ({
  name: contact?.name ?? '',
  job_title: contact?.job_title ?? '',
  email: contact?.email ?? '',
  phone: contact?.phone ?? '',
  notes: contact?.notes ?? '',
  is_primary: contact?.is_primary ?? false,
});

/** A contact's field, or "Hidden" when this reader may not see it (D-180). */
function Shown({ contact, field }: { contact: VendorContact; field: Field }) {
  const t = useLabel();
  if (contact.masked.includes(field)) {
    return <span data-testid={`vendor-contact-hidden-${field}`}>{t('vendor.contact.hidden')}</span>;
  }
  const value = contact[field];
  if (value === null || value === '') return null;
  const ltr = field === 'email' || field === 'phone';
  return <bdi dir={ltr ? 'ltr' : 'auto'}>{value}</bdi>;
}

export function VendorContacts({ vendorId, canManage }: { vendorId: string; canManage: boolean }) {
  const t = useLabel();
  const contacts = useVendorContacts(vendorId);
  const change = useVendorContactChange(vendorId);
  const [editing, setEditing] = useState<Editing>();
  const [problem, setProblem] = useState<string | null>(null);
  const failed = (error: unknown) => {
    if (error instanceof ApiError && error.problem !== null) {
      setProblem(t(error.messageKey, error.params));
      return;
    }
    reportError(error);
  };
  const open = (contact: VendorContact | null) => {
    setProblem(null);
    setEditing({ contact, draft: draftOf(contact), key: crypto.randomUUID() });
  };
  const save = () => {
    if (editing === undefined) return;
    const blank = (v: string) => (v.trim() === '' ? null : v.trim());
    const close = () => {
      setEditing(undefined);
    };
    if (editing.contact === null) {
      const body: Record<string, unknown> = { is_primary: editing.draft.is_primary };
      for (const [field] of TEXT) {
        const value = blank(editing.draft[field]);
        if (value !== null) body[field] = value;
      }
      change.mutate(
        { kind: 'add', key: editing.key, body: body as never },
        { onSuccess: close, onError: failed },
      );
      return;
    }
    const before = draftOf(editing.contact);
    const body: Record<string, unknown> = {};
    for (const [field] of TEXT) {
      if (editing.draft[field] !== before[field]) body[field] = blank(editing.draft[field]);
    }
    if (editing.draft.is_primary && !before.is_primary) body.is_primary = true;
    change.mutate(
      {
        kind: 'update',
        id: editing.contact.id,
        version: editing.contact.version,
        body: body,
      },
      { onSuccess: close, onError: failed },
    );
  };
  const rows = contacts.data ?? [];
  return (
    <Card
      size="small"
      title={t('vendor.contacts')}
      data-testid="vendor-contacts"
      extra={
        canManage && (
          <WriteButton
            size="small"
            onClick={() => {
              open(null);
            }}
            data-testid="vendor-contact-add"
          >
            {t('vendor.contact.add')}
          </WriteButton>
        )
      }
    >
      {problem !== null && (
        <Alert
          type="warning"
          showIcon
          role="alert"
          closable
          onClose={() => {
            setProblem(null);
          }}
          message={problem}
          style={{ marginBottom: 8 }}
          data-testid="vendor-contact-problem"
        />
      )}
      <Table<VendorContact>
        rowKey="id"
        size="small"
        pagination={false}
        loading={contacts.isPending}
        dataSource={rows}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: <EmptyText>{t('vendor.contact.none')}</EmptyText> }}
        columns={[
          {
            key: 'name',
            title: t('vendor.contact.name'),
            render: (_, row) =>
              row.erased ? (
                <ToneTag tone="default" testId={`vendor-contact-erased-${row.id}`}>
                  {t('vendor.contact.erased')}
                </ToneTag>
              ) : (
                <Flex gap={6} align="center" wrap>
                  <Shown contact={row} field="name" />
                  {row.is_primary && (
                    <ToneTag tone="info" testId={`vendor-contact-primary-${row.id}`}>
                      {t('vendor.contact.primary')}
                    </ToneTag>
                  )}
                </Flex>
              ),
          },
          {
            key: 'job_title',
            title: t('vendor.contact.job_title'),
            render: (_, row) => <Shown contact={row} field="job_title" />,
          },
          {
            key: 'email',
            title: t('assets.record.email'),
            render: (_, row) => <Shown contact={row} field="email" />,
          },
          {
            key: 'phone',
            title: t('assets.record.phone'),
            render: (_, row) => <Shown contact={row} field="phone" />,
          },
          ...(canManage
            ? [
                {
                  key: 'actions',
                  title: <span className="sr-only">{t('assets.admin.actions')}</span>,
                  render: (_: unknown, row: VendorContact) => (
                    <Flex gap={4} justify="end" wrap>
                      {!row.erased && (
                        <Button
                          type="link"
                          size="small"
                          onClick={() => {
                            open(row);
                          }}
                          data-testid={`vendor-contact-edit-${row.id}`}
                        >
                          {t('actions.edit')}
                        </Button>
                      )}
                      <Popconfirm
                        title={t('vendor.contact.remove_confirm')}
                        okText={t('vendor.contact.remove')}
                        cancelText={t('actions.cancel')}
                        onConfirm={() => {
                          setProblem(null);
                          change.mutate(
                            { kind: 'remove', id: row.id, version: row.version },
                            { onError: failed },
                          );
                        }}
                      >
                        <Button type="link" size="small" danger>
                          {t('vendor.contact.remove')}
                        </Button>
                      </Popconfirm>
                      {!row.erased && (
                        <Popconfirm
                          title={t('vendor.contact.erase_confirm')}
                          okText={t('vendor.contact.erase')}
                          okButtonProps={{ danger: true }}
                          cancelText={t('actions.cancel')}
                          onConfirm={() => {
                            setProblem(null);
                            change.mutate(
                              { kind: 'erase', id: row.id, version: row.version },
                              { onError: failed },
                            );
                          }}
                        >
                          <Button
                            type="link"
                            size="small"
                            danger
                            data-testid={`vendor-contact-erase-${row.id}`}
                          >
                            {t('vendor.contact.erase')}
                          </Button>
                        </Popconfirm>
                      )}
                    </Flex>
                  ),
                },
              ]
            : []),
        ]}
      />
      <Modal
        open={editing !== undefined}
        title={t(editing?.contact === null ? 'vendor.contact.add' : 'vendor.contact.edit')}
        okText={t('actions.save')}
        cancelText={t('actions.cancel')}
        onOk={save}
        onCancel={() => {
          setEditing(undefined);
        }}
        confirmLoading={change.isPending}
        destroyOnHidden
        data-testid="vendor-contact-dialog"
      >
        {editing !== undefined && (
          <Form layout="vertical" component="div">
            <Alert
              type="info"
              showIcon
              message={t('vendor.contact.needs_one')}
              style={{ marginBottom: 12 }}
            />
            {TEXT.map(([field, max]) => (
              <Form.Item
                key={field}
                label={t(`vendor.contact.${field}`)}
                htmlFor={`vendor-contact-${field}`}
              >
                {field === 'notes' ? (
                  <Input.TextArea
                    id={`vendor-contact-${field}`}
                    dir="auto"
                    rows={2}
                    count={lengthLimit(max)}
                    value={editing.draft[field]}
                    onChange={(event) => {
                      setEditing({
                        ...editing,
                        draft: { ...editing.draft, [field]: event.target.value },
                      });
                    }}
                  />
                ) : (
                  <Input
                    id={`vendor-contact-${field}`}
                    dir={field === 'email' || field === 'phone' ? 'ltr' : 'auto'}
                    count={lengthLimit(max)}
                    value={editing.draft[field]}
                    onChange={(event) => {
                      setEditing({
                        ...editing,
                        draft: { ...editing.draft, [field]: event.target.value },
                      });
                    }}
                    data-testid={`vendor-contact-${field}`}
                  />
                )}
              </Form.Item>
            ))}
            {!(editing.contact?.is_primary ?? false) && (
              <Checkbox
                checked={editing.draft.is_primary}
                onChange={(event) => {
                  setEditing({
                    ...editing,
                    draft: { ...editing.draft, is_primary: event.target.checked },
                  });
                }}
                data-testid="vendor-contact-primary"
              >
                {t('vendor.contact.make_primary')}
              </Checkbox>
            )}
          </Form>
        )}
      </Modal>
    </Card>
  );
}

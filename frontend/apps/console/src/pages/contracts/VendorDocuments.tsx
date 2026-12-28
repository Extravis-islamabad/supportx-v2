import { useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Button,
  Card,
  DatePicker,
  Flex,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
} from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useState } from 'react';

import {
  ApiError,
  queryKeys,
  useRecordFiles,
  useVendorDocumentChange,
  useVendorDocuments,
  type VendorDocument,
  type VendorDocumentType,
} from '@supportx/api-client';
import { useRecordChannel } from '@supportx/realtime';
import {
  Attachments,
  EmptyText,
  lengthLimit,
  reportError,
  ToneTag,
  useAccess,
  useDateTime,
  useLabel,
  WriteButton,
} from '@supportx/ui';

import { DOCUMENT_TYPES, expiryState } from './vendorLook';

// Item 34 S2 (VMQA-84; Haider Q2): a vendor's documents, each with a type, a reference, issue
// and expiry dates, and its files through the shared files service (scanned like every upload,
// previews and downloads only once clean). Reminders go to the vendor manager 30 and 7 days
// before the expiry date. The expiry reads in words with its tone, never colour alone.

interface Draft {
  document_type: VendorDocumentType;
  reference: string;
  issued_on: Dayjs | null;
  expires_on: Dayjs | null;
  notes: string;
}
interface Editing {
  document: VendorDocument | null;
  draft: Draft;
  key: string;
}

const draftOf = (doc: VendorDocument | null): Draft => ({
  document_type: doc?.document_type ?? 'trade_licence',
  reference: doc?.reference ?? '',
  issued_on: doc?.issued_on ? dayjs(doc.issued_on) : null,
  expires_on: doc?.expires_on ? dayjs(doc.expires_on) : null,
  notes: doc?.notes ?? '',
});
const day = (value: Dayjs | null) => (value === null ? null : value.format('YYYY-MM-DD'));

export function VendorDocuments({ vendorId }: { vendorId: string }) {
  const t = useLabel();
  const dates = useDateTime();
  const { can } = useAccess();
  const manage = can('vendors.manage');
  const queryClient = useQueryClient();
  const documents = useVendorDocuments(vendorId);
  const files = useRecordFiles('vendor', vendorId);
  const change = useVendorDocumentChange(vendorId);
  const [editing, setEditing] = useState<Editing>();
  const [problem, setProblem] = useState<string | null>(null);
  const filesKey = queryKeys.files.record('vendor', vendorId);
  const refreshFiles = () => {
    void queryClient.invalidateQueries({ queryKey: filesKey });
  };
  // A scan finishing says `files.changed` on the vendor's own channel.
  useRecordChannel(
    'vendor',
    vendorId,
    (event) => {
      if (event.covered === true) return;
      if (event.type === 'files.changed') refreshFiles();
    },
    { covers: [filesKey] },
  );
  const failed = (error: unknown) => {
    if (error instanceof ApiError && error.problem !== null) {
      setProblem(t(error.messageKey, error.params));
      return;
    }
    reportError(error);
  };
  const save = () => {
    if (editing === undefined) return;
    const d = editing.draft;
    const values = {
      document_type: d.document_type,
      reference: d.reference.trim() === '' ? null : d.reference.trim(),
      issued_on: day(d.issued_on),
      expires_on: day(d.expires_on),
      notes: d.notes.trim() === '' ? null : d.notes.trim(),
    };
    const close = () => {
      setEditing(undefined);
    };
    if (editing.document === null) {
      change.mutate(
        { kind: 'add', key: editing.key, body: values },
        { onSuccess: close, onError: failed },
      );
      return;
    }
    const before = editing.document;
    const body: Record<string, unknown> = {};
    if (values.document_type !== before.document_type) body.document_type = values.document_type;
    if (values.reference !== before.reference) body.reference = values.reference;
    if (values.issued_on !== before.issued_on) body.issued_on = values.issued_on;
    if (values.expires_on !== before.expires_on) body.expires_on = values.expires_on;
    if (values.notes !== before.notes) body.notes = values.notes;
    change.mutate(
      { kind: 'update', id: before.id, version: before.version, body },
      { onSuccess: close, onError: failed },
    );
  };
  const rows = documents.data ?? [];
  return (
    <Card
      size="small"
      title={t('vendor.documents')}
      data-testid="vendor-documents"
      extra={
        manage && (
          <WriteButton
            size="small"
            onClick={() => {
              setProblem(null);
              setEditing({ document: null, draft: draftOf(null), key: crypto.randomUUID() });
            }}
            data-testid="vendor-document-add"
          >
            {t('vendor.document.add')}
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
          data-testid="vendor-document-problem"
        />
      )}
      {rows.length === 0 && !documents.isPending && (
        <EmptyText>{t('vendor.document.none')}</EmptyText>
      )}
      <Flex vertical gap={12}>
        {rows.map((doc) => {
          const state = expiryState(doc.expires_on);
          const own = (files.data ?? []).filter(
            (f) => f.owner_type === 'vendor_document' && f.owner_id === doc.id && !f.inline,
          );
          return (
            <Flex
              key={doc.id}
              vertical
              gap={4}
              data-testid={`vendor-document-${doc.id}`}
              style={{
                borderBlockEnd: '1px solid var(--ant-color-split, #f0f0f0)',
                paddingBlockEnd: 8,
              }}
            >
              <Flex gap={8} align="center" wrap justify="space-between">
                <Flex gap={8} align="center" wrap>
                  <strong>{t(`vendor_document_type.${doc.document_type}`)}</strong>
                  {doc.reference !== null && <bdi dir="auto">{doc.reference}</bdi>}
                  {state !== null && doc.expires_on !== null && (
                    <ToneTag tone={state.tone} testId={`vendor-document-expiry-${doc.id}`}>
                      {t(`vendor.document.${state.key}`, {
                        date: dates.formatDay(doc.expires_on),
                      })}
                    </ToneTag>
                  )}
                </Flex>
                {manage && (
                  <Flex gap={4}>
                    <Button
                      type="link"
                      size="small"
                      onClick={() => {
                        setProblem(null);
                        setEditing({
                          document: doc,
                          draft: draftOf(doc),
                          key: crypto.randomUUID(),
                        });
                      }}
                      data-testid={`vendor-document-edit-${doc.id}`}
                    >
                      {t('actions.edit')}
                    </Button>
                    <Popconfirm
                      title={t('vendor.document.remove_confirm')}
                      okText={t('vendor.contact.remove')}
                      cancelText={t('actions.cancel')}
                      onConfirm={() => {
                        setProblem(null);
                        change.mutate(
                          { kind: 'remove', id: doc.id, version: doc.version },
                          { onError: failed },
                        );
                      }}
                    >
                      <Button type="link" size="small" danger>
                        {t('vendor.contact.remove')}
                      </Button>
                    </Popconfirm>
                  </Flex>
                )}
              </Flex>
              {doc.issued_on !== null && (
                <span>{t('vendor.document.issued', { date: dates.formatDay(doc.issued_on) })}</span>
              )}
              <Attachments
                files={own}
                target={manage ? { ownerType: 'vendor_document', ownerId: doc.id } : null}
                onStored={refreshFiles}
                onRemoved={refreshFiles}
                canRemove={manage}
                canRescan={can('files.manage')}
                testId={`vendor-document-files-${doc.id}`}
              />
            </Flex>
          );
        })}
      </Flex>
      <Modal
        open={editing !== undefined}
        title={t(editing?.document === null ? 'vendor.document.add' : 'vendor.document.edit')}
        okText={t('actions.save')}
        cancelText={t('actions.cancel')}
        onOk={save}
        onCancel={() => {
          setEditing(undefined);
        }}
        confirmLoading={change.isPending}
        destroyOnHidden
        data-testid="vendor-document-dialog"
      >
        {editing !== undefined && (
          <Form layout="vertical" component="div">
            <Form.Item label={t('vendor.document.type')} htmlFor="vendor-document-type" required>
              <Select<VendorDocumentType>
                id="vendor-document-type"
                value={editing.draft.document_type}
                onChange={(value) => {
                  setEditing({ ...editing, draft: { ...editing.draft, document_type: value } });
                }}
                options={DOCUMENT_TYPES.map((type) => ({
                  value: type,
                  label: t(`vendor_document_type.${type}`),
                }))}
                data-testid="vendor-document-type"
              />
            </Form.Item>
            <Form.Item label={t('vendor.document.reference')} htmlFor="vendor-document-reference">
              <Input
                id="vendor-document-reference"
                dir="auto"
                count={lengthLimit(120)}
                value={editing.draft.reference}
                onChange={(event) => {
                  setEditing({
                    ...editing,
                    draft: { ...editing.draft, reference: event.target.value },
                  });
                }}
                data-testid="vendor-document-reference"
              />
            </Form.Item>
            <Flex gap={12} wrap>
              <Form.Item
                label={t('vendor.document.issued_on')}
                htmlFor="vendor-document-issued"
                style={{ flex: 1, minWidth: 160 }}
              >
                <DatePicker
                  id="vendor-document-issued"
                  style={{ width: '100%' }}
                  value={editing.draft.issued_on}
                  onChange={(value) => {
                    setEditing({ ...editing, draft: { ...editing.draft, issued_on: value } });
                  }}
                />
              </Form.Item>
              <Form.Item
                label={t('vendor.document.expires_on')}
                htmlFor="vendor-document-expires"
                extra={t('vendor.document.expires_help')}
                style={{ flex: 1, minWidth: 160 }}
              >
                <DatePicker
                  id="vendor-document-expires"
                  style={{ width: '100%' }}
                  value={editing.draft.expires_on}
                  onChange={(value) => {
                    setEditing({ ...editing, draft: { ...editing.draft, expires_on: value } });
                  }}
                  data-testid="vendor-document-expires"
                />
              </Form.Item>
            </Flex>
            <Form.Item label={t('vendor.contact.notes')} htmlFor="vendor-document-notes">
              <Input.TextArea
                id="vendor-document-notes"
                dir="auto"
                rows={2}
                count={lengthLimit(2000)}
                value={editing.draft.notes}
                onChange={(event) => {
                  setEditing({
                    ...editing,
                    draft: { ...editing.draft, notes: event.target.value },
                  });
                }}
              />
            </Form.Item>
          </Form>
        )}
      </Modal>
    </Card>
  );
}

import { Alert, App, Button, Card, Flex, Table, Typography, Upload } from 'antd';
import { UploadOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import {
  ApiError,
  trustedCertificateKeys,
  useAddTrustedCertificate,
  useRemoveTrustedCertificate,
  useTrustedCertificates,
  type TrustedCertificate,
} from '@supportx/api-client';
import { useTenantChannel } from '@supportx/realtime';
import { EmptyText, markHandled, reportError, ToneTag, useDateTime, useLabel } from '@supportx/ui';

// D-250 (Haider 12-25): the installation's trusted CA certificates, the organisation's own, which
// every outbound connection trusts beside the public CAs. Installation admins only: anyone else
// sees why (the server's code), never the list. Another admin's change arrives live
// (integrations.trusted_certificates_changed).

const MAX_FILE = 64 * 1024; // the server's limit too (rules.MAX_UPLOAD_BYTES)

/** The file's bytes, base64 (PEM or DER both travel as bytes). */
async function base64Of(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}

export function TrustedCertificatesCard() {
  const t = useLabel();
  const { modal, message } = App.useApp();
  const { format } = useDateTime();
  const queryClient = useQueryClient();
  const list = useTrustedCertificates();
  const add = useAddTrustedCertificate();
  const remove = useRemoveTrustedCertificate();
  const [refused, setRefused] = useState<string | null>(null);
  useTenantChannel(
    (event) => {
      if (event.type === 'integrations.trusted_certificates_changed') {
        void queryClient.invalidateQueries({ queryKey: trustedCertificateKeys.all });
      }
    },
    { covers: [trustedCertificateKeys.all] },
  );

  const upload = async (file: File) => {
    setRefused(null);
    if (file.size > MAX_FILE) {
      setRefused(t('errors.field.trusted_certificate_too_large'));
      return;
    }
    add.mutate(
      { certificate: await base64Of(file), key: crypto.randomUUID() },
      {
        onSuccess: (answer) => {
          void message.success(t('trusted_certificates.added', { count: answer.added.length }));
        },
        onError: (error) => {
          const field = error instanceof ApiError ? error.fieldErrors[0] : undefined;
          if (field !== undefined) {
            markHandled(error);
            setRefused(t(field.message_key, field.params ?? {}));
            return;
          }
          reportError(error);
        },
      },
    );
  };

  // Not an installation admin, or only the operator manages this installation's list.
  if (list.error instanceof ApiError && list.error.status === 403) {
    return (
      <Card title={t('trusted_certificates.title')} data-testid="trusted-certificates-card">
        <Alert
          type="info"
          showIcon
          message={t(`errors.${list.error.code}`)}
          data-testid="trusted-certificates-refused"
        />
      </Card>
    );
  }
  const rows = list.data?.certificates ?? [];
  const full = list.data !== undefined && rows.length >= list.data.limit;

  return (
    <Card title={t('trusted_certificates.title')} data-testid="trusted-certificates-card">
      <Flex vertical gap={12}>
        <Typography.Paragraph type="secondary" style={{ margin: 0, maxWidth: 720 }}>
          {t('trusted_certificates.intro')}
        </Typography.Paragraph>
        <Alert
          type="warning"
          showIcon
          message={t('trusted_certificates.sign_in_note')}
          data-testid="trusted-certificates-sign-in-note"
        />
        <Flex gap={8} wrap align="center">
          <Upload
            accept=".pem,.crt,.cer,.der"
            showUploadList={false}
            maxCount={1}
            beforeUpload={(file) => {
              void upload(file);
              return false; // the file goes in the API call, never Upload's own request
            }}
          >
            <Button
              type="primary"
              icon={<UploadOutlined />}
              loading={add.isPending}
              disabled={full}
              data-testid="trusted-certificates-upload"
            >
              {t('trusted_certificates.upload')}
            </Button>
          </Upload>
          <Typography.Text type="secondary">
            {t('trusted_certificates.upload_hint', { limit: list.data?.limit ?? 20 })}
          </Typography.Text>
        </Flex>
        {refused !== null && (
          <Alert
            type="error"
            showIcon
            message={refused}
            closable
            onClose={() => {
              setRefused(null);
            }}
            data-testid="trusted-certificates-error"
          />
        )}
        <Table<TrustedCertificate>
          rowKey="id"
          size="small"
          loading={list.isLoading}
          dataSource={rows}
          pagination={false}
          scroll={{ x: true }}
          locale={{ emptyText: <EmptyText>{t('trusted_certificates.none')}</EmptyText> }}
          data-testid="trusted-certificates-list"
          columns={[
            {
              key: 'subject',
              title: t('trusted_certificates.column.subject'),
              render: (_, row) => (
                <Flex vertical>
                  <span dir="ltr">{row.subject}</span>
                  {row.issuer !== row.subject && (
                    <Typography.Text type="secondary" dir="ltr">
                      {t('trusted_certificates.issued_by', { issuer: row.issuer })}
                    </Typography.Text>
                  )}
                </Flex>
              ),
            },
            {
              key: 'until',
              title: t('trusted_certificates.column.until'),
              render: (_, row) => (
                <Flex gap={8} wrap align="center">
                  <span>{format(row.not_after)}</span>
                  {row.expiring && (
                    <ToneTag tone="warning" testId={`trusted-certificate-expiring-${row.id}`}>
                      {t('trusted_certificates.expiring')}
                    </ToneTag>
                  )}
                </Flex>
              ),
            },
            {
              key: 'fingerprint',
              title: t('trusted_certificates.column.fingerprint'),
              render: (_, row) => (
                <Typography.Text
                  code
                  copyable={{ text: row.fingerprint }}
                  dir="ltr"
                  style={{ fontSize: 12, wordBreak: 'break-all' }}
                >
                  {row.fingerprint}
                </Typography.Text>
              ),
            },
            {
              key: 'actions',
              title: t('trusted_certificates.column.actions'),
              render: (_, row) => (
                <Button
                  size="small"
                  danger
                  onClick={() => {
                    void modal.confirm({
                      title: t('trusted_certificates.remove.title', { subject: row.subject }),
                      content: t('trusted_certificates.remove.body'),
                      okText: t('trusted_certificates.remove.confirm'),
                      okButtonProps: { danger: true },
                      onOk: () =>
                        remove.mutateAsync({ id: row.id }).catch((error: unknown) => {
                          reportError(error);
                        }),
                    });
                  }}
                  data-testid={`trusted-certificate-remove-${row.id}`}
                >
                  {t('trusted_certificates.remove.button')}
                </Button>
              ),
            },
          ]}
        />
      </Flex>
    </Card>
  );
}

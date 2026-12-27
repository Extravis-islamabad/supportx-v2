import { App as AntApp, Button, Flex, Form, Input, Modal, Select, Table, Tag } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router';

import {
  ApiError,
  useInstallationChange,
  useSoftwareInstallations,
  useSoftwareTitles,
  type SoftwareInstallation,
} from '@supportx/api-client';
import { EmptyText, lengthLimit, reportError, useAccess, useLabel } from '@supportx/ui';

import { AssetPicker } from '../assets/AssetRelations';

/**
 * A title's installations (WP-065 L4; REQ-SAM-005, -013): each computer it is on, with its
 * licence or "Unlicensed". An installation is never refused for want of a seat; auto-allocate
 * gives the free seats out, the site's licence first. Live: every software event refetches the
 * software root, which this list sits under.
 */
export function InstallationsTab() {
  const t = useLabel();
  const { can } = useAccess();
  const { message, modal } = AntApp.useApp();
  const manage = can('software.manage');
  const [titleSearch, setTitleSearch] = useState('');
  const [titleId, setTitleId] = useState<string>();
  const [adding, setAdding] = useState<string>(); // the form's Idempotency-Key while open
  const titles = useSoftwareTitles('all', titleSearch);
  const installations = useSoftwareInstallations({ titleId }, titleId !== undefined);
  const change = useInstallationChange();
  const rows = installations.data?.pages.flatMap((p) => p.items) ?? [];

  const failed = (error: unknown) => {
    if (error instanceof ApiError) {
      void message.error(t(error.messageKey, error.params));
      return;
    }
    reportError(error);
  };
  const autoAllocate = () => {
    if (titleId === undefined) return;
    change
      .mutateAsync({ kind: 'auto_allocate', key: crypto.randomUUID(), titleId })
      .then((done) => {
        const result = done as { allocated: number; unlicensed: number };
        void message.success(t('software.installations.auto_done', result));
      })
      .catch(failed);
  };
  const uninstall = (row: SoftwareInstallation) => {
    modal.confirm({
      title: t('software.installations.uninstall_confirm', { asset: row.asset_tag ?? '' }),
      okText: t('software.installations.uninstall'),
      cancelText: t('actions.cancel'),
      onOk: () =>
        change.mutateAsync({ kind: 'uninstall', id: row.id, version: row.version }).catch(failed),
    });
  };

  return (
    <Flex vertical gap={12}>
      <Flex gap={8} wrap align="center">
        <Select
          showSearch
          allowClear
          filterOption={false}
          onSearch={setTitleSearch}
          value={titleId}
          onChange={(value: string | undefined) => {
            setTitleId(value);
          }}
          placeholder={t('software.installations.pick_title')}
          aria-label={t('software.installations.pick_title')}
          style={{ minWidth: 280, flex: '1 1 280px' }}
          options={(titles.data?.pages.flatMap((p) => p.items) ?? []).map((title) => ({
            value: title.id,
            label: [title.name, title.version_label].filter(Boolean).join(' '),
          }))}
          data-testid="installations-title"
        />
        {manage && titleId !== undefined && (
          <>
            <Button
              onClick={() => {
                setAdding(crypto.randomUUID());
              }}
              data-testid="installations-add"
            >
              {t('software.installations.add')}
            </Button>
            <Button
              type="primary"
              loading={change.isPending}
              onClick={autoAllocate}
              data-testid="installations-auto-allocate"
            >
              {t('software.installations.auto_allocate')}
            </Button>
          </>
        )}
      </Flex>
      {titleId === undefined ? (
        <EmptyText>{t('software.installations.pick_first')}</EmptyText>
      ) : (
        <Table<SoftwareInstallation>
          rowKey="id"
          size="small"
          loading={installations.isLoading}
          dataSource={rows}
          pagination={false}
          locale={{ emptyText: t('software.installations.empty') }}
          data-testid="installations-table"
          columns={[
            {
              key: 'asset',
              title: t('software.installations.col.asset'),
              render: (_: unknown, row) => (
                <Link to={`/assets/${row.asset_id}`} data-testid={`installation-${row.id}`}>
                  <bdi>{[row.asset_tag, row.asset_name].filter(Boolean).join(' · ')}</bdi>
                </Link>
              ),
            },
            {
              key: 'version',
              title: t('software.installations.col.version'),
              render: (_: unknown, row) => <bdi>{row.title_version ?? ''}</bdi>,
            },
            {
              key: 'source',
              title: t('software.installations.col.source'),
              render: (_: unknown, row) => t(`software_installation_source.${row.source}`),
            },
            {
              key: 'licence',
              title: t('software.installations.col.licence'),
              render: (_: unknown, row) =>
                row.licence_display_id === null || row.licence_display_id === undefined ? (
                  <Tag color="warning" data-testid={`installation-unlicensed-${row.id}`}>
                    {t('software.installations.unlicensed')}
                  </Tag>
                ) : (
                  <bdi data-testid={`installation-licence-${row.id}`}>{row.licence_display_id}</bdi>
                ),
            },
            ...(manage
              ? [
                  {
                    key: 'actions',
                    title: '',
                    render: (_: unknown, row: SoftwareInstallation) => (
                      <Button
                        size="small"
                        onClick={() => {
                          uninstall(row);
                        }}
                        data-testid={`installation-uninstall-${row.id}`}
                      >
                        {t('software.installations.uninstall')}
                      </Button>
                    ),
                  },
                ]
              : []),
          ]}
        />
      )}
      {adding !== undefined && titleId !== undefined && (
        <AddInstallation
          titleId={titleId}
          formKey={adding}
          onClose={() => {
            setAdding(undefined);
          }}
        />
      )}
    </Flex>
  );
}

function AddInstallation({
  titleId,
  formKey,
  onClose,
}: {
  titleId: string;
  formKey: string;
  onClose: () => void;
}) {
  const t = useLabel();
  const { message } = AntApp.useApp();
  const change = useInstallationChange();
  const [assetId, setAssetId] = useState<string>();
  const [version, setVersion] = useState('');
  const save = () => {
    if (assetId === undefined) return;
    change
      .mutateAsync({
        kind: 'install',
        key: formKey,
        body: { asset_id: assetId, title_id: titleId, title_version: version.trim() || null },
      })
      .then(onClose)
      .catch((error: unknown) => {
        if (error instanceof ApiError) {
          void message.error(t(error.messageKey, error.params));
          return;
        }
        reportError(error);
      });
  };
  return (
    <Modal
      open
      title={t('software.installations.add')}
      okText={t('actions.save')}
      cancelText={t('actions.cancel')}
      okButtonProps={{ disabled: assetId === undefined, 'data-testid': 'installation-save' }}
      confirmLoading={change.isPending}
      onOk={save}
      onCancel={onClose}
    >
      <Form layout="vertical">
        <Form.Item label={t('software.installations.col.asset')} required>
          <AssetPicker
            value={assetId}
            onChange={setAssetId}
            exclude=""
            testId="installation-asset"
            ariaLabel={t('software.installations.col.asset')}
          />
        </Form.Item>
        <Form.Item label={t('software.installations.col.version')} htmlFor="installation-version">
          <Input
            id="installation-version"
            value={version}
            count={lengthLimit(100)}
            onChange={(e) => {
              setVersion(e.target.value);
            }}
            data-testid="installation-version"
          />
        </Form.Item>
      </Form>
    </Modal>
  );
}

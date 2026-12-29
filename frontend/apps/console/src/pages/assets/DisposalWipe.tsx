import {
  Alert,
  Button,
  Card,
  DatePicker,
  Descriptions,
  Flex,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Tag,
  Typography,
} from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useRef, useState } from 'react';

import {
  ApiError,
  fileLink,
  uploadFile,
  useAssetDisposalWipe,
  useAssetDisposalWipeActions,
  useFile,
  useSession,
  useVendors,
  type AssetDataWipeMethod,
  type AssetDisposalWipe,
  type AssetRecord,
} from '@supportx/api-client';
import {
  FileStateTag,
  lengthLimit,
  pickerFormat,
  reportError,
  useAppearance,
  useDateTime,
  useLabel,
  WriteButton,
} from '@supportx/ui';

import { UserPicker } from '../incidents/pickers';
import {
  CERTIFICATE_REQUIRED_FOR,
  localProblems,
  WIPE_GROUPS,
  type WipeField,
  type WipeFields,
} from './dataWipe';

const NOTE_MAX = 1000;
// Only a file that may be opened can be linked (clean, or not scanned where nothing scans).
const USABLE = new Set(['clean', 'not_scanned']);

type Field = WipeField;
type Fields = WipeFields;

function problemsOf(
  t: ReturnType<typeof useLabel>,
  error: unknown,
): { fields: Fields; message: string | null } {
  if (!(error instanceof ApiError)) {
    reportError(error);
    return { fields: {}, message: null };
  }
  const fields: Fields = {};
  for (const problem of error.fieldErrors) {
    const name = problem.field.split('.').at(-1) as Field;
    fields[name] = t(`errors.field.${problem.code}`, problem.params ?? {});
  }
  if (Object.keys(fields).length > 0) return { fields, message: null };
  if (error.problem !== null) return { fields, message: t(error.messageKey, error.params) };
  reportError(error);
  return { fields, message: null };
}

/**
 * Record or change how the asset's data was wiped (D-257): the method (grouped clear, purge,
 * destroy, other ways), the day, who wiped it (a person; a vendor for a vendor's service), what
 * was done (for "other") and the certificate, uploaded here first as the person's draft and
 * linked when saved once its check is done.
 */
export function DataWipeDialog({
  asset,
  current,
  open,
  onClose,
}: {
  asset: AssetRecord;
  current: AssetDisposalWipe | null;
  open: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const { dates } = useAppearance();
  const me = useSession().data?.user.id;
  const { record, change } = useAssetDisposalWipeActions();
  const vendors = useVendors(true, open);
  const [method, setMethod] = useState<AssetDataWipeMethod | undefined>(current?.method);
  const [wipedOn, setWipedOn] = useState<Dayjs | null>(
    current === null ? dayjs() : dayjs(current.wiped_on),
  );
  const [wipedBy, setWipedBy] = useState<string | null>(current?.wiped_by_id ?? null);
  const [vendor, setVendor] = useState<string | null>(current?.vendor_id ?? null);
  const [note, setNote] = useState(current?.note ?? '');
  const [certificate, setCertificate] = useState<{ id: string; name: string } | null>(
    current?.certificate == null
      ? null
      : { id: current.certificate.id, name: current.certificate.name },
  );
  const [uploading, setUploading] = useState(false);
  const [fields, setFields] = useState<Fields>({});
  const [message, setMessage] = useState<string | null>(null);
  const [key] = useState(() => crypto.randomUUID());
  const input = useRef<HTMLInputElement>(null);
  // The uploaded file's scan, polled until it is done (ClamAV on: a few seconds).
  const scanned = useFile(certificate?.id, (query) =>
    query.state.data?.state === 'scanning' ? 2000 : false,
  );
  const fileState = scanned.data?.state ?? current?.certificate?.state;
  const checking = certificate !== null && fileState === 'scanning';
  const blocked = certificate !== null && fileState !== undefined && !USABLE.has(fileState);
  const byVendor = method === 'vendor_service';
  const vendorChoices = (vendors.data?.pages.flatMap((p) => p.items) ?? []).map((v) => ({
    value: v.id,
    label: v.name,
  }));
  const upload = (file: File) => {
    if (me === undefined) return;
    setUploading(true);
    setFields((f) => ({ ...f, certificate_file_id: undefined }));
    uploadFile(file, { ownerType: 'draft', ownerId: me })
      .done.then((stored) => {
        setCertificate({ id: stored.id, name: stored.name });
      })
      .catch((error: unknown) => {
        setFields((f) => ({ ...f, ...problemsOf(t, error).fields }));
        if (error instanceof ApiError && error.problem !== null) {
          setMessage(t(error.messageKey, error.params));
        }
      })
      .finally(() => {
        setUploading(false);
      });
  };
  const submit = () => {
    const local = localProblems(
      { method, wipedOn, wipedBy, vendor, note, certificate: certificate?.id ?? null },
      t,
    );
    if (blocked && !checking) {
      local.certificate_file_id = t('errors.field.asset_wipe_certificate_not_clean');
    }
    setFields(local);
    if (Object.keys(local).length > 0 || method === undefined || wipedOn === null || checking) {
      return;
    }
    setMessage(null);
    const body = {
      method,
      wiped_on: wipedOn.format('YYYY-MM-DD'),
      wiped_by_id: wipedBy,
      vendor_id: byVendor ? vendor : null,
      note: note.trim() === '' ? null : note.trim(),
      certificate_file_id: certificate?.id ?? null,
    };
    const failed = (error: unknown) => {
      const found = problemsOf(t, error);
      setFields(found.fields);
      setMessage(found.message);
    };
    if (current === null) {
      record.mutate({ assetId: asset.id, key, body }, { onSuccess: onClose, onError: failed });
    } else {
      change.mutate(
        { assetId: asset.id, version: current.version, body },
        { onSuccess: onClose, onError: failed },
      );
    }
  };
  const item = (name: Field) =>
    fields[name] === undefined ? {} : { validateStatus: 'error' as const, help: fields[name] };
  return (
    <Modal
      open={open}
      title={t(current === null ? 'assets.wipe.record_title' : 'assets.wipe.change_title', {
        name: asset.name,
      })}
      okText={t('actions.save')}
      okButtonProps={{ disabled: checking || uploading, 'data-testid': 'asset-wipe-save' }}
      cancelText={t('actions.cancel')}
      onOk={submit}
      onCancel={onClose}
      confirmLoading={record.isPending || change.isPending}
      destroyOnHidden
      data-testid="asset-wipe-dialog"
    >
      {message !== null && (
        <Alert type="error" showIcon message={message} style={{ marginBottom: 12 }} />
      )}
      <Form layout="vertical" component="div">
        <Form.Item label={t('assets.wipe.method')} required {...item('method')}>
          <Select
            value={method}
            onChange={setMethod}
            aria-label={t('assets.wipe.method')}
            data-testid="asset-wipe-method"
            options={WIPE_GROUPS.map(([group, methods]) => ({
              label: t(`asset_wipe_group.${group}`),
              title: t(`asset_wipe_group.${group}`),
              options: methods.map((m) => ({ value: m, label: t(`asset_wipe_method.${m}`) })),
            }))}
          />
        </Form.Item>
        <Form.Item label={t('assets.wipe.wiped_on')} required {...item('wiped_on')}>
          <DatePicker
            value={wipedOn}
            onChange={setWipedOn}
            format={pickerFormat(dates, false)}
            disabledDate={(day) => day.isAfter(dayjs(), 'day')}
            data-testid="asset-wipe-on"
          />
        </Form.Item>
        {byVendor && (
          <Form.Item label={t('assets.wipe.vendor')} required {...item('vendor_id')}>
            <Select
              value={vendor ?? undefined}
              onChange={(id: string | undefined) => {
                setVendor(id ?? null);
              }}
              allowClear
              showSearch
              optionFilterProp="label"
              aria-label={t('assets.wipe.vendor')}
              options={vendorChoices}
              data-testid="asset-wipe-vendor"
            />
          </Form.Item>
        )}
        {method !== undefined && (
          <Form.Item
            label={t(byVendor ? 'assets.wipe.wiped_by_optional' : 'assets.wipe.wiped_by')}
            required={!byVendor}
            {...item('wiped_by_id')}
          >
            <UserPicker
              value={wipedBy}
              onChange={setWipedBy}
              testId="asset-wipe-by"
              ariaLabel={t('assets.wipe.wiped_by')}
            />
          </Form.Item>
        )}
        {method === 'other' && (
          <Form.Item label={t('assets.wipe.note')} required {...item('note')}>
            <Input.TextArea
              value={note}
              onChange={(event) => {
                setNote(event.target.value);
              }}
              rows={3}
              count={lengthLimit(NOTE_MAX)}
              data-testid="asset-wipe-note"
            />
          </Form.Item>
        )}
        <Form.Item
          label={t('assets.wipe.certificate')}
          required={method !== undefined && CERTIFICATE_REQUIRED_FOR.has(method)}
          {...item('certificate_file_id')}
        >
          <Flex gap={8} align="center" wrap>
            {certificate !== null && (
              <Typography.Text data-testid="asset-wipe-certificate-name">
                <bdi dir="auto">{certificate.name}</bdi>
              </Typography.Text>
            )}
            {fileState !== undefined && certificate !== null && fileState !== 'clean' && (
              <FileStateTag state={fileState} />
            )}
            {checking && (
              <Typography.Text type="secondary" role="status">
                {t('assets.wipe.checking')}
              </Typography.Text>
            )}
            <input
              ref={input}
              type="file"
              hidden
              aria-hidden
              onChange={(event) => {
                const chosen = event.target.files?.[0];
                if (chosen !== undefined) upload(chosen);
                event.target.value = '';
              }}
              data-testid="asset-wipe-certificate-input"
            />
            <Button
              loading={uploading}
              onClick={() => input.current?.click()}
              data-testid="asset-wipe-certificate-add"
            >
              {t(
                certificate === null
                  ? 'assets.wipe.add_certificate'
                  : 'assets.wipe.replace_certificate',
              )}
            </Button>
          </Flex>
        </Form.Item>
      </Form>
    </Modal>
  );
}

/**
 * The asset page's data-wipe section (D-257): shown when the asset's type stores data, or when a
 * record exists. The record (method, day, who or which vendor, the certificate), or why Dispose
 * waits and the button to record it. Changes and removal for asset managers before disposal.
 *
 * Live: the page refetches the record on the asset's channel (`fields: disposal_wipe`).
 */
export function DisposalWipeCard({
  asset,
  canManage,
  disposed,
}: {
  asset: AssetRecord;
  canManage: boolean;
  disposed: boolean;
}) {
  const t = useLabel();
  const dates = useDateTime();
  const wipe = useAssetDisposalWipe(asset.id);
  const { remove } = useAssetDisposalWipeActions();
  const [editing, setEditing] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const card = wipe.data;
  if (card === undefined) return null;
  const row = card.record ?? null;
  // Nothing to show: no record and none needed, or disposed of before any was asked for.
  if (row === null && (!card.required || disposed)) return null;
  const live = row !== null && row.consumed_at == null;
  const mayChange = canManage && !disposed;
  const who =
    row === null
      ? null
      : row.vendor_restricted
        ? t('assets.wipe.restricted')
        : (row.vendor_name ?? null);
  return (
    <Card
      title={t('assets.wipe.title')}
      extra={
        row !== null &&
        !live && (
          <Tag data-testid="asset-wipe-used" bordered={false}>
            {t('assets.wipe.used')}
          </Tag>
        )
      }
      data-testid="asset-wipe"
      data-required={card.required ? 'true' : 'false'}
    >
      <Flex vertical gap={12}>
        {row === null && (
          <Alert
            type="warning"
            showIcon
            message={t('assets.wipe.required')}
            data-testid="asset-wipe-required"
          />
        )}
        {problem !== null && (
          <Alert
            type="error"
            showIcon
            role="alert"
            closable
            onClose={() => {
              setProblem(null);
            }}
            message={problem}
          />
        )}
        {row !== null && (
          <Descriptions
            column={{ xs: 1, md: 2 }}
            size="small"
            items={[
              {
                key: 'method',
                label: t('assets.wipe.method'),
                children: (
                  <span data-testid="asset-wipe-method-value">
                    {t(`asset_wipe_method.${row.method}`)}
                  </span>
                ),
              },
              {
                key: 'on',
                label: t('assets.wipe.wiped_on'),
                children: dates.formatDay(row.wiped_on),
              },
              ...(row.vendor_id !== null || row.vendor_restricted
                ? [
                    {
                      key: 'vendor',
                      label: t('assets.wipe.vendor'),
                      children: <bdi data-testid="asset-wipe-vendor-value">{who ?? '—'}</bdi>,
                    },
                  ]
                : []),
              ...(row.wiped_by_id !== null
                ? [
                    {
                      key: 'by',
                      label: t('assets.wipe.wiped_by'),
                      children: <bdi>{row.wiped_by_name ?? '—'}</bdi>,
                    },
                  ]
                : []),
              ...(row.note !== null
                ? [
                    {
                      key: 'note',
                      label: t('assets.wipe.note'),
                      children: <bdi dir="auto">{row.note}</bdi>,
                    },
                  ]
                : []),
              {
                key: 'certificate',
                label: t('assets.wipe.certificate'),
                children:
                  row.certificate == null ? (
                    t('assets.wipe.no_certificate')
                  ) : (
                    <Flex gap={8} align="center" wrap>
                      <Button
                        type="link"
                        style={{ paddingInline: 0 }}
                        onClick={() => {
                          if (row.certificate == null) return;
                          void fileLink(row.certificate.id, 'attachment').then((url) => {
                            window.location.assign(url);
                          }, reportError);
                        }}
                        data-testid="asset-wipe-certificate"
                      >
                        <bdi dir="auto">{row.certificate.name}</bdi>
                      </Button>
                      {row.certificate.state !== 'clean' && (
                        <FileStateTag state={row.certificate.state} />
                      )}
                    </Flex>
                  ),
              },
            ]}
          />
        )}
        {live && !card.required && (
          <Typography.Text type="secondary">{t('assets.wipe.not_needed')}</Typography.Text>
        )}
        {mayChange && (
          <Flex gap={8} wrap data-testid="asset-wipe-actions">
            {row === null || !live ? (
              <WriteButton
                type="primary"
                onClick={() => {
                  setEditing(true);
                }}
                data-testid="asset-wipe-record"
              >
                {t('assets.wipe.record')}
              </WriteButton>
            ) : (
              <>
                <WriteButton
                  onClick={() => {
                    setEditing(true);
                  }}
                  data-testid="asset-wipe-change"
                >
                  {t('actions.edit')}
                </WriteButton>
                <Popconfirm
                  title={t('assets.wipe.remove_confirm')}
                  okText={t('assets.wipe.remove')}
                  cancelText={t('actions.cancel')}
                  onConfirm={() => {
                    setProblem(null);
                    remove.mutate(
                      { assetId: asset.id, version: row.version },
                      {
                        onError: (error) => {
                          setProblem(problemsOf(t, error).message);
                        },
                      },
                    );
                  }}
                >
                  <WriteButton danger loading={remove.isPending} data-testid="asset-wipe-remove">
                    {t('assets.wipe.remove')}
                  </WriteButton>
                </Popconfirm>
              </>
            )}
          </Flex>
        )}
      </Flex>
      {editing && (
        <DataWipeDialog
          asset={asset}
          current={live ? row : null}
          open={editing}
          onClose={() => {
            setEditing(false);
          }}
        />
      )}
    </Card>
  );
}

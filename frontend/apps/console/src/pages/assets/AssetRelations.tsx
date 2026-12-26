import {
  Alert,
  Card,
  Checkbox,
  Flex,
  Form,
  Input,
  List,
  Modal,
  Radio,
  Segmented,
  Select,
  Space,
  Typography,
} from 'antd';
import { useMemo, useState } from 'react';
import { Link } from 'react-router';

import {
  ApiError,
  useAssetComponents,
  useAssetHoldings,
  useAssetLinks,
  useAssetMoves,
  useAssetRecord,
  useAssetRecords,
  useAssetRelations,
  useAssetStates,
  useStructure,
  useUser,
  type AssetLinkKind,
  type AssetRecord,
} from '@supportx/api-client';
import {
  EmptyText,
  lengthLimit,
  reportError,
  useAppearance,
  useDateTime,
  useLabel,
  WriteButton,
} from '@supportx/ui';

import { useDebounced } from '../../useDebounced';
import { nameOf } from '../admin/assets/shared';
import { DepartmentPicker, SitePicker, UserPicker } from '../incidents/pickers';
import { useSiteNames } from './live';
import { okFooter } from './dialogOk';

type HolderKind = 'user' | 'department' | 'asset' | 'location';
// BID-011: the server's limits for where in a location's site (0293).
const PLACE_MAX = { building: 100, floor: 40, room: 60 } as const;
const LINK_KINDS: AssetLinkKind[] = ['connected_to', 'depends_on', 'runs_on', 'backs_up'];

function problemText(t: ReturnType<typeof useLabel>, error: unknown): string | null {
  if (error instanceof ApiError && error.problem !== null) {
    const field = error.fieldErrors[0];
    if (field !== undefined) return t(`errors.field.${field.code}`, field.params ?? {});
    return t(error.messageKey, error.params);
  }
  reportError(error);
  return null;
}

/** A person's name (a deactivated or removed one still reads as a name, never an ID). */
function PersonName({ id }: { id: string }) {
  const t = useLabel();
  const user = useUser(id);
  return <bdi dir="auto">{user.data?.display_name ?? t('audit.ui.erased_person')}</bdi>;
}

export function DepartmentName({ id }: { id: string }) {
  const departments = useStructure('departments');
  const found = (departments.data ?? []).find((d) => d.id === id) as { name?: string } | undefined;
  return <bdi dir="auto">{found?.name ?? ''}</bdi>;
}

/** Another asset, searched by tag, serial or name (the list's own search). */
export function AssetPicker({
  value,
  onChange,
  exclude,
  testId,
  ariaLabel,
}: {
  value: string | undefined;
  onChange: (id: string | undefined) => void;
  exclude: string;
  testId: string;
  ariaLabel: string;
}) {
  const [search, setSearch] = useState('');
  const searched = useDebounced(search, 250);
  const found = useAssetRecords({ search: searched });
  const rows = (found.data?.pages.flatMap((p) => p.items) ?? []).filter((a) => a.id !== exclude);
  return (
    <Select
      showSearch
      allowClear
      filterOption={false}
      value={value}
      onSearch={setSearch}
      onChange={onChange}
      loading={found.isFetching}
      aria-label={ariaLabel}
      data-testid={testId}
      style={{ width: '100%' }}
      options={rows.map((a) => ({ value: a.id, label: `${a.tag ?? ''} ${a.name}`.trim() }))}
    />
  );
}

/** Where in a location's site (BID-011): building, floor and room, as typed. */
function whereText(asset: Pick<AssetRecord, 'building' | 'floor' | 'room'>): string {
  return [asset.building, asset.floor, asset.room].filter((v) => v != null && v !== '').join(' · ');
}

function Holder({ asset }: { asset: AssetRecord }) {
  const t = useLabel();
  const siteName = useSiteNames();
  if (asset.held_at_site_id != null) {
    const where = whereText(asset);
    return (
      <Typography.Text data-testid="asset-holder-location">
        <bdi dir="auto">{siteName(asset.held_at_site_id)}</bdi>
        {where !== '' && (
          <>
            {' · '}
            <bdi dir="auto">{where}</bdi>
          </>
        )}
      </Typography.Text>
    );
  }
  if (asset.owner_user_id != null) return <PersonName id={asset.owner_user_id} />;
  if (asset.department_id != null) return <DepartmentName id={asset.department_id} />;
  if (asset.parent_asset_id != null) {
    return <Link to={`/assets/${asset.parent_asset_id}`}>{t('assets.holder.fitted_to_open')}</Link>;
  }
  return <Typography.Text type="secondary">{t('assets.holder.none')}</Typography.Text>;
}

/** Give the asset to a person, a department or another asset (REQ-AST-018), with If-Match. */
function HolderDialog({
  asset,
  open,
  onClose,
}: {
  asset: AssetRecord;
  open: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const { setHolder } = useAssetRelations();
  const states = useAssetStates(open);
  const [kind, setKind] = useState<HolderKind>('user');
  const [target, setTarget] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [repairOk, setRepairOk] = useState(false);
  // BID-011: where in the location's site, starting from where the asset is now.
  const [place, setPlace] = useState({
    building: asset.building ?? '',
    floor: asset.floor ?? '',
    room: asset.room ?? '',
  });
  // REQ-AST-015 AC3: giving an asset in repair to a person or department asks first, and its
  // state stays in repair (the server never moves it; fitting it into an asset moves nothing).
  const inRepair =
    kind !== 'asset' && states.data?.find((s) => s.id === asset.state_id)?.category === 'in_repair';
  const close = () => {
    setTarget(null);
    setProblem(null);
    setRepairOk(false);
    onClose();
  };
  return (
    <Modal
      open={open}
      title={t('assets.holder.give_title', { name: asset.name })}
      cancelText={t('actions.cancel')}
      onCancel={close}
      footer={okFooter({
        okText: t('assets.holder.give'),
        loading: setHolder.isPending,
        whyDisabled:
          target === null
            ? t('assets.holder.who_needed')
            : inRepair && !repairOk
              ? t('assets.holder.in_repair_confirm_needed')
              : undefined,
        onOk: () => {
          if (target === null) return;
          setHolder.mutate(
            {
              id: asset.id,
              version: asset.version,
              holder:
                kind === 'location'
                  ? {
                      kind,
                      id: target,
                      building: place.building.trim() || null,
                      floor: place.floor.trim() || null,
                      room: place.room.trim() || null,
                    }
                  : { kind, id: target },
            },
            {
              onSuccess: close,
              onError: (error) => {
                setProblem(problemText(t, error));
              },
            },
          );
        },
      })}
      destroyOnHidden
      data-testid="asset-holder-dialog"
    >
      {problem !== null && (
        <Alert type="error" showIcon message={problem} style={{ marginBottom: 12 }} />
      )}
      <Form layout="vertical" component="div">
        <Form.Item label={t('assets.holder.kind')}>
          <Segmented<HolderKind>
            value={kind}
            onChange={(next) => {
              setKind(next);
              setTarget(null);
            }}
            options={(['user', 'department', 'location', 'asset'] as const).map((k) => ({
              value: k,
              label: t(`asset_holder_kind.${k}`),
            }))}
            data-testid="asset-holder-kind"
          />
        </Form.Item>
        <Form.Item label={t('assets.holder.who')} required>
          {kind === 'user' ? (
            <UserPicker
              value={target}
              onChange={setTarget}
              testId="asset-holder-user"
              ariaLabel={t('assets.holder.who')}
            />
          ) : kind === 'department' ? (
            <DepartmentPicker
              value={target}
              onChange={setTarget}
              testId="asset-holder-department"
              ariaLabel={t('assets.holder.who')}
            />
          ) : kind === 'location' ? (
            <SitePicker
              value={target}
              onChange={setTarget}
              testId="asset-holder-site"
              ariaLabel={t('assets.holder.who')}
            />
          ) : (
            <AssetPicker
              value={target ?? undefined}
              onChange={(id) => {
                setTarget(id ?? null);
              }}
              exclude={asset.id}
              testId="asset-holder-asset"
              ariaLabel={t('assets.holder.who')}
            />
          )}
        </Form.Item>
        {kind === 'location' && (
          // BID-011: where in the site, each optional (blank clears it).
          <Flex gap="small" wrap>
            {(['building', 'floor', 'room'] as const).map((field) => (
              <Form.Item
                key={field}
                label={t(`assets.record.${field}`)}
                style={{ flex: '1 1 120px' }}
              >
                <Input
                  dir="auto"
                  value={place[field]}
                  count={lengthLimit(PLACE_MAX[field])}
                  onChange={(event) => {
                    setPlace((now) => ({ ...now, [field]: event.target.value }));
                  }}
                  data-testid={`asset-holder-${field}`}
                />
              </Form.Item>
            ))}
          </Flex>
        )}
        {inRepair && (
          <Alert
            type="warning"
            showIcon
            message={t('assets.holder.in_repair_warning')}
            description={
              <Checkbox
                checked={repairOk}
                onChange={(event) => {
                  setRepairOk(event.target.checked);
                }}
                data-testid="asset-holder-in-repair-ok"
              >
                {t('assets.holder.in_repair_confirm')}
              </Checkbox>
            }
            data-testid="asset-holder-in-repair"
          />
        )}
      </Form>
    </Modal>
  );
}

const REASON_MAX = 1000; // the server's moves.REASON_MAX

/**
 * Take the asset back from its holder (REQ-AST-015 AC2): it goes back in stock on its own, unless
 * the person picks an in-repair state its life cycle allows from here. That pick is their own
 * move (with a reason where the move asks for one), so the server refuses it as any move.
 */
function TakeBackDialog({
  asset,
  open,
  onClose,
}: {
  asset: AssetRecord;
  open: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const { locale } = useAppearance();
  const { setHolder } = useAssetRelations();
  const states = useAssetStates(open);
  const moves = useAssetMoves(open ? asset.id : undefined);
  const [then, setThen] = useState<string>('auto');
  const [reason, setReason] = useState('');
  const [problem, setProblem] = useState<string | null>(null);
  const repairMoves = (moves.data ?? []).filter(
    (m) => m.allowed && states.data?.find((s) => s.id === m.to_state_id)?.category === 'in_repair',
  );
  const chosen = repairMoves.find((m) => m.to_state_id === then);
  const reasonMissing = chosen?.reason_required === true && reason.trim() === '';
  const close = () => {
    setThen('auto');
    setReason('');
    setProblem(null);
    onClose();
  };
  return (
    <Modal
      open={open}
      title={t('assets.holder.take_back_title', { name: asset.name })}
      cancelText={t('actions.cancel')}
      onCancel={close}
      footer={okFooter({
        okText: t('assets.holder.take_back'),
        loading: setHolder.isPending,
        whyDisabled: reasonMissing ? t('assets.move.reason_needed') : undefined,
        testId: 'asset-holder-clear-confirm',
        onOk: () => {
          setProblem(null);
          setHolder.mutate(
            {
              id: asset.id,
              version: asset.version,
              holder: null,
              then:
                chosen === undefined
                  ? undefined
                  : {
                      stateId: chosen.to_state_id,
                      reason: reason.trim() === '' ? undefined : reason.trim(),
                    },
            },
            {
              onSuccess: close,
              onError: (error) => {
                setProblem(problemText(t, error));
              },
            },
          );
        },
      })}
      destroyOnHidden
      data-testid="asset-take-back-dialog"
    >
      {problem !== null && (
        <Alert type="error" showIcon message={problem} style={{ marginBottom: 12 }} />
      )}
      <Typography.Paragraph>{t('assets.holder.take_back_confirm')}</Typography.Paragraph>
      {repairMoves.length > 0 && (
        <Form layout="vertical" component="div">
          <Form.Item label={t('assets.holder.take_back_then')}>
            <Radio.Group
              value={then}
              onChange={(event) => {
                setThen(String(event.target.value));
              }}
              data-testid="asset-take-back-then"
            >
              <Space direction="vertical">
                <Radio value="auto">{t('assets.holder.take_back_auto')}</Radio>
                {repairMoves.map((m) => {
                  const state = states.data?.find((s) => s.id === m.to_state_id);
                  return (
                    <Radio key={m.to_state_id} value={m.to_state_id}>
                      {state === undefined ? '' : nameOf(state.names, locale)}
                    </Radio>
                  );
                })}
              </Space>
            </Radio.Group>
          </Form.Item>
          {chosen !== undefined && (
            <Form.Item label={t('assets.move.reason')} required={chosen.reason_required}>
              <Input.TextArea
                value={reason}
                onChange={(event) => {
                  setReason(event.target.value);
                }}
                rows={2}
                count={lengthLimit(REASON_MAX)}
                data-testid="asset-take-back-reason"
              />
            </Form.Item>
          )}
        </Form>
      )}
    </Modal>
  );
}

function LinkDialog({
  asset,
  open,
  onClose,
}: {
  asset: AssetRecord;
  open: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const { addLink } = useAssetRelations();
  const [kind, setKind] = useState<AssetLinkKind>('connected_to');
  const [to, setTo] = useState<string>();
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [problem, setProblem] = useState<string | null>(null);
  const close = () => {
    setTo(undefined);
    setProblem(null);
    setKey(crypto.randomUUID());
    onClose();
  };
  return (
    <Modal
      open={open}
      title={t('assets.links.add_title', { name: asset.name })}
      cancelText={t('actions.cancel')}
      onCancel={close}
      footer={okFooter({
        okText: t('assets.links.add'),
        loading: addLink.isPending,
        whyDisabled: to === undefined ? t('assets.links.to_needed') : undefined,
        onOk: () => {
          if (to === undefined) return;
          addLink.mutate(
            { id: asset.id, to, kind, key },
            {
              onSuccess: close,
              onError: (error) => {
                setProblem(problemText(t, error));
              },
            },
          );
        },
      })}
      destroyOnHidden
      data-testid="asset-link-dialog"
    >
      {problem !== null && (
        <Alert type="error" showIcon message={problem} style={{ marginBottom: 12 }} />
      )}
      <Form layout="vertical" component="div">
        <Form.Item label={t('assets.links.kind')} required>
          <Select
            value={kind}
            onChange={setKind}
            data-testid="asset-link-kind"
            options={LINK_KINDS.map((k) => ({ value: k, label: t(`asset_link_kind.${k}`) }))}
          />
        </Form.Item>
        <Form.Item label={t('assets.links.to')} required>
          <AssetPicker
            value={to}
            onChange={setTo}
            exclude={asset.id}
            testId="asset-link-to"
            ariaLabel={t('assets.links.to')}
          />
        </Form.Item>
      </Form>
    </Modal>
  );
}

/**
 * Who holds the asset and who held it, what is fitted to it, and how it relates to others
 * (WP-049a s4; REQ-AST-018, 019, 026, 027). Every change refreshes live through the asset's
 * channel; links show from both ends with the wording for each side.
 */
/** Fit a free part into the asset (REQ-AST-018): the part's holder becomes this asset. */
function FitPartDialog({
  asset,
  open,
  onClose,
}: {
  asset: AssetRecord;
  open: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const { setHolder } = useAssetRelations();
  const [part, setPart] = useState<string>();
  const picked = useAssetRecord(part);
  const [problem, setProblem] = useState<string | null>(null);
  const close = () => {
    setPart(undefined);
    setProblem(null);
    onClose();
  };
  return (
    <Modal
      open={open}
      title={t('assets.components.fit_title', { name: asset.name })}
      cancelText={t('actions.cancel')}
      onCancel={close}
      footer={okFooter({
        okText: t('assets.components.fit'),
        loading: setHolder.isPending,
        whyDisabled: picked.data === undefined ? t('assets.components.part_needed') : undefined,
        onOk: () => {
          if (picked.data === undefined) return;
          setHolder.mutate(
            {
              id: picked.data.id,
              version: picked.data.version,
              holder: { kind: 'asset', id: asset.id },
            },
            {
              onSuccess: close,
              onError: (error) => {
                setProblem(problemText(t, error));
              },
            },
          );
        },
        testId: 'asset-part-fit-ok',
      })}
      destroyOnHidden
    >
      <Form layout="vertical">
        <Form.Item label={t('assets.components.part')}>
          <AssetPicker
            value={part}
            onChange={setPart}
            exclude={asset.id}
            testId="asset-part-pick"
            ariaLabel={t('assets.components.part')}
          />
        </Form.Item>
        {problem !== null && <Alert type="error" showIcon message={problem} />}
      </Form>
    </Modal>
  );
}

export function AssetRelations({
  asset,
  manage,
  parts = manage,
}: {
  asset: AssetRecord;
  manage: boolean;
  /** Fitting and removing parts: managers, and (D-157) a technician through its ticket. */
  parts?: boolean;
}) {
  const t = useLabel();
  const { format } = useDateTime();
  const holdings = useAssetHoldings(asset.id);
  const siteName = useSiteNames(); // a location holder's site (BID-011)
  const links = useAssetLinks(asset.id);
  const components = useAssetComponents(asset.id);
  const { setHolder, removeLink } = useAssetRelations();
  const [dialog, setDialog] = useState<'holder' | 'take_back' | 'link' | 'part'>();
  const componentRows = useMemo(() => components.data?.items ?? [], [components.data]);
  return (
    <Flex vertical gap={16}>
      <Card
        title={t('assets.holder.title')}
        extra={
          manage && (
            <Space>
              <WriteButton
                onClick={() => {
                  setDialog('holder');
                }}
                data-testid="asset-holder-open"
              >
                {t('assets.holder.give')}
              </WriteButton>
              {holdings.data?.some((h) => h.ended_at === null) === true && (
                // Taking back ends the holding, so it asks first (lane C's #307 review), and
                // offers repair instead of stock (REQ-AST-015 AC2).
                <WriteButton
                  loading={setHolder.isPending}
                  onClick={() => {
                    setDialog('take_back');
                  }}
                  data-testid="asset-holder-clear"
                >
                  {t('assets.holder.take_back')}
                </WriteButton>
              )}
            </Space>
          )
        }
        data-testid="asset-holder"
      >
        <Typography.Paragraph>
          <Holder asset={asset} />
        </Typography.Paragraph>
        <List
          size="small"
          header={t('assets.holder.history')}
          dataSource={holdings.data ?? []}
          locale={{ emptyText: <EmptyText>{t('assets.holder.never')}</EmptyText> }}
          data-testid="asset-holdings"
          renderItem={(h) => (
            <List.Item key={`${h.holder_id}-${h.started_at}`}>
              <Space wrap>
                {h.holder_kind === 'user' ? (
                  <PersonName id={h.holder_id} />
                ) : h.holder_kind === 'department' ? (
                  <DepartmentName id={h.holder_id} />
                ) : h.holder_kind === 'location' ? (
                  <bdi dir="auto">{siteName(h.holder_id)}</bdi>
                ) : (
                  <Link to={`/assets/${h.holder_id}`}>{t('assets.holder.fitted_to_open')}</Link>
                )}
                <Typography.Text type="secondary">
                  {h.ended_at === null
                    ? t('assets.holder.since', { from: format(h.started_at) })
                    : t('assets.holder.between', {
                        from: format(h.started_at),
                        to: format(h.ended_at),
                      })}
                </Typography.Text>
              </Space>
            </List.Item>
          )}
        />
      </Card>
      <Card
        title={t('assets.components.title')}
        extra={
          parts && (
            <WriteButton
              onClick={() => {
                setDialog('part');
              }}
              data-testid="asset-part-open"
            >
              {t('assets.components.fit')}
            </WriteButton>
          )
        }
        data-testid="asset-components"
      >
        <List
          size="small"
          dataSource={componentRows}
          locale={{ emptyText: <EmptyText>{t('assets.components.none')}</EmptyText> }}
          renderItem={(c) => (
            <List.Item
              key={c.id}
              actions={
                parts
                  ? [
                      <WriteButton
                        key="remove"
                        size="small"
                        loading={setHolder.isPending}
                        onClick={() => {
                          setHolder.mutate(
                            { id: c.id, version: c.version, holder: null },
                            { onError: reportError },
                          );
                        }}
                        data-testid={`asset-part-remove-${c.id}`}
                      >
                        {t('assets.components.remove')}
                      </WriteButton>,
                    ]
                  : []
              }
            >
              <Link to={`/assets/${c.id}`}>
                <bdi dir="ltr">{c.tag ?? ''}</bdi> <bdi dir="auto">{c.name}</bdi>
              </Link>
            </List.Item>
          )}
        />
      </Card>
      <Card
        title={t('assets.links.title')}
        extra={
          manage && (
            <WriteButton
              onClick={() => {
                setDialog('link');
              }}
              data-testid="asset-link-open"
            >
              {t('assets.links.add')}
            </WriteButton>
          )
        }
        data-testid="asset-links"
      >
        <List
          size="small"
          dataSource={links.data ?? []}
          locale={{ emptyText: <EmptyText>{t('assets.links.none')}</EmptyText> }}
          renderItem={(link) => (
            <List.Item
              key={link.id}
              actions={
                manage
                  ? [
                      <WriteButton
                        key="remove"
                        size="small"
                        onClick={() => {
                          removeLink.mutate(
                            { id: asset.id, linkId: link.id },
                            { onError: reportError },
                          );
                        }}
                        data-testid={`asset-link-remove-${link.id}`}
                      >
                        {t('assets.links.remove')}
                      </WriteButton>,
                    ]
                  : []
              }
            >
              <Space>
                <Typography.Text type="secondary">
                  {t(`${link.outgoing ? 'asset_link_kind' : 'asset_link_kind_in'}.${link.kind}`)}
                </Typography.Text>
                <Link to={`/assets/${link.other.id}`}>
                  <bdi dir="ltr">{link.other.tag ?? ''}</bdi>{' '}
                  <bdi dir="auto">{link.other.name}</bdi>
                </Link>
              </Space>
            </List.Item>
          )}
        />
      </Card>
      <HolderDialog
        asset={asset}
        open={dialog === 'holder'}
        onClose={() => {
          setDialog(undefined);
        }}
      />
      <TakeBackDialog
        asset={asset}
        open={dialog === 'take_back'}
        onClose={() => {
          setDialog(undefined);
        }}
      />
      <FitPartDialog
        asset={asset}
        open={dialog === 'part'}
        onClose={() => {
          setDialog(undefined);
        }}
      />
      <LinkDialog
        asset={asset}
        open={dialog === 'link'}
        onClose={() => {
          setDialog(undefined);
        }}
      />
    </Flex>
  );
}

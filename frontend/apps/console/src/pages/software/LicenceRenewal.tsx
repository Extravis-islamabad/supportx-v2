import { App as AntApp, Button, DatePicker, Flex, Tag, Typography } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useState } from 'react';

import {
  ApiError,
  useSoftwareLicenceChange,
  useSoftwareLicenceReminders,
  type SoftwareLicenceRow,
} from '@supportx/api-client';
import {
  pickerFormat,
  reportError,
  useAccess,
  useAppearance,
  useDateTime,
  useLabel,
} from '@supportx/ui';

/**
 * A licence's expiry and renewal (WP-065 L6; REQ-SAM-019): its renewal type and next renewal
 * date, the reminders sent for this date (60, 30 and 7 days before, to its owner), and, for
 * `software.manage`, a renewal that moves the date on. No date chosen: one renewal period on.
 * The history keeps the previous date (AC2); the dialog closes on success, as its save does.
 */
export function LicenceRenewal({
  row,
  version,
  onRenewed,
}: {
  row: SoftwareLicenceRow;
  /** The dialog's current version: a rights save in the same dialog bumps it (#1049 review). */
  version: number;
  onRenewed: () => void;
}) {
  const t = useLabel();
  const { can } = useAccess();
  const { message } = AntApp.useApp();
  const { dates } = useAppearance();
  const { formatDay } = useDateTime();
  const reminders = useSoftwareLicenceReminders(row.id);
  const change = useSoftwareLicenceChange();
  const [until, setUntil] = useState<string | null>(null);
  if (row.expires_on === null) return null;
  const periodic = row.renewal !== null;
  const renew = () => {
    change.mutate(
      { kind: 'renew', id: row.id, version, expiresOn: until },
      {
        onSuccess: () => {
          void message.success(t('software.licences.renewal.done'));
          onRenewed();
        },
        onError: (error) => {
          if (error instanceof ApiError) {
            const field = error.fieldErrors.find((e) => e.field.endsWith('expires_on'));
            void message.error(
              field === undefined ? t(error.messageKey, error.params) : t(field.message_key),
            );
            return;
          }
          reportError(error);
        },
      },
    );
  };
  return (
    <Flex vertical gap={8} data-testid="licence-renewal">
      <Typography.Text strong>{t('software.licences.renewal.title')}</Typography.Text>
      <Typography.Text data-testid="licence-renewal-next">
        {t('software.licences.renewal.next', {
          date: formatDay(row.expires_on),
          renewal: periodic
            ? t(`software_licence_renewal.${row.renewal ?? 'custom'}`)
            : t('software.licences.renewal.none'),
        })}
      </Typography.Text>
      {(reminders.data ?? []).length > 0 && (
        <Flex gap={6} wrap data-testid="licence-reminders">
          {(reminders.data ?? []).map((r) => (
            <Tag key={r.days} color={r.sent ? 'blue' : 'default'}>
              {t(r.sent ? 'software.licences.renewal.sent' : 'software.licences.renewal.passed', {
                count: r.days,
              })}
            </Tag>
          ))}
        </Flex>
      )}
      {can('software.manage') && (
        <Flex gap={8} wrap align="center">
          <DatePicker
            value={until === null ? null : dayjs(until)}
            format={pickerFormat(dates, false)}
            placeholder={
              periodic
                ? t('software.licences.renewal.one_period')
                : t('software.licences.renewal.pick')
            }
            aria-label={t('software.licences.renewal.until')}
            disabledDate={(day: Dayjs) => !day.isAfter(dayjs(row.expires_on), 'day')}
            onChange={(value: Dayjs | null) => {
              setUntil(value?.format('YYYY-MM-DD') ?? null);
            }}
            data-testid="licence-renew-until"
          />
          <Button
            onClick={renew}
            loading={change.isPending}
            disabled={!periodic && until === null}
            data-testid="licence-renew"
          >
            {t('software.licences.renewal.renew')}
          </Button>
        </Flex>
      )}
    </Flex>
  );
}

import { Alert, Button, Flex, Form, Input, Modal, Popconfirm, Typography } from 'antd';
import { useState } from 'react';

import { usePersonChange, type UserDetail } from '@supportx/api-client';
import { lengthLimit, reportError, ToneTag, useAppearance, useLabel } from '@supportx/ui';

import { PersonName } from '../erasures/words';

const MAX_REASON = 500; // the server's limit (migration 0236)

/** The "Blocked" mark among the person's tags (D-209). */
export function SignInBlockedTag({ user }: { user: UserDetail }) {
  const t = useLabel();
  if (user.sign_in_blocked_at == null) return null;
  return (
    <ToneTag tone="error" testId="person-sign-in-blocked-tag">
      {t('people.sign_in_block.tag')}
    </ToneTag>
  );
}

/**
 * "Disable in SupportX now" and "Allow sign-in again" (D-209, REQ-SEC-012 AC2): SupportX's own
 * block, which holds whatever the directory says. While blocked, who blocked them, when and why,
 * and whether their identity provider sessions are still being ended. The drawer updates live:
 * the block and the background sign-outs both save the person, which is announced.
 */
export function SignInBlock({ user, own }: { user: UserDetail; own: Set<number> }) {
  const t = useLabel();
  const { intlLocale } = useAppearance();
  const { blockSignIn, allowSignIn } = usePersonChange();
  const [asking, setAsking] = useState(false);
  const [form] = Form.useForm<{ reason: string }>();
  const saved = (next: UserDetail) => {
    own.add(next.version);
  };

  if (user.sign_in_blocked_at != null) {
    const since = new Intl.DateTimeFormat(intlLocale, {
      dateStyle: 'medium',
      timeStyle: 'short',
    }).format(new Date(user.sign_in_blocked_at));
    return (
      <Flex vertical gap={8} data-testid="person-sign-in-block">
        <Alert
          type="error"
          showIcon
          data-testid="person-sign-in-blocked"
          message={t('people.sign_in_block.blocked', { time: since })}
          description={
            <Flex vertical gap={4}>
              {user.sign_in_block_reason_text != null && (
                <Typography.Text>
                  <bdi dir="auto">{user.sign_in_block_reason_text}</bdi>
                </Typography.Text>
              )}
              {user.sign_in_blocked_by != null && (
                <Typography.Text type="secondary">
                  {t('people.sign_in_block.by')} <PersonName id={user.sign_in_blocked_by} />
                </Typography.Text>
              )}
              {user.sign_in_block_sessions_pending === true && (
                <Typography.Text type="warning" data-testid="person-sign-in-block-pending">
                  {t('people.sign_in_block.pending')}
                </Typography.Text>
              )}
            </Flex>
          }
        />
        <Flex justify="start">
          <Popconfirm
            title={t('people.sign_in_block.allow_confirm', { name: user.display_name })}
            description={t('people.sign_in_block.allow_explain')}
            okText={t('people.sign_in_block.allow')}
            cancelText={t('actions.cancel')}
            onConfirm={() => {
              allowSignIn.mutate(
                { id: user.id, version: user.version },
                { onError: reportError, onSuccess: saved },
              );
            }}
          >
            <Button loading={allowSignIn.isPending} data-testid="person-allow-sign-in">
              {t('people.sign_in_block.allow')}
            </Button>
          </Popconfirm>
        </Flex>
      </Flex>
    );
  }

  return (
    <>
      <Flex justify="start">
        <Button
          danger
          onClick={() => {
            setAsking(true);
          }}
          data-testid="person-block-sign-in"
        >
          {t('people.sign_in_block.action')}
        </Button>
      </Flex>
      <Modal
        open={asking}
        title={t('people.sign_in_block.title', { name: user.display_name })}
        okText={t('people.sign_in_block.action')}
        okButtonProps={{
          danger: true,
          loading: blockSignIn.isPending,
          'data-testid': 'person-block-sign-in-confirm',
        }}
        cancelText={t('actions.cancel')}
        onCancel={() => {
          setAsking(false);
        }}
        onOk={() => {
          void form
            .validateFields()
            .then(({ reason }) => {
              blockSignIn.mutate(
                { id: user.id, version: user.version, reason: reason.trim() },
                {
                  onError: reportError,
                  onSuccess: (next) => {
                    saved(next);
                    form.resetFields();
                    setAsking(false);
                  },
                },
              );
            })
            // A missing reason is shown at the field; nothing else to do.
            .catch(() => undefined);
        }}
        destroyOnHidden
      >
        <Typography.Paragraph>{t('people.sign_in_block.explain')}</Typography.Paragraph>
        <Form form={form} layout="vertical">
          <Form.Item
            name="reason"
            label={t('people.sign_in_block.reason')}
            extra={t('people.sign_in_block.reason_help')}
            rules={[
              {
                required: true,
                whitespace: true,
                message: t('people.sign_in_block.reason_required'),
              },
            ]}
          >
            <Input.TextArea
              rows={3}
              count={lengthLimit(MAX_REASON)}
              data-testid="person-block-sign-in-reason"
            />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

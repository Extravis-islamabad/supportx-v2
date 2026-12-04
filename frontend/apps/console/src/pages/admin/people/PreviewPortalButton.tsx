import { EyeOutlined } from '@ant-design/icons';
import { Button, Modal, Typography } from 'antd';
import { useState } from 'react';

import { useSession, useStartPreview, type PreviewStarted } from '@supportx/api-client';
import { FormProblem, useAccess, useFormProblem, useLabel } from '@supportx/ui';

/**
 * "Preview the portal as this person" (PRT-032, D-143). Shown only with `users.preview`, never
 * for oneself or a service or vendor support account (no disabled ghost; lane C); the server
 * decides who may be previewed (403 `preview_not_allowed`, labelled).
 *
 * After the start (and the reauth pop-up the client may show) the click's user gesture is gone,
 * so a new tab would be blocked: a dialog offers a real link instead (lane C). The one-time
 * handoff travels only in the link's fragment, never in a query, storage or the cache.
 */
export function PreviewPortalButton({
  person,
}: {
  person: { id: string; display_name: string; user_type: string };
}) {
  const t = useLabel();
  const { can } = useAccess();
  const me = useSession().data?.user.id;
  const start = useStartPreview();
  const problem = useFormProblem();
  const [started, setStarted] = useState<PreviewStarted | null>(null);
  const [key] = useState(() => crypto.randomUUID());
  if (
    !can('users.preview') ||
    person.id === me ||
    person.user_type === 'service' ||
    person.user_type === 'vendor_support'
  ) {
    return null;
  }
  const close = () => {
    setStarted(null);
    start.reset(); // the handoff is not kept once the dialog closes
  };
  const href =
    started?.handoff != null ? `${started.open_url}#${encodeURIComponent(started.handoff)}` : null;
  return (
    <>
      <Button
        icon={<EyeOutlined />}
        loading={start.isPending}
        onClick={() => {
          problem.clear();
          start.mutate(
            { personId: person.id, key },
            {
              onSuccess: setStarted,
              onError: (error) => {
                problem.show(error);
              },
            },
          );
        }}
        data-testid="person-preview-portal"
      >
        {t('people.preview.start')}
      </Button>
      <FormProblem problem={problem} />
      <Modal
        open={started !== null}
        title={t('people.preview.title', { name: person.display_name })}
        onCancel={close}
        footer={null}
        destroyOnHidden
        data-testid="person-preview-dialog"
      >
        <Typography.Paragraph>{t('people.preview.explain')}</Typography.Paragraph>
        {href === null ? (
          <Typography.Text type="warning">{t('people.preview.start_again')}</Typography.Text>
        ) : (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            onClick={close}
            data-testid="person-preview-open"
          >
            {t('people.preview.open')}
          </a>
        )}
      </Modal>
    </>
  );
}

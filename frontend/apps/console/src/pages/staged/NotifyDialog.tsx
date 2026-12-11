import { Alert, App, Checkbox, Flex, Input, Modal, Select, Typography } from 'antd';
import { useState } from 'react';

import {
  useNotify,
  useNotifyPreview,
  useReplyTemplates,
  useSession,
  type NotifyPreview,
  type NotifySet,
} from '@supportx/api-client';
import { FormProblem, RichTextField, lengthLimit, useFormProblem, useLabel } from '@supportx/ui';

// REQ-NTF-025 (Release 1): from a problem or a change, to the requesters or the technicians of
// its linked incidents, each person once. The count is previewed and confirmed before anything
// is sent; only SupportX users from these sets, never a typed address.

const SETS: NotifySet[] = ['linked_requesters', 'linked_technicians'];

export function NotifyDialog({
  base,
  recordId,
  open,
  onClose,
}: {
  base: 'problems' | 'changes';
  recordId: string;
  open: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const { message } = App.useApp();
  const me = useSession().data?.user.id;
  const preview = useNotifyPreview(base, recordId);
  const send = useNotify(base, recordId);
  const templates = useReplyTemplates(open);
  const problem = useFormProblem();
  const [sets, setSets] = useState<NotifySet[]>(['linked_requesters']);
  const [title, setTitle] = useState('');
  const [html, setHtml] = useState('');
  const [templateId, setTemplateId] = useState<string>();
  const [counted, setCounted] = useState<NotifyPreview>();
  const hasText = html.replace(/<[^>]*>/g, '').trim() !== '';
  const close = () => {
    setCounted(undefined);
    problem.clear();
    onClose();
  };
  const count = () => {
    problem.clear();
    preview.mutate(sets, { onSuccess: setCounted, onError: problem.show });
  };
  const confirm = () => {
    if (counted === undefined) return;
    send.mutate(
      {
        sets,
        title: title.trim(),
        body: templateId === undefined ? html : null,
        template_id: templateId ?? null,
        expected_count: counted.count,
      },
      {
        onSuccess: (done) => {
          void message.success(t('notify.sent', { count: done.requesters + done.technicians }));
          close();
        },
        onError: (error) => {
          setCounted(undefined); // a moved count is previewed again before any send
          problem.show(error);
        },
      },
    );
  };
  const ready = sets.length > 0 && title.trim() !== '' && (templateId !== undefined || hasText);
  return (
    <Modal
      open={open}
      title={t('notify.title')}
      okText={
        counted === undefined ? t('notify.open') : t('notify.confirm', { count: counted.count })
      }
      okButtonProps={{
        disabled: !ready || counted?.count === 0,
        loading: preview.isPending || send.isPending,
        'data-testid': 'notify-ok',
      }}
      onOk={counted === undefined ? count : confirm}
      onCancel={close}
      destroyOnHidden
    >
      <Flex vertical gap={12} data-testid="notify-dialog">
        <FormProblem problem={problem} />
        <Typography.Text strong>{t('notify.sets')}</Typography.Text>
        <Checkbox.Group<NotifySet>
          value={sets}
          onChange={(value) => {
            setSets(value);
            setCounted(undefined);
          }}
          options={SETS.map((s) => ({ value: s, label: t(`notify_set.${s}`) }))}
          data-testid="notify-sets"
        />
        <Input
          value={title}
          onChange={(event) => {
            setTitle(event.target.value);
          }}
          count={lengthLimit(200)}
          aria-label={t('notify.subject')}
          placeholder={t('notify.subject')}
          data-testid="notify-subject"
        />
        <Select<string>
          allowClear
          value={templateId}
          onChange={setTemplateId}
          placeholder={t('notify.template')}
          aria-label={t('notify.template')}
          options={(templates.data ?? []).map((tpl) => ({ value: tpl.id, label: tpl.name }))}
          data-testid="notify-template"
        />
        {templateId === undefined && (
          <RichTextField
            label={t('notify.message')}
            value={html}
            onChange={setHtml}
            testId="notify-body"
            imageOwnerId={me}
          />
        )}
        {counted !== undefined && (
          <Alert
            type="info"
            showIcon
            data-testid="notify-count"
            message={t('notify.count', { count: counted.count })}
            description={
              counted.left_out > 0 ? t('notify.left_out', { count: counted.left_out }) : undefined
            }
          />
        )}
      </Flex>
    </Modal>
  );
}

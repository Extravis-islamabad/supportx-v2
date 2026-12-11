import { App, Modal, Typography } from 'antd';
import { useState } from 'react';

import { ApiError, useLinkToProblem } from '@supportx/api-client';
import { markHandled, reportError, useLabel } from '@supportx/ui';

import { ProblemPicker } from '../problems/ProblemLinks';

/**
 * Link this incident to a problem that already exists (QA P5-01: "link to the known problem";
 * before, only a new problem from it could). One caused by another problem moves only if asked.
 */
export function LinkToProblemDialog({
  incidentId,
  displayId,
  open,
  onClose,
}: {
  incidentId: string;
  displayId: string;
  open: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const { modal, message } = App.useApp();
  const link = useLinkToProblem(incidentId);
  const [picked, setPicked] = useState<string | null>(null);
  const close = () => {
    setPicked(null);
    onClose();
  };
  const send = (problemId: string, move: boolean) => {
    link.mutate(
      { problemId, move },
      {
        onSuccess: () => {
          void message.success(t('incidents.link_problem.done', { id: displayId }));
          close();
        },
        onError: (error) => {
          if (error instanceof ApiError && error.code === 'incident_has_problem' && !move) {
            markHandled(error);
            void modal.confirm({
              title: t('problems.link_incident.move_title'),
              content: t('errors.incident_has_problem', error.params),
              okText: t('problems.link_incident.move'),
              cancelText: t('actions.cancel'),
              onOk: () => {
                send(problemId, true);
              },
            });
            return;
          }
          reportError(error);
        },
      },
    );
  };
  return (
    <Modal
      open={open}
      title={t('incidents.link_problem.title', { id: displayId })}
      okText={t('incidents.link_problem.ok')}
      cancelText={t('actions.cancel')}
      okButtonProps={{ disabled: picked === null, loading: link.isPending }}
      onOk={() => {
        if (picked !== null) send(picked, false);
      }}
      onCancel={close}
      destroyOnHidden
      data-testid="inc-link-problem"
    >
      <Typography.Paragraph type="secondary">
        {t('incidents.link_problem.hint')}
      </Typography.Paragraph>
      <ProblemPicker
        exclude={[]}
        label={t('incidents.link_problem.pick')}
        testId="inc-link-problem-pick"
        onPick={setPicked}
        value={picked}
      />
    </Modal>
  );
}

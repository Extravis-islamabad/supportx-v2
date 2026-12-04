import { AppstoreAddOutlined } from '@ant-design/icons';
import { App as AntApp, Button, Form, Input, Modal, Radio, Select, Tooltip } from 'antd';
import { useState } from 'react';
import { useNavigate } from 'react-router';

import { useAppendWidget, useDashboards, type WidgetAppendInput } from '@supportx/api-client';
import { useLabels } from '@supportx/labels';
import { EmptyText, FormProblem, lengthLimit, useFormProblem } from '@supportx/ui';

const SIZES: WidgetAppendInput['size'][] = ['s', 'm', 'l'];

/**
 * Save a report as a dashboard widget (REQ-RPT-040 AC1): it lands at the bottom of a dashboard
 * you may change and shows the saved report's own numbers (the widget keeps the reference, not
 * a copy). Changes on screen are not saved, so it asks to save them first.
 */
export function AddToDashboardButton({
  reportRef,
  title,
  changed,
}: {
  /** The saved or built-in report (`builtin:<code>`); null while the report is not saved. */
  reportRef: string | null;
  title: string;
  /** The report on screen differs from what is saved: the widget shows what is saved. */
  changed: boolean;
}) {
  const t = useLabels();
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const [open, setOpen] = useState(false);
  const dashboards = useDashboards(open);
  const append = useAppendWidget();
  // Refusals (the report not found, a full dashboard) at the form; failures as the toast.
  const problem = useFormProblem();
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [target, setTarget] = useState<string | undefined>(undefined);
  const [name, setName] = useState(title);
  const [size, setSize] = useState<WidgetAppendInput['size']>('m');

  const editable = (dashboards.data?.items ?? []).filter(
    (d) => d.can_edit && !d.ref.startsWith('builtin:'),
  );
  const whyNot =
    reportRef === null || changed ? t('reports.add_to_dashboard_save_first') : undefined;

  const close = () => {
    setOpen(false);
    problem.clear();
  };
  const submit = () => {
    if (reportRef === null || target === undefined) return;
    problem.clear();
    append.mutate(
      { ref: target, key, body: { report_ref: reportRef, title: name.trim(), size } },
      {
        onSuccess: (saved) => {
          close();
          setKey(crypto.randomUUID());
          const ref = saved.dashboard.ref;
          void message.success({
            content: (
              <span data-testid="added-to-dashboard">
                {t('reports.added_to_dashboard', { name: saved.dashboard.name })}{' '}
                <Button
                  type="link"
                  size="small"
                  onClick={() => void navigate(`/dashboards/${ref}`)}
                >
                  {t('reports.open_dashboard')}
                </Button>
              </span>
            ),
          });
        },
        onError: (error) => {
          problem.show(error);
        },
      },
    );
  };

  return (
    <>
      <Tooltip title={whyNot}>
        <Button
          icon={<AppstoreAddOutlined />}
          disabled={whyNot !== undefined}
          onClick={() => {
            setName(title);
            setOpen(true);
          }}
          data-testid="report-add-to-dashboard"
        >
          {t('reports.add_to_dashboard')}
        </Button>
      </Tooltip>
      <Modal
        open={open}
        title={t('reports.add_to_dashboard_title')}
        okText={t('reports.add_to_dashboard_ok')}
        cancelText={t('reports.cancel')}
        okButtonProps={{
          disabled: target === undefined || name.trim() === '',
          loading: append.isPending,
        }}
        onCancel={close}
        onOk={submit}
        width={520}
      >
        {dashboards.isSuccess && editable.length === 0 ? (
          <EmptyText data-testid="add-to-dashboard-none">
            {t('reports.add_to_dashboard_none')}
          </EmptyText>
        ) : (
          <Form layout="vertical">
            <Form.Item label={t('reports.add_to_dashboard_which')} required>
              <Select
                value={target}
                onChange={setTarget}
                loading={dashboards.isPending}
                options={editable.map((d) => ({ value: d.ref, label: d.name }))}
                aria-label={t('reports.add_to_dashboard_which')}
                data-testid="add-to-dashboard-target"
              />
            </Form.Item>
            <Form.Item label={t('reports.add_to_dashboard_widget_title')} required>
              <Input
                value={name}
                count={lengthLimit(120)}
                onChange={(event) => {
                  setName(event.target.value);
                }}
                data-testid="add-to-dashboard-name"
              />
            </Form.Item>
            <Form.Item label={t('reports.add_to_dashboard_size')}>
              <Radio.Group
                value={size}
                onChange={(event) => {
                  setSize(event.target.value as WidgetAppendInput['size']);
                }}
                options={SIZES.map((s) => ({ value: s, label: t(`widget_size.${s}`) }))}
              />
            </Form.Item>
            <FormProblem problem={problem} />
          </Form>
        )}
      </Modal>
    </>
  );
}

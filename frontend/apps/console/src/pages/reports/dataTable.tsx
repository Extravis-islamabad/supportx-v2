import { DownOutlined, LeftOutlined, RightOutlined, TableOutlined } from '@ant-design/icons';
import { Button } from 'antd';
import { useId, useState, type ReactNode } from 'react';

import { useAppearance, useLabel } from '@supportx/ui';

/**
 * A chart's numbers as a table, behind a button (R5-UX-3; it was a bare <details> triangle).
 * The table is the screen readers' way through the chart (lane A's note): it stays in the page
 * right after the chart, hidden only while closed, and the button names it (aria-controls).
 */
export function DataTableToggle({ children }: { children: ReactNode }) {
  const t = useLabel();
  const { direction } = useAppearance();
  const [open, setOpen] = useState(false);
  const id = useId();
  const closed = direction === 'rtl' ? <LeftOutlined /> : <RightOutlined />;
  return (
    <div>
      <Button
        type="link"
        icon={<TableOutlined />}
        aria-expanded={open}
        aria-controls={id}
        onClick={() => {
          setOpen((now) => !now);
        }}
        style={{ paddingInline: 0 }}
        data-testid="report-data-table-toggle"
      >
        {t('reports.data_table')} {open ? <DownOutlined /> : closed}
      </Button>
      <div id={id} hidden={!open} data-testid="report-data-table">
        {children}
      </div>
    </div>
  );
}

import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  CloseOutlined,
  LockOutlined,
  PlusOutlined,
} from '@ant-design/icons';
import { Button, Empty, Input, List, Space, Typography } from 'antd';
import { useState } from 'react';

import type { ListColumn } from '@supportx/api-client';
import { Drawer, useLabel } from '@supportx/ui';

import { FIRST_COLUMN, MAX_COLUMNS, REQUIRED_COLUMNS } from './columns';

/**
 * Choose and order the asset list's columns (REQ-AST-047; the pattern of the incidents list's
 * chooser, REQ-INC-104). Buttons move a column, so it works from the keyboard and without
 * dragging; widths still change on the table header. The tag stays first (it is pinned at the
 * start side) and the name always shows. `catalogue` is what this person may show: money only
 * with `assets.view_financials`.
 */
export function AssetColumnChooser({
  columns,
  catalogue,
  title,
  onChange,
  onReset,
}: {
  columns: ListColumn[];
  catalogue: readonly string[];
  title: (key: string) => string;
  onChange: (columns: ListColumn[]) => void;
  /** Back to the default set (kept as an empty list). */
  onReset: () => void;
}) {
  const t = useLabel();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const chosen = new Set(columns.map((c) => c.key));
  const needle = search.trim().toLocaleLowerCase();
  const offered = catalogue
    .filter((key) => !chosen.has(key))
    .filter((key) => needle === '' || title(key).toLocaleLowerCase().includes(needle))
    .sort((a, b) => title(a).localeCompare(title(b)));
  const move = (index: number, by: -1 | 1) => {
    const next = [...columns];
    const [item] = next.splice(index, 1);
    if (item === undefined) return;
    next.splice(index + by, 0, item);
    onChange(next);
  };
  // The first column never moves, and nothing moves in front of it.
  const firstMovable = columns[0]?.key === FIRST_COLUMN ? 1 : 0;

  return (
    <>
      <Button
        onClick={() => {
          setOpen(true);
        }}
        data-testid="assets-columns"
      >
        {t('assets.columns.button')}
      </Button>
      <Drawer
        open={open}
        onClose={() => {
          setOpen(false);
        }}
        title={t('assets.columns.title')}
        // Never wider than a phone's screen (the visual matrix's 390 px).
        width="min(420px, 100vw)"
        data-testid="assets-columns-drawer"
        extra={
          <Space>
            <Button onClick={onReset} data-testid="assets-columns-reset">
              {t('assets.columns.reset')}
            </Button>
          </Space>
        }
      >
        <Typography.Title level={5}>{t('assets.columns.shown')}</Typography.Title>
        <List
          size="small"
          dataSource={columns}
          data-testid="assets-columns-shown"
          renderItem={(column, index) => {
            const name = title(column.key);
            const fixed = column.key === FIRST_COLUMN && index === 0;
            return (
              <List.Item
                data-testid={`assets-column-${column.key}`}
                actions={
                  fixed
                    ? [
                        <LockOutlined
                          key="fixed"
                          role="img"
                          aria-label={t('assets.columns.fixed', { column: name })}
                          title={t('assets.columns.fixed', { column: name })}
                        />,
                      ]
                    : [
                        <Button
                          key="up"
                          size="small"
                          type="text"
                          icon={<ArrowUpOutlined />}
                          disabled={index <= firstMovable}
                          aria-label={t('assets.columns.move_up', { column: name })}
                          title={t('assets.columns.move_up', { column: name })}
                          onClick={() => {
                            move(index, -1);
                          }}
                          data-testid={`assets-column-up-${column.key}`}
                        />,
                        <Button
                          key="down"
                          size="small"
                          type="text"
                          icon={<ArrowDownOutlined />}
                          disabled={index === columns.length - 1}
                          aria-label={t('assets.columns.move_down', { column: name })}
                          title={t('assets.columns.move_down', { column: name })}
                          onClick={() => {
                            move(index, 1);
                          }}
                          data-testid={`assets-column-down-${column.key}`}
                        />,
                        <Button
                          key="remove"
                          size="small"
                          type="text"
                          icon={<CloseOutlined />}
                          disabled={REQUIRED_COLUMNS.has(column.key)}
                          aria-label={t('assets.columns.remove', { column: name })}
                          title={
                            REQUIRED_COLUMNS.has(column.key)
                              ? t('assets.columns.required', { column: name })
                              : t('assets.columns.remove', { column: name })
                          }
                          onClick={() => {
                            onChange(columns.filter((c) => c.key !== column.key));
                          }}
                          data-testid={`assets-column-remove-${column.key}`}
                        />,
                      ]
                }
              >
                {name}
              </List.Item>
            );
          }}
        />
        <Typography.Title level={5} style={{ marginTop: 16 }}>
          {t('assets.columns.add')}
        </Typography.Title>
        <Input.Search
          allowClear
          value={search}
          placeholder={t('assets.columns.search')}
          aria-label={t('assets.columns.search')}
          onChange={(event) => {
            setSearch(event.target.value);
          }}
          data-testid="assets-columns-search"
        />
        {offered.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('assets.columns.none')} />
        ) : (
          <List
            size="small"
            dataSource={offered}
            data-testid="assets-columns-offered"
            renderItem={(key) => (
              <List.Item
                actions={[
                  <Button
                    key="add"
                    size="small"
                    icon={<PlusOutlined />}
                    disabled={columns.length >= MAX_COLUMNS}
                    aria-label={t('assets.columns.add_one', { column: title(key) })}
                    title={t('assets.columns.add_one', { column: title(key) })}
                    onClick={() => {
                      onChange([...columns, { key, width: null }]);
                    }}
                    data-testid={`assets-column-add-${key}`}
                  />,
                ]}
              >
                {title(key)}
              </List.Item>
            )}
          />
        )}
      </Drawer>
    </>
  );
}

import { EditOutlined, PlusOutlined, UpOutlined } from '@ant-design/icons';
import { Button, Typography, theme } from 'antd';
import { useEffect, useRef, useState, type MouseEvent, type ReactNode } from 'react';

import { useLabel } from '../appearance';
import { SPACE, TYPE } from '../density';

import { PropertyRow } from './RecordPage';
import { RestrictedValue } from './RestrictedValue';
import type { RestrictionKind } from './restriction';

export interface PropertyItem {
  key: string;
  label: ReactNode;
  /** The value, or its in-place editor. */
  content: ReactNode;
  /** Holds a value: shown at once. Empty ones wait behind "Add details". */
  filled: boolean;
  /** Shown even when empty (a field everybody looks for). */
  always?: boolean;
  /**
   * The person's roles withhold the value (ADR-047): the row still shows, saying so, is never
   * offered under "Add details" and never edits (`content` is not used).
   */
  restricted?: RestrictionKind;
  testId?: string;
}

/**
 * Template A's properties (D-147): only the fields that hold a value, then "Add details" for the
 * empty ones, so the panel reads as facts rather than a form full of dashes. Values edit in
 * place (EditableValue); no pencil on every row.
 */
export function PropertyList({ items, testId }: { items: PropertyItem[]; testId?: string }) {
  const t = useLabel();
  const [showEmpty, setShowEmpty] = useState(false);
  const held = (i: PropertyItem) => i.filled || i.always === true || i.restricted !== undefined;
  const shown = items.filter(held);
  const empty = items.filter((i) => !held(i));
  const row = (i: PropertyItem) => (
    <PropertyRow key={i.key} label={i.label} testId={i.testId}>
      {i.restricted === undefined ? i.content : <RestrictedValue kind={i.restricted} />}
    </PropertyRow>
  );
  return (
    <div data-testid={testId}>
      {shown.map(row)}
      {showEmpty && (
        <div data-testid={testId === undefined ? undefined : `${testId}-empty`}>
          {empty.map(row)}
        </div>
      )}
      {empty.length > 0 && (
        <Button
          type="link"
          size="small"
          icon={showEmpty ? <UpOutlined aria-hidden /> : <PlusOutlined aria-hidden />}
          aria-expanded={showEmpty}
          style={{ paddingInline: 0, marginTop: SPACE.xxs }}
          onClick={() => {
            setShowEmpty((v) => !v);
          }}
          data-testid={testId === undefined ? undefined : `${testId}-add`}
        >
          {showEmpty
            ? t('layout.properties_fewer')
            : t('layout.properties_add', { n: empty.length })}
        </Button>
      )}
    </div>
  );
}

/**
 * A value that edits on a click (template A): no pencil on every row, a hover background
 * instead. The value stays plain content, read as itself, with its links reachable (never inside
 * a role=button: lane A's #293 review, axe nested-interactive). Keyboard and screen-reader users
 * get a real "Edit <field>" button right after it, shown when it has focus. Empty values read
 * "Add".
 */
export function EditableValue({
  label,
  onEdit,
  empty = false,
  children,
  testId,
  focusTrigger = false,
  quiet = false,
}: {
  /** The field's name, for the edit button's name ("Edit Urgency"). */
  label: string;
  /**
   * No edge at rest, only on hover (A-07, Haider 12-17): a record's title reads as plain text,
   * as the service request's does, and still edits on a click. The pencil stays, so it is never
   * mistaken for read only.
   */
  quiet?: boolean;
  onEdit: () => void;
  empty?: boolean;
  children: ReactNode;
  testId?: string;
  /**
   * Focus the pencil when this shows: an editor that just closed (saved, cancelled, Esc) gives
   * focus back to where it was opened from, never to the page (lane C's #942 review).
   */
  focusTrigger?: boolean;
}) {
  const t = useLabel();
  const { token } = theme.useToken();
  const [hover, setHover] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (focusTrigger) trigger.current?.focus();
    // Only when it appears: later renders never move focus.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- on mount only, by design
  }, []);
  const click = (event: MouseEvent<HTMLDivElement>) => {
    // A link or control inside the value does its own thing (a person, a linked record).
    const target = event.target as Element;
    if (target.closest('a, button, input, [role="button"]') !== null) return;
    onEdit();
  };
  return (
    <div
      className="sx-editable"
      onClick={click}
      onMouseEnter={() => {
        setHover(true);
      }}
      onMouseLeave={() => {
        setHover(false);
      }}
      style={{
        // Hugs its value: a full-width box at rest read as an empty input (lane C, #942).
        display: 'inline-flex',
        maxWidth: '100%',
        alignItems: 'center',
        marginBlock: 1,
        gap: SPACE.xxs,
        cursor: 'pointer',
        borderRadius: token.borderRadiusSM,
        marginInline: -SPACE.xxs,
        paddingInline: SPACE.xxs,
        minHeight: 22,
        // A light edge at rest, so a value that edits never looks like a read-only one (R5-UX-13;
        // not a dotted underline, which means "has a tooltip" elsewhere); stronger on hover.
        boxShadow: hover
          ? `0 0 0 1px ${token.colorBorder}`
          : quiet
            ? undefined
            : `0 0 0 1px ${token.colorBorderSecondary}`,
        background: hover ? token.colorFillTertiary : undefined,
      }}
    >
      <span style={{ flex: 1, minWidth: 0 }}>
        {empty ? (
          <Typography.Text type="secondary" style={{ fontSize: TYPE.data }}>
            {t('layout.add_value')}
          </Typography.Text>
        ) : (
          children
        )}
      </span>
      <button
        ref={trigger}
        type="button"
        className="sx-edit-trigger"
        aria-label={t('layout.edit_field', { field: label })}
        title={t('layout.edit_field', { field: label })}
        onClick={(event) => {
          event.stopPropagation();
          onEdit();
        }}
        data-testid={testId}
        style={{ color: token.colorTextSecondary }}
      >
        <EditOutlined aria-hidden />
      </button>
    </div>
  );
}

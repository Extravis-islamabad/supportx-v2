import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { renderUi } from '../test/render';
import { ActionBar } from './ActionBar';
import { EditableValue, PropertyList } from './PropertyList';
import { sectionsBeforeProperties } from './panelOrder';
import { PropertiesPanel, RecordHeader, RecordPage } from './RecordPage';

// D-147 template A: the record page's properties, in-place editing, title and actions row.
describe('template A (record page)', () => {
  const items = [
    { key: 'site', label: 'Site', content: 'Lahore', filled: true },
    { key: 'urgency', label: 'Urgency', content: 'Add', filled: false },
    { key: 'impact', label: 'Impact', content: 'Add', filled: false },
    { key: 'group', label: 'Group', content: 'None', filled: false, always: true },
  ];

  it('shows filled fields at once and the empty ones behind Add details', () => {
    renderUi(<PropertyList items={items} testId="props" />);
    expect(screen.getByText('Site')).toBeTruthy();
    expect(screen.getByText('Group')).toBeTruthy(); // always shown
    expect(screen.queryByText('Urgency')).toBeNull();
    const add = screen.getByTestId('props-add');
    expect(add.textContent).toContain('2');
    expect(add.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(add);
    expect(screen.getByText('Urgency')).toBeTruthy();
    expect(screen.getByText('Impact')).toBeTruthy();
    expect(screen.getByTestId('props-add').getAttribute('aria-expanded')).toBe('true');
  });

  it('has no Add details when every field is filled', () => {
    renderUi(<PropertyList items={items.slice(0, 1)} testId="props" />);
    expect(screen.queryByTestId('props-add')).toBeNull();
  });

  it('edits a value on a click, or with its own Edit button, never inside a role=button', () => {
    const onEdit = vi.fn();
    renderUi(
      <EditableValue label="Requester" onEdit={onEdit} testId="edit-requester">
        <span>Saad</span> <a href="/people/1">profile</a>
      </EditableValue>,
    );
    const button = screen.getByTestId('edit-requester');
    expect(button.tagName).toBe('BUTTON');
    expect(button.getAttribute('aria-label')).toBe('Edit Requester');
    const value = screen.getByText('Saad');
    expect(value.closest('[role="button"]')).toBeNull(); // the value reads as itself
    fireEvent.click(value);
    fireEvent.click(button);
    expect(onEdit).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByText('profile')); // the link inside does its own thing
    expect(onEdit).toHaveBeenCalledTimes(2);
  });

  it('reads "Add" for an empty value', () => {
    renderUi(
      <EditableValue label="Impact" onEdit={() => undefined} empty testId="edit-impact">
        {null}
      </EditableValue>,
    );
    expect(screen.getByText('Add')).toBeTruthy();
  });

  it('copies the ID, but not a stand-in such as "No tag"', () => {
    const view = renderUi(
      <RecordHeader displayId="INC-1" title="Printer down" testIds={{ id: 'id' }} />,
    );
    expect(screen.getByTestId('id').querySelector('.ant-typography-copy')).not.toBeNull();
    view.unmount();
    renderUi(
      <RecordHeader displayId="No tag" copyable={false} title="Laptop" testIds={{ id: 'id' }} />,
    );
    expect(screen.getByTestId('id').querySelector('.ant-typography-copy')).toBeNull();
  });

  it('lets a screen wrap the title (to edit it in place)', () => {
    renderUi(
      <RecordHeader
        displayId="INC-1"
        title="Printer down"
        testIds={{ title: 'heading' }}
        renderTitle={(shown) => <div data-testid="wrapped">{shown}</div>}
      />,
    );
    expect(screen.getByTestId('wrapped').contains(screen.getByTestId('heading'))).toBe(true);
  });

  it('puts the lead (presence, Follow) on the actions row, before the buttons', () => {
    renderUi(
      <ActionBar
        testId="bar"
        lead={<button type="button">Follow</button>}
        actions={[
          { key: 'reply', label: 'Reply', allowed: true, primary: true, onClick: () => undefined },
        ]}
      />,
    );
    const bar = screen.getByTestId('bar');
    const buttons = [...bar.querySelectorAll('button')].map((b) => b.textContent);
    expect(buttons[0]).toBe('Follow');
    expect(buttons[1]).toBe('Reply');
  });
});

describe('the record page card', () => {
  it("leaves room under every tab's last item, never content on the card's bottom edge", () => {
    // Haider, 2026-12-11: a conversation's last message touched the tabs card's bottom border.
    renderUi(
      <RecordPage header={<h1>INC-82</h1>} panel={<div />}>
        <div data-testid="last-message">The last message</div>
      </RecordPage>,
    );
    const tabsCard = screen.getByTestId('record-tabs-card');
    expect(tabsCard.style.paddingBottom).toBe('16px');
    expect(tabsCard.contains(screen.getByTestId('last-message'))).toBe(true);
  });
});

describe('panel order (V-13)', () => {
  const card = (key: string, bare = false) => ({ key, title: key, children: null, bare });
  it('names a carded section that comes before Properties; a bare summary may lead', () => {
    expect(
      sectionsBeforeProperties([card('summary', true), card('properties'), card('sla')]),
    ).toEqual([]);
    expect(sectionsBeforeProperties([card('requester'), card('properties')])).toEqual([
      'requester',
    ]);
    // The status and service level card leads on purpose (QA 12-12).
    expect(sectionsBeforeProperties([card('status'), card('properties')])).toEqual([]);
    // A panel without Properties (a release's own cards) has no such rule.
    expect(sectionsBeforeProperties([card('release'), card('schedule')])).toEqual([]);
  });
});

// QA 12-12: a section given `open` folds; its title is a real button that says whether it is open.
describe('a foldable panel section', () => {
  it('starts folded with open: false and opens on its title button', () => {
    renderUi(
      <PropertiesPanel
        sections={[
          {
            key: 'sla',
            title: 'Service level details',
            open: false,
            testId: 'sla',
            children: 'Body',
          },
          { key: 'properties', title: 'Properties', testId: 'props', children: 'Fields' },
        ]}
      />,
    );
    const toggle = screen.getByTestId('sla-toggle');
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByTestId('sla')).toBeNull();
    fireEvent.click(toggle);
    expect(screen.getByTestId('sla-toggle').getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByTestId('sla').textContent).toBe('Body');
    // A section without `open` is a plain card, with no toggle.
    expect(screen.queryByTestId('props-toggle')).toBeNull();
    expect(screen.getByTestId('props').textContent).toBe('Fields');
  });
});

/** The editable value's box around `text`. */
function boxOf(text: string): HTMLElement {
  const box = screen.getByText(text).closest<HTMLElement>('.sx-editable');
  if (box === null) throw new Error(`no editable box around ${text}`);
  return box;
}

describe('EditableValue quiet (A-07)', () => {
  it('has no edge at rest, one on hover, and still edits on a click', () => {
    const onEdit = vi.fn();
    renderUi(
      <EditableValue quiet label="Subject" onEdit={onEdit} testId="title">
        <span>Printer jams</span>
      </EditableValue>,
    );
    const box = boxOf('Printer jams');
    expect(box.style.boxShadow).toBe('');
    fireEvent.mouseEnter(box);
    expect(box.style.boxShadow).not.toBe('');
    fireEvent.click(screen.getByText('Printer jams'));
    expect(onEdit).toHaveBeenCalledTimes(1);
  });

  it('a normal value keeps its light edge at rest (R5-UX-13)', () => {
    renderUi(
      <EditableValue label="Urgency" onEdit={() => undefined}>
        <span>High</span>
      </EditableValue>,
    );
    const box = boxOf('High');
    expect(box.style.boxShadow).not.toBe('');
  });
});

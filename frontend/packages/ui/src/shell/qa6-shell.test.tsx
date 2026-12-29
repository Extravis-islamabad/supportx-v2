import { App, Button } from 'antd';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { fakeSession } from '@supportx/api-client/testing';

import { AppearanceProvider } from '../AppearanceProvider';
import { AppHeader } from './AppHeader';
import { headerRole } from './headerRole';

// Full QA 2026-11-06, shell findings.

const t = (key: string) => key;

describe('QA6-SH-01: the top bar names the role, not the user type', () => {
  it('shows the most senior system role the person holds', () => {
    expect(headerRole(t, { roles: ['technician', 'tenant_admin'], user_type: 'technician' })).toBe(
      'role.tenant_admin',
    );
    expect(headerRole(t, { roles: ['technician'], user_type: 'technician' })).toBe(
      'role.technician',
    );
  });

  it('falls back to the user type when the person holds only custom roles', () => {
    expect(headerRole(t, { roles: ['night_shift'], user_type: 'technician' })).toBe(
      'user_type.technician',
    );
  });

  it('reads "Tenant administrator" for an admin in the header', () => {
    const session = fakeSession({ roles: ['technician', 'tenant_admin'] });
    render(
      <AppearanceProvider>
        <AppHeader appName="app.console.name" session={session} onLogout={() => undefined} />
      </AppearanceProvider>,
    );
    expect(screen.getByTestId('user-role').textContent).toBe('Tenant administrator');
  });

  it('QA-BID-006 (H1): the job title on the profile wins, isolated; a blank one falls back', () => {
    const user = { roles: ['technician', 'tenant_admin'], user_type: 'technician' };
    expect(headerRole(t, { ...user, job_title: '  Finance controller ' })).toBe(
      '\u2068Finance controller\u2069',
    );
    expect(headerRole(t, { ...user, job_title: '   ' })).toBe('role.tenant_admin');
    expect(headerRole(t, { ...user, job_title: null })).toBe('role.tenant_admin');
    // An Urdu title stays whole inside an English label (and the reverse).
    expect(`${headerRole(t, { ...user, job_title: 'مالیاتی کنٹرولر' })} · approver`).toBe(
      '\u2068مالیاتی کنٹرولر\u2069 · approver',
    );
  });

  it('QA-BID-006 (H1): the header shows the title, a long one cut with the whole on hover', () => {
    const long = 'Senior finance controller, treasury and procurement oversight, head office';
    const session = fakeSession({ roles: ['technician'] }, {});
    session.user = { ...session.user, job_title: long };
    render(
      <AppearanceProvider>
        <AppHeader appName="app.console.name" session={session} onLogout={() => undefined} />
      </AppearanceProvider>,
    );
    const role = screen.getByTestId('user-role');
    expect(role.textContent).toContain('Senior finance controller');
    expect(role.textContent).not.toContain('Technician');
    expect(role.className).toContain('ellipsis');
  });

  it('QA 12-13 C-17: the top bar stays in view while the page scrolls', () => {
    render(
      <AppearanceProvider>
        <AppHeader appName="app.console.name" session={fakeSession()} onLogout={() => undefined} />
      </AppearanceProvider>,
    );
    const bar = screen.getByRole('banner');
    expect(bar.style.position).toBe('sticky');
    expect(bar.style.top).toBe('0px');
  });
});

function Notify() {
  const { notification } = App.useApp();
  return (
    <Button
      onClick={() => {
        notification.error({ message: 'Authors cannot approve' });
      }}
    >
      notify
    </Button>
  );
}

describe('QA6-SH-02: error notifications open below the top bar', () => {
  it('places them under the 56 px header, as messages are (#204)', async () => {
    render(
      <AppearanceProvider>
        <Notify />
      </AppearanceProvider>,
    );
    fireEvent.click(screen.getByText('notify'));
    await waitFor(() => {
      const box = document.querySelector<HTMLElement>('.ant-notification');
      expect(box?.style.top).toBe('64px');
    });
  });
});

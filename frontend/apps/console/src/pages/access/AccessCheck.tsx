import { Button } from 'antd';
import { useState, type ReactNode } from 'react';

import type { ExplainableType } from '@supportx/api-client';
import { useAccess, useLabel, type RecordAction } from '@supportx/ui';

import { AccessCheckDrawer } from './AccessCheckDrawer';

export interface AccessCheck {
  /** The More-menu item ("Check someone's access"); null without `roles.manage`. */
  action: RecordAction | null;
  /** The same as a plain button, for pages without a More menu (changes, releases). */
  button: ReactNode;
  /** The drawer, mounted only while open. */
  drawer: ReactNode;
}

/**
 * ADM-024 (C): "Check someone's access" on a record (REQ-ADM-024). For admins with
 * `roles.manage` only: technicians see nothing new. The drawer asks the server's own verdict
 * ((B)'s endpoint) and names roles, groups, permissions and field labels, never a record value.
 */
export function useAccessCheck(type: ExplainableType, recordId: string): AccessCheck {
  const t = useLabel();
  const { can } = useAccess();
  const [open, setOpen] = useState(false);
  if (!can('roles.manage')) return { action: null, button: null, drawer: null };
  const label = t('access_explain.check_action');
  const onClick = () => {
    setOpen(true);
  };
  return {
    action: { key: 'check_access', label, allowed: true, onClick, testId: 'op-check-access' },
    button: (
      <Button onClick={onClick} data-testid="op-check-access">
        {label}
      </Button>
    ),
    drawer: open ? (
      <AccessCheckDrawer
        type={type}
        recordId={recordId}
        onClose={() => {
          setOpen(false);
        }}
      />
    ) : null,
  };
}

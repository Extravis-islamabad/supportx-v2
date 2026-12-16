import { useNavigate } from 'react-router';

import { NoAccess, useAccess, usePageCrumbs, useLabel } from '@supportx/ui';

import { ContractFormDrawer } from './ContractForm';
import { ContractsPage } from './ContractsPage';

/** A new contract (REQ-CON-001): the form over the list, which it opens on when saved. */
export function NewContractPage() {
  const t = useLabel();
  const navigate = useNavigate();
  const { can } = useAccess();
  usePageCrumbs([
    { label: t('nav.contracts'), path: '/assets/contracts' },
    { label: t('contract.action.new') },
  ]);
  if (!can('contracts.create')) return <NoAccess titleKey="nav.contracts" />;
  return (
    <>
      <ContractsPage />
      <ContractFormDrawer
        onClose={() => void navigate('/assets/contracts')}
        onCreated={(made) => void navigate(`/assets/contracts/${made.id}`, { replace: true })}
      />
    </>
  );
}

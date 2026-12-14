import {
  AppstoreOutlined,
  ApartmentOutlined,
  ClusterOutlined,
  CloudServerOutlined,
  DatabaseOutlined,
  DeploymentUnitOutlined,
  HddOutlined,
  LaptopOutlined,
  PrinterOutlined,
} from '@ant-design/icons';
import type { ReactNode } from 'react';

import type { CiType } from '@supportx/api-client';

// The built-in types' icon codes (cmdb domain BUILT_IN_TYPES), each drawn here. A tenant's own
// type without a drawn code takes its parent's icon, so a "Blade server" under Server still
// looks like a server; with none up the tree, the general CI icon.
const DRAWN: Partial<Record<string, ReactNode>> = {
  service: <ApartmentOutlined />,
  app: <AppstoreOutlined />,
  database: <DatabaseOutlined />,
  hardware: <HddOutlined />,
  server: <CloudServerOutlined />,
  laptop: <LaptopOutlined />,
  network: <ClusterOutlined />,
  printer: <PrinterOutlined />,
};

function drawnFor(types: readonly CiType[], typeId: string): ReactNode {
  const byId = new Map(types.map((x) => [x.id, x]));
  let current = byId.get(typeId);
  for (let depth = 0; current !== undefined && depth < 20; depth += 1) {
    const drawn = current.icon == null ? undefined : DRAWN[current.icon];
    if (drawn !== undefined) return drawn;
    current = current.parent_id == null ? undefined : byId.get(current.parent_id);
  }
  return <DeploymentUnitOutlined />;
}

/** A CI type's icon (R5-UX-30): decoration only (aria-hidden), the type's name is the text. */
export function CiTypeIcon({ types, typeId }: { types: readonly CiType[]; typeId: string }) {
  return (
    <span aria-hidden data-testid="ci-type-icon" style={{ display: 'inline-flex' }}>
      {drawnFor(types, typeId)}
    </span>
  );
}

import { Flex, Segmented } from 'antd';
import { Navigate, useNavigate, useParams, useSearchParams } from 'react-router';

import { NoAccess, PageHeader, SectionNav, useLabel } from '@supportx/ui';

import { AutomationTypeContext, useAutomationAccess, type AutomationType } from './automationTypes';
import { BusinessRulesTab } from './BusinessRulesTab';
import { RoutingTab } from './RoutingTab';
import { RunLogTab } from './RunLogTab';
import { TransitionsTab } from './TransitionsTab';
import { TriggersTab } from './TriggersTab';

const SECTIONS = ['business-rules', 'triggers', 'routing', 'transitions', 'run-log'] as const;
type Section = (typeof SECTIONS)[number];

/**
 * Admin › Automation (WP-029; ADR-035; WP-048a S3): business rules, triggers, routing and
 * auto-assignment, transition settings and the run log, for every R1 record type the person may
 * open (REQ-RUL-008): `automation.view` or `automation.manage` for every type, an area right
 * (`incidents.manage_automation`, ...) for its own (REQ-RUL-031). The type is in the address
 * (`?type=`), so a failing-rule notice opens the right one. Its own admin section: the incident
 * settings tab bar has no room left (axe, overflow at 1280 px).
 */
export function AutomationPage() {
  const t = useLabel();
  const navigate = useNavigate();
  const { section } = useParams();
  const [params, setParams] = useSearchParams();
  const { types } = useAutomationAccess();
  const first = types[0];
  if (first === undefined) return <NoAccess titleKey="nav.admin_automation" />;
  if (section === undefined || !(SECTIONS as readonly string[]).includes(section)) {
    return <Navigate to={`/admin/automation/business-rules?${params.toString()}`} replace />;
  }
  const asked = params.get('type');
  const recordType: AutomationType = types.find((code) => code === asked) ?? first;
  const current = section as Section;
  return (
    // minWidth 0: the tab bar fits the screen and folds the rest into "more" (as Incidents).
    <Flex vertical gap={8} style={{ minWidth: 0 }}>
      <PageHeader level={2} title={t('automation.page_title')} />
      {types.length > 1 && (
        <Segmented<AutomationType>
          aria-label={t('automation.type_picker')}
          value={recordType}
          options={types.map((code) => ({ value: code, label: t(`work_item_type.${code}`) }))}
          onChange={(code) => {
            // Another type: its own rules; a rule filter from a notice does not carry over.
            setParams({ type: code }, { replace: true });
          }}
          data-testid="automation-type"
        />
      )}
      <SectionNav
        label={t('automation.page_title')}
        active={current}
        onNavigate={(path) => void navigate(path)}
        items={SECTIONS.map((key) => ({
          key,
          label: t(`settings.section.${key}`),
          path: `/admin/automation/${key}?type=${recordType}`,
        }))}
        testId="automation-sections"
      />
      <AutomationTypeContext.Provider value={recordType}>
        {current === 'business-rules' && <BusinessRulesTab />}
        {current === 'triggers' && <TriggersTab recordType={recordType} />}
        {current === 'routing' && <RoutingTab />}
        {current === 'transitions' && <TransitionsTab />}
        {current === 'run-log' && <RunLogTab />}
      </AutomationTypeContext.Provider>
    </Flex>
  );
}

// The settings layout (QA6S-SHELL-01..10, docs: the settings QA report's proposal).
export { EditDialog, EditDrawer } from './EditDrawer';
export {
  NavigationGuardContext,
  useReportUnsaved,
  type LeaveRule,
  type LeaveWording,
  type UnsavedRegistry,
} from './navigationGuard';
export { FormErrorSummary, type FieldProblem } from './FormErrorSummary';
export { RowActions, type RowAction } from './RowActions';
export {
  SettingsPageHeader,
  type SettingsAction,
  type SettingsPageHeaderProps,
} from './SettingsPageHeader';
export { SettingsCard } from './SettingsCard';
export { useSettingsDraft, type SettingsDraft } from './useSettingsDraft';
export { StickySaveBar, type StickySaveBarProps } from './StickySaveBar';
export { TranslatedField, type TranslatedValue } from './TranslatedField';
export { ServiceRolesSection } from './ServiceRolesSection';
export { serviceRoleName } from './serviceRoles';

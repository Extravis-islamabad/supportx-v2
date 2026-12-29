// Most senior first: the header names the role that best says what the person may do (QA6-SH-01:
// it showed the user type, so a tenant admin read "Technician").
const HEADER_ROLES = [
  'tenant_admin',
  'security_admin',
  'service_desk_manager',
  'site_admin',
  'knowledge_manager',
  'problem_manager',
  'auditor',
  'report_viewer',
  'technician',
  'requester',
] as const;

/**
 * What the top bar says the signed-in person does: their job title when their profile has one
 * (QA-BID-006, Haider's H1: "Finance controller", not "Technician"), else their most senior
 * built-in role, else their user type (custom roles only). A title is free text in any script, so
 * it comes back isolated (FSI…PDI): it stays whole in right-to-left text and inside another label
 * ("Finance controller · approver" in the portal).
 */
export function headerRole(
  t: (key: string) => string,
  user: { roles?: readonly string[]; user_type: string; job_title?: string | null },
): string {
  const title = user.job_title?.trim();
  if (title) return `\u2068${title}\u2069`;
  const held = new Set(user.roles ?? []);
  const role = HEADER_ROLES.find((key) => held.has(key));
  return role === undefined ? t(`user_type.${user.user_type}`) : t(`role.${role}`);
}

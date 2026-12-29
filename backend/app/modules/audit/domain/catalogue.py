"""What the audit log records: actions, categories, outcomes, actor types (REQ-AUD-002, 003).

Every action is a stable lowercase code with labels in en/ar/ur (`audit.action.<code>`); the UI
never shows the code itself. New privileged routes add their action here and mark the route
with `audited(...)` (an architecture test fails otherwise).
"""

from dataclasses import dataclass
from enum import StrEnum

from app.modules.audit.domain.lifecycle import RECORD_TYPES


class AuditCategory(StrEnum):
    """Groups of actions, used in filters and for the read-logging switches."""

    SESSION = "session"
    ACCESS = "access"
    ORGANISATION = "organisation"
    CONFIGURATION = "configuration"
    RECORDS = "records"
    SECURITY = "security"
    DATA = "data"
    LICENCE = "licence"
    READS = "reads"


class AuditOutcome(StrEnum):
    """Done, refused (permission, licence, read-only, step-up) or failed (validation, error)."""

    DONE = "done"
    REFUSED = "refused"
    FAILED = "failed"


class AuditActorType(StrEnum):
    """Who acted. Only `person` has a user ID; the others name the kind of actor."""

    PERSON = "person"
    SERVICE_ACCOUNT = "service_account"
    API_KEY = "api_key"
    AI_AGENT = "ai_agent"
    AUTOMATION = "automation"
    SYSTEM = "system"
    VENDOR_SUPPORT = "vendor_support"


class AuditClient(StrEnum):
    """Where the request came from."""

    CONSOLE = "console"
    PORTAL = "portal"
    MOBILE = "mobile"
    API = "api"
    WORKER = "worker"


class ReadCategory(StrEnum):
    """Kinds of sensitive reads that can be logged (REQ-AUD-004). Defaults in DEFAULT_READS."""

    AUDIT_LOG = "audit_log"
    ACCESS_INFORMATION = "access_information"
    SECURITY_SETTINGS = "security_settings"
    SECRETS = "secrets"
    EXPORTS = "exports"


# On for every new tenant; an admin can switch any of them off except the audit log itself.
DEFAULT_READS: frozenset[ReadCategory] = frozenset(ReadCategory)
ALWAYS_LOGGED_READS: frozenset[ReadCategory] = frozenset({ReadCategory.AUDIT_LOG})


@dataclass(frozen=True)
class Action:
    """One kind of audited action."""

    code: str
    category: AuditCategory
    module: str


def _actions(*items: tuple[str, AuditCategory, str]) -> dict[str, Action]:
    return {code: Action(code, category, module) for code, category, module in items}


ACTIONS: dict[str, Action] = _actions(
    # sign-in and session (failed sign-ins, MFA and password resets come with WP-039)
    ("session.signed_in", AuditCategory.SESSION, "identity_access"),
    ("session.quick_sign_in", AuditCategory.SESSION, "identity_access"),  # dev only (D-151)
    ("session.signed_out", AuditCategory.SESSION, "identity_access"),
    ("session.tenant_switched", AuditCategory.SESSION, "identity_access"),
    ("session.ended", AuditCategory.SESSION, "identity_access"),  # one session ended from a list
    ("session.ended_others", AuditCategory.SESSION, "identity_access"),  # sign out everywhere else
    ("session.confirmed", AuditCategory.SESSION, "identity_access"),  # confirmed it's them again
    # Keycloak's own session, ended in the background after a sign-out it missed (ADR-051)
    ("session.keycloak_ended", AuditCategory.SESSION, "identity_access"),
    # roles and access
    ("role.created", AuditCategory.ACCESS, "identity_access"),
    ("role.updated", AuditCategory.ACCESS, "identity_access"),
    ("role.deleted", AuditCategory.ACCESS, "identity_access"),
    ("user.role_assigned", AuditCategory.ACCESS, "identity_access"),
    ("user.role_removed", AuditCategory.ACCESS, "identity_access"),
    ("role.group_added", AuditCategory.ACCESS, "identity_access"),
    ("role.group_removed", AuditCategory.ACCESS, "identity_access"),
    ("role.field_access_changed", AuditCategory.ACCESS, "identity_access"),  # ADR-047
    ("role.resource_access_changed", AuditCategory.ACCESS, "identity_access"),  # ADR-053
    # access that follows a person's directory or identity provider groups (WP-057 S5c)
    ("user.role_mapped", AuditCategory.ACCESS, "identity_access"),
    ("user.access_explained", AuditCategory.ACCESS, "identity_access"),  # ADM-024
    ("group.member_mapped", AuditCategory.ACCESS, "identity_access"),
    ("idp_group_mapping.created", AuditCategory.ACCESS, "identity_access"),
    ("idp_group_mapping.changed", AuditCategory.ACCESS, "identity_access"),
    ("idp_group_mapping.removed", AuditCategory.ACCESS, "identity_access"),
    ("idp_group_mapping.kept_last_admin", AuditCategory.ACCESS, "identity_access"),
    ("idp_group_mapping.privileged_opt_in_changed", AuditCategory.ACCESS, "identity_access"),
    ("organization.settings_changed", AuditCategory.CONFIGURATION, "organization"),
    ("user.preferences_changed", AuditCategory.ACCESS, "identity_access"),
    ("user.contact_changed", AuditCategory.ACCESS, "identity_access"),  # WP-028, REQ-PRT-013
    # API keys (WP-041, D-128): made, revoked, refused (address not allowed), the tenant's rules
    ("api_key.created", AuditCategory.SECURITY, "identity_access"),
    ("api_key.revoked", AuditCategory.SECURITY, "identity_access"),
    ("api_key.refused", AuditCategory.SECURITY, "identity_access"),
    ("support_grant.request_refused", AuditCategory.SECURITY, "identity_access"),  # S4c-1
    ("identity_access.support_grant_created", AuditCategory.SECURITY, "identity_access"),
    # PRT-032 (D-143): previews of the portal as a person, as the admin.
    ("identity_access.preview_started", AuditCategory.SECURITY, "identity_access"),
    ("identity_access.preview_claimed", AuditCategory.SECURITY, "identity_access"),
    ("identity_access.preview_ended", AuditCategory.SECURITY, "identity_access"),
    ("identity_access.support_grant_extended", AuditCategory.SECURITY, "identity_access"),
    ("identity_access.support_grant_revoked", AuditCategory.SECURITY, "identity_access"),
    ("identity_access.vendor_support_setting_changed", AuditCategory.SECURITY, "identity_access"),
    ("identity_access.support_link_resent", AuditCategory.SECURITY, "identity_access"),
    ("support_grant.link_opened", AuditCategory.SECURITY, "identity_access"),
    ("support_grant.link_expired", AuditCategory.SECURITY, "identity_access"),
    ("support_grant.first_used", AuditCategory.SECURITY, "identity_access"),
    ("support_grant.ended", AuditCategory.SECURITY, "identity_access"),
    ("support_grant.account_removed", AuditCategory.SECURITY, "identity_access"),
    ("support_grant.account_removal_failed", AuditCategory.SECURITY, "identity_access"),
    ("api_key.settings_changed", AuditCategory.SECURITY, "identity_access"),
    # D-177: an existing account first signs in through an identity provider (a link).
    ("identity_provider.account_linked", AuditCategory.SECURITY, "identity_access"),
    # the installation's sign-in key ring (D-162, ADR-048): written by the system at start-up
    ("security.session_key_rotated", AuditCategory.SECURITY, "identity_access"),
    ("security.session_key_retired", AuditCategory.SECURITY, "identity_access"),
    # automation (WP-029)
    ("automation.rule_created", AuditCategory.CONFIGURATION, "automation"),
    ("automation.rule_changed", AuditCategory.CONFIGURATION, "automation"),
    ("automation.rule_deleted", AuditCategory.CONFIGURATION, "automation"),
    ("automation.rule_restored", AuditCategory.CONFIGURATION, "automation"),  # REQ-RUL-026
    ("automation.rules_reordered", AuditCategory.CONFIGURATION, "automation"),
    ("automation.trigger_created", AuditCategory.CONFIGURATION, "automation"),
    ("automation.trigger_changed", AuditCategory.CONFIGURATION, "automation"),
    ("automation.trigger_deleted", AuditCategory.CONFIGURATION, "automation"),
    ("automation.trigger_restored", AuditCategory.CONFIGURATION, "automation"),  # REQ-RUL-026
    ("automation.triggers_reordered", AuditCategory.CONFIGURATION, "automation"),
    ("automation.transition_saved", AuditCategory.CONFIGURATION, "automation"),
    # workflows on a record (WP-048b S3a; REQ-WF-026)
    ("automation.workflow_stopped", AuditCategory.RECORDS, "automation"),
    ("automation.workflow_restarted", AuditCategory.RECORDS, "automation"),
    ("automation.workflow_retried", AuditCategory.RECORDS, "automation"),
    ("automation.workflow_skipped", AuditCategory.RECORDS, "automation"),  # WP-048b S5
    ("automation.workflow_job_queued", AuditCategory.RECORDS, "automation"),  # bulk (S3b)
    ("automation.workflow_copied", AuditCategory.CONFIGURATION, "automation"),  # S3d
    # §8: every privileged workflow change (the coordinator, 2026-12-09; REQ-RUL-026 AC3).
    ("automation.workflow_created", AuditCategory.CONFIGURATION, "automation"),
    ("automation.workflow_draft_saved", AuditCategory.CONFIGURATION, "automation"),
    ("automation.workflow_published", AuditCategory.CONFIGURATION, "automation"),
    ("automation.workflow_start_templates_changed", AuditCategory.CONFIGURATION, "automation"),
    ("automation.workflow_enabled_changed", AuditCategory.CONFIGURATION, "automation"),
    ("automation.workflow_imported", AuditCategory.CONFIGURATION, "automation"),
    ("automation.workflow_exported", AuditCategory.DATA, "automation"),
    ("automation.workflow_deleted", AuditCategory.CONFIGURATION, "automation"),
    # A role given to or taken from a workflow's run-as identity (ADR-043 §6): access, as for
    # a person's role.
    ("automation.workflow_run_as_role_added", AuditCategory.ACCESS, "automation"),
    ("automation.workflow_run_as_role_removed", AuditCategory.ACCESS, "automation"),
    # A test run's one live call (S3e): who, which node, which record (the route's details).
    ("automation.workflow_test_live_call", AuditCategory.RECORDS, "automation"),
    ("automation.transition_reset", AuditCategory.CONFIGURATION, "automation"),
    ("automation.routing_created", AuditCategory.CONFIGURATION, "automation"),
    ("automation.routing_changed", AuditCategory.CONFIGURATION, "automation"),
    ("automation.routing_deleted", AuditCategory.CONFIGURATION, "automation"),
    ("automation.routing_restored", AuditCategory.CONFIGURATION, "automation"),  # REQ-RUL-026
    ("automation.routing_reordered", AuditCategory.CONFIGURATION, "automation"),
    ("automation.routing_settings_changed", AuditCategory.CONFIGURATION, "automation"),
    ("automation.assignment_changed", AuditCategory.CONFIGURATION, "automation"),
    ("automation.availability_changed", AuditCategory.ACCESS, "automation"),
    # SLA set-up (WP-025)
    ("sla.calendar_created", AuditCategory.CONFIGURATION, "sla"),
    ("sla.calendar_changed", AuditCategory.CONFIGURATION, "sla"),
    ("sla.calendar_deleted", AuditCategory.CONFIGURATION, "sla"),
    ("sla.special_hours_changed", AuditCategory.CONFIGURATION, "sla"),
    ("sla.holiday_list_created", AuditCategory.CONFIGURATION, "sla"),
    ("sla.holiday_list_changed", AuditCategory.CONFIGURATION, "sla"),
    ("sla.holiday_list_deleted", AuditCategory.CONFIGURATION, "sla"),
    ("sla.holidays_changed", AuditCategory.CONFIGURATION, "sla"),
    ("sla.holidays_imported", AuditCategory.CONFIGURATION, "sla"),
    ("sla.holidays_copied", AuditCategory.CONFIGURATION, "sla"),
    ("sla.policy_created", AuditCategory.CONFIGURATION, "sla"),
    ("sla.policy_changed", AuditCategory.CONFIGURATION, "sla"),
    ("sla.policy_reapplied", AuditCategory.CONFIGURATION, "sla"),  # REQ-SLA-031
    ("sla.policy_deleted", AuditCategory.CONFIGURATION, "sla"),
    ("sla.policy_restored", AuditCategory.CONFIGURATION, "sla"),  # REQ-RUL-026
    ("sla.policies_reordered", AuditCategory.CONFIGURATION, "sla"),
    ("sla.settings_changed", AuditCategory.CONFIGURATION, "sla"),
    ("sla.site_mode_changed", AuditCategory.CONFIGURATION, "sla"),  # REQ-SLA-007
    ("sla.breach_reason_added", AuditCategory.CONFIGURATION, "sla"),  # REQ-SLA-021
    ("sla.breach_reason_changed", AuditCategory.CONFIGURATION, "sla"),
    ("sla.tenant_settings_changed", AuditCategory.CONFIGURATION, "sla"),  # REQ-SLA-026 switch
    ("sla.breach_reason_given", AuditCategory.CONFIGURATION, "sla"),  # REQ-SLA-021
    # people (WP-021)
    ("user.created", AuditCategory.ACCESS, "identity_access"),
    ("user.changed", AuditCategory.ACCESS, "identity_access"),
    ("user.type_changed", AuditCategory.ACCESS, "identity_access"),
    # a person's cost per hour (REQ-INC-068): old and new rate and start in the details
    ("user.cost_rate_changed", AuditCategory.ACCESS, "identity_access"),
    # D-164: every view of a person's rates is audited too (the worklog cost snapshot is not).
    ("user.cost_rate_viewed", AuditCategory.ACCESS, "identity_access"),
    ("user.sign_in_changed", AuditCategory.ACCESS, "identity_access"),
    ("user.deactivated", AuditCategory.ACCESS, "identity_access"),
    ("user.reactivated", AuditCategory.ACCESS, "identity_access"),
    # D-209 "Disable in SupportX now": the block, its lifting, and its Keycloak sign-outs (the
    # first failure only; the retries are not audited again)
    ("user.sign_in_blocked", AuditCategory.ACCESS, "identity_access"),
    ("user.sign_in_unblocked", AuditCategory.ACCESS, "identity_access"),
    ("user.sign_in_block_sessions_ended", AuditCategory.SESSION, "identity_access"),
    ("user.sign_in_block_sessions_failed", AuditCategory.SESSION, "identity_access"),
    ("people.import_started", AuditCategory.ACCESS, "identity_access"),
    ("access.settings_changed", AuditCategory.ACCESS, "identity_access"),
    # GDPR person erasure and legal hold (D-171, ADR-052): every step, with the reason
    ("person.legal_hold_set", AuditCategory.DATA, "identity_access"),
    ("person.legal_hold_lifted", AuditCategory.DATA, "identity_access"),
    ("person.legal_hold_viewed", AuditCategory.DATA, "identity_access"),
    ("person.erasure_requested", AuditCategory.DATA, "identity_access"),
    ("person.erasure_approved", AuditCategory.DATA, "identity_access"),
    ("person.erasure_rejected", AuditCategory.DATA, "identity_access"),
    ("person.erasure_expired", AuditCategory.DATA, "identity_access"),
    ("person.erasure_completed", AuditCategory.DATA, "identity_access"),
    ("person.erasure_failed", AuditCategory.DATA, "identity_access"),
    # one per uploaded file the admin chose to keep (D-171 b), with the admin's reason
    ("person.erasure_file_kept", AuditCategory.DATA, "identity_access"),
    # the mentions report (S1b, D-171 a): reviewed, each passage viewed, each mention redacted
    ("person.erasure_report_reviewed", AuditCategory.DATA, "identity_access"),
    ("person.erasure_mention_viewed", AuditCategory.DATA, "identity_access"),
    ("person.uploads_listed", AuditCategory.DATA, "identity_access"),
    ("person.erasure_mention_redacted", AuditCategory.DATA, "identity_access"),
    # organisation
    ("site.created", AuditCategory.ORGANISATION, "organization"),
    ("site.renamed", AuditCategory.ORGANISATION, "organization"),
    ("site.member_added", AuditCategory.ORGANISATION, "organization"),
    ("site.member_removed", AuditCategory.ORGANISATION, "organization"),
    ("group.created", AuditCategory.ORGANISATION, "organization"),
    ("group.renamed", AuditCategory.ORGANISATION, "organization"),
    ("group.member_added", AuditCategory.ORGANISATION, "organization"),
    ("group.member_removed", AuditCategory.ORGANISATION, "organization"),
    # WP-021: details, inactive, removal; departments and desks.
    ("site.changed", AuditCategory.ORGANISATION, "organization"),
    ("site.deleted", AuditCategory.ORGANISATION, "organization"),
    ("group.changed", AuditCategory.ORGANISATION, "organization"),
    ("group.deleted", AuditCategory.ORGANISATION, "organization"),
    ("department.created", AuditCategory.ORGANISATION, "organization"),
    # WP-065 B7 (D-231): cost centres and their financial owners.
    ("cost_centre.created", AuditCategory.ORGANISATION, "organization"),
    ("cost_centre.updated", AuditCategory.ORGANISATION, "organization"),
    ("cost_centre.deleted", AuditCategory.ORGANISATION, "organization"),
    ("department.changed", AuditCategory.ORGANISATION, "organization"),
    ("department.deleted", AuditCategory.ORGANISATION, "organization"),
    ("desk.created", AuditCategory.CONFIGURATION, "organization"),
    ("desk.changed", AuditCategory.CONFIGURATION, "organization"),
    # branding and addresses (WP-017)
    ("identity.settings_changed", AuditCategory.SECURITY, "identity_access"),
    # D-245: a QA tenant's dev-only quick sign-in switched, and offered at a process start
    ("identity.quick_sign_in_changed", AuditCategory.SECURITY, "identity_access"),
    ("identity.quick_sign_in_available", AuditCategory.SECURITY, "identity_access"),
    ("identity.network_rules_changed", AuditCategory.SECURITY, "identity_access"),
    ("identity.site_networks_changed", AuditCategory.SECURITY, "identity_access"),
    ("identity.sign_ins_viewed", AuditCategory.SECURITY, "identity_access"),
    ("identity.sso_policy_changed", AuditCategory.SECURITY, "identity_access"),
    # ADR-031: a tenant address added to or removed from the sign-in clients' callbacks.
    ("identity.client_addresses_changed", AuditCategory.SECURITY, "identity_access"),
    ("identity.break_glass_changed", AuditCategory.SECURITY, "identity_access"),
    ("session.break_glass_sign_in", AuditCategory.SECURITY, "identity_access"),
    # the service catalog (WP-030)
    ("catalog.item_changed", AuditCategory.CONFIGURATION, "service_catalog"),
    ("catalog.category_changed", AuditCategory.CONFIGURATION, "service_catalog"),
    # catalog administration (WP-031)
    ("catalog.item_deleted", AuditCategory.CONFIGURATION, "service_catalog"),
    ("catalog.item_scheduled", AuditCategory.CONFIGURATION, "service_catalog"),
    # catalogue item versions (WP-047b S4a, REQ-CAT-025)
    ("catalog.item_published", AuditCategory.CONFIGURATION, "service_catalog"),
    ("catalog.item_draft_discarded", AuditCategory.CONFIGURATION, "service_catalog"),
    ("catalog.item_version_restored", AuditCategory.CONFIGURATION, "service_catalog"),
    ("catalog.category_deleted", AuditCategory.CONFIGURATION, "service_catalog"),
    ("catalog.settings_changed", AuditCategory.CONFIGURATION, "service_catalog"),
    ("catalog.starter_seeded", AuditCategory.CONFIGURATION, "service_catalog"),
    ("catalog.starter_published", AuditCategory.CONFIGURATION, "service_catalog"),
    ("identity.password_policy_reapplied", AuditCategory.SECURITY, "identity_access"),
    ("identity.mfa_policy_changed", AuditCategory.SECURITY, "identity_access"),
    ("user.mfa_reset", AuditCategory.SECURITY, "identity_access"),
    ("user.mfa_added_at_sign_in", AuditCategory.SECURITY, "identity_access"),
    ("sso.added", AuditCategory.SECURITY, "identity_access"),
    # REQ-SEC-010 (WP-057 S5d): verified e-mail domains.
    ("identity.domain_added", AuditCategory.SECURITY, "identity_access"),
    ("identity.domain_checked", AuditCategory.SECURITY, "identity_access"),
    ("identity.domain_verified_manually", AuditCategory.SECURITY, "identity_access"),
    ("identity.domain_removed", AuditCategory.SECURITY, "identity_access"),
    ("sso.updated", AuditCategory.SECURITY, "identity_access"),
    ("sso.tested", AuditCategory.SECURITY, "identity_access"),
    ("sso.switched_on", AuditCategory.SECURITY, "identity_access"),
    ("sso.switched_off", AuditCategory.SECURITY, "identity_access"),
    ("sso.removed", AuditCategory.SECURITY, "identity_access"),
    ("invitation.sent", AuditCategory.ACCESS, "identity_access"),
    ("invitation.resent", AuditCategory.ACCESS, "identity_access"),
    ("invitation.accepted", AuditCategory.ACCESS, "identity_access"),  # a copied link's password
    ("invitation.link_copied", AuditCategory.ACCESS, "identity_access"),
    ("invitation.revoked", AuditCategory.ACCESS, "identity_access"),
    ("user.password_reset_forced", AuditCategory.SECURITY, "identity_access"),
    ("branding.updated", AuditCategory.CONFIGURATION, "organization"),
    ("domain.added", AuditCategory.CONFIGURATION, "organization"),
    ("domain.verified", AuditCategory.CONFIGURATION, "organization"),
    ("domain.removed", AuditCategory.CONFIGURATION, "organization"),
    ("domain.certificate_uploaded", AuditCategory.CONFIGURATION, "organization"),
    # configuration
    ("incident.settings_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("incident.category_created", AuditCategory.CONFIGURATION, "work_items"),
    ("incident.category_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("incident.template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("incident.template_changed", AuditCategory.CONFIGURATION, "work_items"),
    # Service accounts (WP-057 S4a, REQ-SEC-036).
    ("identity_access.service_account_created", AuditCategory.SECURITY, "identity_access"),
    ("identity_access.service_account_changed", AuditCategory.SECURITY, "identity_access"),
    ("identity_access.service_account_role_added", AuditCategory.SECURITY, "identity_access"),
    ("identity_access.service_account_role_removed", AuditCategory.SECURITY, "identity_access"),
    ("metadata.custom_field_created", AuditCategory.CONFIGURATION, "metadata"),
    ("metadata.custom_field_changed", AuditCategory.CONFIGURATION, "metadata"),
    ("metadata.custom_field_deleted", AuditCategory.CONFIGURATION, "metadata"),
    # Sensitive custom fields (WP-057 S3b-2b): the switch, then the job's end.
    ("metadata.custom_field_sensitivity_changed", AuditCategory.SECURITY, "metadata"),
    ("metadata.custom_field_sealed", AuditCategory.SECURITY, "metadata"),
    ("metadata.custom_field_opened", AuditCategory.SECURITY, "metadata"),
    ("incident.reply_template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("incident.reply_template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("incident.reply_template_deleted", AuditCategory.CONFIGURATION, "work_items"),
    ("incident.task_template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("incident.task_template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("incident.checklist_library_created", AuditCategory.CONFIGURATION, "work_items"),
    ("incident.checklist_library_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("announcement.settings_changed", AuditCategory.CONFIGURATION, "announcements"),
    ("cmdb.ci_type_created", AuditCategory.CONFIGURATION, "cmdb"),
    ("cmdb.ci_type_changed", AuditCategory.CONFIGURATION, "cmdb"),
    ("cmdb.ci_type_deleted", AuditCategory.CONFIGURATION, "cmdb"),
    ("cmdb.ci_state_created", AuditCategory.CONFIGURATION, "cmdb"),
    ("cmdb.ci_state_changed", AuditCategory.CONFIGURATION, "cmdb"),
    ("cmdb.ci_state_deleted", AuditCategory.CONFIGURATION, "cmdb"),
    ("cmdb.settings_changed", AuditCategory.CONFIGURATION, "cmdb"),
    ("cmdb.subscribers_changed", AuditCategory.RECORDS, "cmdb"),  # who a service serves (0185)
    ("cmdb.ci_merged", AuditCategory.RECORDS, "cmdb"),  # a duplicate CI merged (S4b, 0192)
    ("cmdb.downtime_recorded", AuditCategory.RECORDS, "cmdb"),  # by hand on a CI (S5b, 0198)
    ("cmdb.downtime_changed", AuditCategory.RECORDS, "cmdb"),  # a hand-recorded one (S5b)
    ("cmdb.downtime_removed", AuditCategory.RECORDS, "cmdb"),  # a hand-recorded one (S5b)
    ("cmdb.baseline_saved", AuditCategory.RECORDS, "cmdb"),  # S7b
    ("cmdb.baseline_deleted", AuditCategory.RECORDS, "cmdb"),  # S7b
    ("cmdb.import_started", AuditCategory.DATA, "cmdb"),  # a CMDB import uploaded (S4b)
    ("cmdb.import_run", AuditCategory.DATA, "cmdb"),  # a checked dry run run for real (S4b)
    ("cmdb.relationship_type_created", AuditCategory.CONFIGURATION, "cmdb"),
    ("cmdb.relationship_type_changed", AuditCategory.CONFIGURATION, "cmdb"),
    ("cmdb.relationship_type_deleted", AuditCategory.CONFIGURATION, "cmdb"),
    # WP-053 S4a (0191): which source wins, sync rules, and one entry per run.
    ("cmdb.source_precedence_changed", AuditCategory.CONFIGURATION, "cmdb"),
    ("cmdb.sync_rule_created", AuditCategory.CONFIGURATION, "cmdb"),
    ("cmdb.sync_rule_changed", AuditCategory.CONFIGURATION, "cmdb"),
    ("cmdb.sync_rule_deleted", AuditCategory.CONFIGURATION, "cmdb"),
    ("cmdb.sync_run_requested", AuditCategory.RECORDS, "cmdb"),
    ("cmdb.sync_run_finished", AuditCategory.RECORDS, "cmdb"),
    ("notification.rule_changed", AuditCategory.CONFIGURATION, "notifications"),
    ("notification.rule_reset", AuditCategory.CONFIGURATION, "notifications"),
    ("notification.rule_restored", AuditCategory.CONFIGURATION, "notifications"),  # REQ-RUL-026
    # WP-056 S1: a tenant's own templates and layout (REQ-NTF-011, REQ-NTF-013 AC2).
    ("notification.template_changed", AuditCategory.CONFIGURATION, "notifications"),
    ("notification.template_reset", AuditCategory.CONFIGURATION, "notifications"),
    ("notification.template_restored", AuditCategory.CONFIGURATION, "notifications"),
    ("notification.layout_changed", AuditCategory.CONFIGURATION, "notifications"),
    # WP-056 S2c: a support group's own notification subscriptions (REQ-NTF-026).
    ("notification.group_subscriptions_changed", AuditCategory.CONFIGURATION, "notifications"),
    # WP-056 S2b: an admin sent themselves a test e-mail of a template (REQ-NTF-012 AC2).
    ("notification.template_test_sent", AuditCategory.CONFIGURATION, "notifications"),
    # WP-056 S2a: the retention job removed old entries and deliveries (counts only).
    ("notification.retention_purged", AuditCategory.DATA, "notifications"),
    ("mailbox.created", AuditCategory.CONFIGURATION, "integrations"),
    ("mailbox.changed", AuditCategory.CONFIGURATION, "integrations"),
    ("mailbox.removed", AuditCategory.CONFIGURATION, "integrations"),
    ("mailbox.mail_released", AuditCategory.CONFIGURATION, "integrations"),
    ("mailbox.consent_started", AuditCategory.CONFIGURATION, "integrations"),
    ("mailbox.connected", AuditCategory.CONFIGURATION, "integrations"),
    ("mailbox.mail_discarded", AuditCategory.CONFIGURATION, "integrations"),
    # WP-046a S6 (REQ-INC-026): block rules for unwanted mail.
    ("mail_block_rule.created", AuditCategory.CONFIGURATION, "integrations"),
    ("mail_block_rule.changed", AuditCategory.CONFIGURATION, "integrations"),
    ("mail_block_rule.removed", AuditCategory.CONFIGURATION, "integrations"),
    # WP-046a S6 (REQ-INC-066): an address kept informed stopped its mails, by its link.
    ("notify_link.used", AuditCategory.RECORDS, "work_items"),
    ("directory.created", AuditCategory.CONFIGURATION, "integrations"),
    ("directory.changed", AuditCategory.CONFIGURATION, "integrations"),
    ("directory.removed", AuditCategory.CONFIGURATION, "integrations"),
    ("directory.sync_requested", AuditCategory.CONFIGURATION, "integrations"),
    # D-250: the installation's trusted CA certificates (also on the platform chain).
    ("trusted_certificate.added", AuditCategory.CONFIGURATION, "integrations"),
    ("trusted_certificate.removed", AuditCategory.CONFIGURATION, "integrations"),
    # Every use of the supportx-federation account (WP-040, D-118; product owner 2026-11-03).
    ("directory.federation_applied", AuditCategory.CONFIGURATION, "integrations"),
    ("directory.federation_failed", AuditCategory.CONFIGURATION, "integrations"),
    ("directory.federation_removed", AuditCategory.CONFIGURATION, "integrations"),
    ("connector_settings.changed", AuditCategory.CONFIGURATION, "integrations"),  # D-041
    # MonetX connections and topology imports (WP-053 S6).
    ("monitoring.connection_created", AuditCategory.CONFIGURATION, "monitoring_integrations"),
    ("monitoring.connection_changed", AuditCategory.CONFIGURATION, "monitoring_integrations"),
    ("monitoring.connection_removed", AuditCategory.CONFIGURATION, "monitoring_integrations"),
    ("monitoring.topology_requested", AuditCategory.CONFIGURATION, "monitoring_integrations"),
    # Discovery import sources (WP-065 I1; ADR-059): the credential and run-as are never values.
    ("discovery.source_created", AuditCategory.CONFIGURATION, "discovery"),
    ("discovery.source_changed", AuditCategory.CONFIGURATION, "discovery"),
    ("discovery.source_removed", AuditCategory.CONFIGURATION, "discovery"),
    ("discovery.source_restored", AuditCategory.CONFIGURATION, "discovery"),
    ("discovery.source_run_requested", AuditCategory.CONFIGURATION, "discovery"),
    ("discovery.pickup_file", AuditCategory.CONFIGURATION, "discovery"),  # D-248, per file
    ("discovery.source_credential_set", AuditCategory.CONFIGURATION, "discovery"),
    ("discovery.source_run_as_role_added", AuditCategory.ACCESS, "discovery"),
    ("discovery.source_run_as_role_removed", AuditCategory.ACCESS, "discovery"),
    # MonetX problems into incidents (WP-053 S7a).
    ("monitoring.policy_created", AuditCategory.CONFIGURATION, "monitoring_integrations"),
    ("monitoring.policy_changed", AuditCategory.CONFIGURATION, "monitoring_integrations"),
    ("monitoring.policy_removed", AuditCategory.CONFIGURATION, "monitoring_integrations"),
    ("monitoring.webhook_secret_rotated", AuditCategory.SECURITY, "monitoring_integrations"),
    # record actions (REQ-WI-021)
    ("incident.deleted", AuditCategory.RECORDS, "work_items"),
    ("incident.restored", AuditCategory.RECORDS, "work_items"),
    # The showcase seed's step 6 (Haider, 2026-11-09): an older incident's SLA from creation.
    ("incident.sla_applied_from_creation", AuditCategory.RECORDS, "work_items"),
    ("incident.bulk_started", AuditCategory.RECORDS, "work_items"),
    ("incident.note_visibility_changed", AuditCategory.RECORDS, "work_items"),
    ("incident.closed_record_edited", AuditCategory.RECORDS, "work_items"),
    ("incident.due_date_changed", AuditCategory.RECORDS, "work_items"),
    # service requests (WP-030): the same actions, by the type's own code
    ("service_request.settings_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("portal.settings_changed", AuditCategory.CONFIGURATION, "work_items"),  # WP-032 D8
    ("approvals.settings_changed", AuditCategory.CONFIGURATION, "work_items"),  # D-146 chair
    ("surveys.definition_created", AuditCategory.CONFIGURATION, "work_items"),
    ("surveys.definition_updated", AuditCategory.CONFIGURATION, "work_items"),
    ("surveys.definition_published", AuditCategory.CONFIGURATION, "work_items"),
    ("surveys.draft_opened", AuditCategory.CONFIGURATION, "work_items"),
    ("surveys.definition_enabled", AuditCategory.CONFIGURATION, "work_items"),
    ("surveys.definition_disabled", AuditCategory.CONFIGURATION, "work_items"),
    ("surveys.definition_retired", AuditCategory.CONFIGURATION, "work_items"),
    ("surveys.settings_changed", AuditCategory.CONFIGURATION, "work_items"),  # D-199 threshold
    ("surveys.test_sent", AuditCategory.CONFIGURATION, "work_items"),  # ADM-074, to self only
    ("service_request.category_created", AuditCategory.CONFIGURATION, "work_items"),
    ("service_request.category_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("service_request.template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("service_request.template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("service_request.reply_template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("service_request.reply_template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("service_request.reply_template_deleted", AuditCategory.CONFIGURATION, "work_items"),
    ("service_request.task_template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("service_request.task_template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("service_request.checklist_library_created", AuditCategory.CONFIGURATION, "work_items"),
    ("service_request.checklist_library_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("service_request.deleted", AuditCategory.RECORDS, "work_items"),
    ("service_request.restored", AuditCategory.RECORDS, "work_items"),
    # WP-030 s2: approval decisions and withdrawals (REQ-SR-025, -061).
    ("service_request.approval_decided", AuditCategory.RECORDS, "work_items"),
    ("service_request.withdrawn", AuditCategory.RECORDS, "work_items"),
    # WP-030 s3: a signed one-time action link was used, or refused (REQ-NTF-024).
    ("action_link.used", AuditCategory.SECURITY, "system"),
    ("service_request.bulk_started", AuditCategory.RECORDS, "work_items"),
    ("service_request.note_visibility_changed", AuditCategory.RECORDS, "work_items"),
    ("service_request.closed_record_edited", AuditCategory.RECORDS, "work_items"),
    ("service_request.due_date_changed", AuditCategory.RECORDS, "work_items"),
    # problems (WP-044a): the same actions, by the type's own code
    ("problem.settings_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.category_created", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.category_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.reply_template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.reply_template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.reply_template_deleted", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.task_template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.task_template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.checklist_library_created", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.checklist_library_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.deleted", AuditCategory.RECORDS, "work_items"),
    ("problem.restored", AuditCategory.RECORDS, "work_items"),
    ("problem.bulk_started", AuditCategory.RECORDS, "work_items"),
    ("problem.note_visibility_changed", AuditCategory.RECORDS, "work_items"),
    ("problem.closed_record_edited", AuditCategory.RECORDS, "work_items"),
    ("problem.due_date_changed", AuditCategory.RECORDS, "work_items"),
    # ADR-040: an investigator reaches a problem outside their own scope.
    ("problem.investigator_added", AuditCategory.RECORDS, "work_items"),
    ("problem.approval_requested", AuditCategory.RECORDS, "work_items"),  # WP-044b s4
    ("incident.approval_requested", AuditCategory.RECORDS, "work_items"),  # WP-046b S1
    ("incident.closed_edited", AuditCategory.RECORDS, "work_items"),  # WP-046b S1, REQ-INC-101
    ("incident.closed_edit_lock_changed", AuditCategory.CONFIGURATION, "work_items"),  # WP-046b S1
    ("incident.major_declared", AuditCategory.RECORDS, "work_items"),  # WP-046b S4, REQ-INC-141
    # WP-046b S5: an unassigned ask to cancel fell to the service desk managers.
    ("incident.cancellation_to_managers", AuditCategory.RECORDS, "work_items"),
    # WP-047a S2a: a request stage named its own requester, who was left out (condition 2).
    ("service_request.approver_was_requester", AuditCategory.RECORDS, "work_items"),
    ("service_request.approver_refused_own_group", AuditCategory.RECORDS, "work_items"),  # D-223
    ("service_request.approval_self_approved", AuditCategory.RECORDS, "work_items"),  # D-223 answer
    # WP-047a S4 (REQ-SR-038): an approval decided, or not applied, by an e-mail reply.
    ("service_request.approval_mail_decided", AuditCategory.RECORDS, "work_items"),
    ("service_request.approval_mail_ignored", AuditCategory.RECORDS, "work_items"),
    # WP-047a S2b: approved with nobody asked (REQ-SR-033), and a running approval adjusted
    # or asked ad hoc (REQ-SR-042).
    ("service_request.approved_automatically", AuditCategory.RECORDS, "work_items"),
    # WP-047a S3a (REQ-SR-034, -037)
    ("service_request.approval_escalated", AuditCategory.RECORDS, "work_items"),
    ("service_request.clarification_asked", AuditCategory.RECORDS, "work_items"),
    ("service_request.clarification_answered", AuditCategory.RECORDS, "work_items"),
    # WP-047a S3b (REQ-SR-035, -041)
    ("service_request.approval_restarted", AuditCategory.RECORDS, "work_items"),
    ("service_request.approval_kept", AuditCategory.RECORDS, "work_items"),  # D-192
    # ADR-060: any approval decided by its ID (another record's, or a work item's).
    ("approval.decided", AuditCategory.RECORDS, "work_items"),
    ("approval_delegation.created", AuditCategory.RECORDS, "work_items"),
    ("approval_delegation.changed", AuditCategory.RECORDS, "work_items"),
    ("approval_delegation.ended", AuditCategory.RECORDS, "work_items"),
    ("service_request.approvers_modified", AuditCategory.RECORDS, "work_items"),
    ("service_request.approval_requested", AuditCategory.RECORDS, "work_items"),
    ("incident.major_ended", AuditCategory.RECORDS, "work_items"),  # WP-046b S4
    ("incident.major_settings_changed", AuditCategory.CONFIGURATION, "work_items"),  # WP-046b S4
    ("incident.list_display_changed", AuditCategory.CONFIGURATION, "work_items"),  # WP-046b S3a
    ("incident.view_audit_run", AuditCategory.CONFIGURATION, "work_items"),  # S3a D-176
    ("service_request.view_audit_run", AuditCategory.CONFIGURATION, "work_items"),  # S3a D-176
    ("problem.view_audit_run", AuditCategory.CONFIGURATION, "work_items"),  # S3a D-176
    ("change.view_audit_run", AuditCategory.CONFIGURATION, "work_items"),  # S3a D-176
    ("release.view_audit_run", AuditCategory.CONFIGURATION, "work_items"),  # S3a D-176
    ("service_request.list_display_changed", AuditCategory.CONFIGURATION, "work_items"),  # S3a
    ("problem.list_display_changed", AuditCategory.CONFIGURATION, "work_items"),  # WP-046b S3a
    ("change.list_display_changed", AuditCategory.CONFIGURATION, "work_items"),  # WP-046b S3a
    ("release.list_display_changed", AuditCategory.CONFIGURATION, "work_items"),  # WP-046b S3a
    ("incident.announced", AuditCategory.RECORDS, "work_items"),  # WP-046b S4, REQ-INC-129
    ("incident.printed", AuditCategory.RECORDS, "work_items"),  # WP-046b S4, REQ-INC-126
    ("incident.merge_undone", AuditCategory.RECORDS, "work_items"),  # WP-046b S2, both IDs
    ("incident.converted", AuditCategory.RECORDS, "work_items"),  # WP-046b S2, both IDs
    ("service_request.converted", AuditCategory.RECORDS, "work_items"),
    ("problem.approval_decided", AuditCategory.RECORDS, "work_items"),
    ("problem.approval_self_approved", AuditCategory.RECORDS, "work_items"),  # D-223 answer
    ("problem.investigator_removed", AuditCategory.RECORDS, "work_items"),
    # WP-044c D16 (REQ-PRB-068): repeat incident rules and what was done with their sets.
    ("problem.repeat_rule_created", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.repeat_rule_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.repeat_rule_removed", AuditCategory.CONFIGURATION, "work_items"),
    ("problem.repeat_hit_handled", AuditCategory.RECORDS, "work_items"),
    # releases (WP-058a): the same actions, by the type's own code
    ("release.settings_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("release.category_created", AuditCategory.CONFIGURATION, "work_items"),
    ("release.category_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("release.template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("release.template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("release.reply_template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("release.reply_template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("release.reply_template_deleted", AuditCategory.CONFIGURATION, "work_items"),
    ("release.task_template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("release.task_template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("release.checklist_library_created", AuditCategory.CONFIGURATION, "work_items"),
    ("release.checklist_library_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("release.deleted", AuditCategory.RECORDS, "work_items"),
    ("release.restored", AuditCategory.RECORDS, "work_items"),
    ("release.bulk_started", AuditCategory.RECORDS, "work_items"),
    ("release.note_visibility_changed", AuditCategory.RECORDS, "work_items"),
    ("release.closed_record_edited", AuditCategory.RECORDS, "work_items"),
    ("release.due_date_changed", AuditCategory.RECORDS, "work_items"),
    ("release.approval_decided", AuditCategory.RECORDS, "work_items"),
    # changes (WP-045a): the same actions, by the type's own code
    ("change.settings_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("change.board_changed", AuditCategory.CONFIGURATION, "work_items"),  # WP-045b S2
    ("change.approval_rerouted", AuditCategory.RECORDS, "work_items"),  # WP-045b S3
    # QA P5-05: a role's new holder joined a level still waiting on it.
    ("change.approver_joined", AuditCategory.RECORDS, "work_items"),
    ("release.approver_joined", AuditCategory.RECORDS, "work_items"),
    # 0243: a holder who left the role leaves the waiting approval (lane B's plan approval).
    ("change.approver_removed_from_role", AuditCategory.RECORDS, "work_items"),
    ("release.approver_removed_from_role", AuditCategory.RECORDS, "work_items"),
    ("change.approval_fallback_not_needed", AuditCategory.RECORDS, "work_items"),
    ("release.approval_fallback_not_needed", AuditCategory.RECORDS, "work_items"),
    ("change.approver_refused_self_named", AuditCategory.RECORDS, "work_items"),
    ("release.approver_refused_self_named", AuditCategory.RECORDS, "work_items"),
    ("change.approver_refused_own_group", AuditCategory.RECORDS, "work_items"),  # D-223
    ("change.approval_self_approved", AuditCategory.RECORDS, "work_items"),  # D-223 answer
    ("release.approver_refused_own_group", AuditCategory.RECORDS, "work_items"),  # D-223
    ("release.approval_self_approved", AuditCategory.RECORDS, "work_items"),  # D-223 answer
    ("change.sent_back_for_approval", AuditCategory.RECORDS, "work_items"),  # WP-045b S4
    ("work_item.notified", AuditCategory.RECORDS, "work_items"),  # REQ-NTF-025, counts only
    ("change.actual_time_corrected", AuditCategory.RECORDS, "work_items"),  # REQ-CHG-016 AC2
    ("change.emergency_override", AuditCategory.SECURITY, "work_items"),  # D-144
    ("change.window_changed", AuditCategory.CONFIGURATION, "work_items"),  # WP-045c
    ("change.freeze_override", AuditCategory.SECURITY, "work_items"),  # WP-045c, as D-144
    ("release.freeze_override", AuditCategory.SECURITY, "work_items"),  # WP-058b S2, as a change's
    ("release.conflict_acknowledged", AuditCategory.RECORDS, "work_items"),  # WP-058b S2
    ("change.freeze_passed_by_cab", AuditCategory.SECURITY, "work_items"),  # D-156
    ("change.category_created", AuditCategory.CONFIGURATION, "work_items"),
    ("change.category_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("change.template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("change.template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("change.reply_template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("change.reply_template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("change.reply_template_deleted", AuditCategory.CONFIGURATION, "work_items"),
    ("change.task_template_created", AuditCategory.CONFIGURATION, "work_items"),
    ("change.task_template_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("change.checklist_library_created", AuditCategory.CONFIGURATION, "work_items"),
    ("change.checklist_library_changed", AuditCategory.CONFIGURATION, "work_items"),
    ("change.deleted", AuditCategory.RECORDS, "work_items"),
    ("change.restored", AuditCategory.RECORDS, "work_items"),
    ("change.bulk_started", AuditCategory.RECORDS, "work_items"),
    ("change.note_visibility_changed", AuditCategory.RECORDS, "work_items"),
    ("change.closed_record_edited", AuditCategory.RECORDS, "work_items"),
    ("change.due_date_changed", AuditCategory.RECORDS, "work_items"),
    ("change.approval_decided", AuditCategory.RECORDS, "work_items"),
    # the audit log itself
    # Files (WP-022): names are personal data and never in details.
    ("file.uploaded", AuditCategory.RECORDS, "system"),
    ("file.deleted", AuditCategory.RECORDS, "system"),
    ("file.downloaded", AuditCategory.DATA, "system"),
    # the shared import core (ADR-061): a person starts, confirms or cancels an import
    ("import.run_started", AuditCategory.DATA, "system"),
    ("import.run_confirmed", AuditCategory.DATA, "system"),
    ("import.run_cancelled", AuditCategory.DATA, "system"),
    ("import.row_decided", AuditCategory.DATA, "system"),
    ("file.archive_downloaded", AuditCategory.DATA, "system"),  # WP-046a S2: a bulk export
    ("file.copied", AuditCategory.RECORDS, "system"),  # WP-046a S5c: onto a copied record
    ("file.blocked", AuditCategory.SECURITY, "system"),
    ("file.rescan_requested", AuditCategory.SECURITY, "system"),
    ("file.purged", AuditCategory.DATA, "system"),
    ("file_settings.changed", AuditCategory.CONFIGURATION, "system"),
    ("audit.settings_changed", AuditCategory.SECURITY, "audit"),
    # REQ-AUD-011 (WP-057 S5a): streaming to a SIEM; codes and IDs only, never a secret.
    ("audit.siem_destination_added", AuditCategory.SECURITY, "audit"),
    ("audit.siem_entries_truncated", AuditCategory.DATA, "audit"),  # D-181: UDP, never silent
    ("audit.siem_plaintext_enabled", AuditCategory.SECURITY, "audit"),  # D-181: TCP/UDP chosen
    ("audit.siem_destination_changed", AuditCategory.SECURITY, "audit"),
    ("audit.siem_destination_removed", AuditCategory.SECURITY, "audit"),
    ("audit.siem_secret_rotated", AuditCategory.SECURITY, "audit"),
    ("audit.siem_test_sent", AuditCategory.SECURITY, "audit"),
    ("audit.verification_requested", AuditCategory.SECURITY, "audit"),
    ("audit.verification_failed", AuditCategory.SECURITY, "audit"),
    ("audit.probing_detected", AuditCategory.SECURITY, "audit"),
    ("audit.subject_erased", AuditCategory.DATA, "audit"),
    # One-off showcase repair (QA 2026-11-09): dates the old seed step moved, put back.
    ("work_item.access_explained", AuditCategory.ACCESS, "work_items"),  # ADM-024 (B)
    ("work_item.dates_restored", AuditCategory.DATA, "work_items"),
    ("service_request.fulfiller_repaired", AuditCategory.DATA, "work_items"),  # D-154 E1
    ("work_item.settings_topped_up", AuditCategory.CONFIGURATION, "work_items"),
    ("audit.export_requested", AuditCategory.DATA, "audit"),
    ("audit.export_downloaded", AuditCategory.DATA, "audit"),
    ("audit.personal_data_access_viewed", AuditCategory.DATA, "audit"),  # REQ-AUD-017 report
    ("audit.system_log_exported", AuditCategory.DATA, "audit"),  # REQ-AUD-016 AC3
    ("audit.entries_archived", AuditCategory.DATA, "audit"),
    ("audit.archive_failed", AuditCategory.SECURITY, "audit"),
    ("audit.archive_restore_requested", AuditCategory.DATA, "audit"),
    # reports (WP-035): settings, and every export with its row count (REQ-RPT-058 AC3)
    ("report.settings_changed", AuditCategory.CONFIGURATION, "analytics"),
    ("report.exported", AuditCategory.DATA, "analytics"),
    ("report.export_downloaded", AuditCategory.DATA, "analytics"),
    ("report.anonymous_survey_run", AuditCategory.DATA, "analytics"),
    # dashboards (WP-036): a role's home dashboard (what every holder of the role lands on)
    ("dashboard.role_home_set", AuditCategory.CONFIGURATION, "analytics"),
    # knowledge (WP-033 s2, REQ-KB-080): publishing, withdrawing, the trash and settings
    ("knowledge.article_approved", AuditCategory.RECORDS, "knowledge"),
    ("knowledge.article_withdrawn", AuditCategory.RECORDS, "knowledge"),
    ("knowledge.article_deleted", AuditCategory.RECORDS, "knowledge"),
    ("knowledge.article_restored", AuditCategory.RECORDS, "knowledge"),
    ("knowledge.settings_changed", AuditCategory.CONFIGURATION, "knowledge"),
    ("knowledge.type_created", AuditCategory.CONFIGURATION, "knowledge"),
    ("knowledge.type_changed", AuditCategory.CONFIGURATION, "knowledge"),
    # knowledge (WP-060 S7, REQ-KB-088): article imports
    ("knowledge.import_started", AuditCategory.DATA, "knowledge"),
    ("knowledge.import_run", AuditCategory.DATA, "knowledge"),
    ("knowledge.preview", AuditCategory.ACCESS, "knowledge"),  # REQ-KB-047 AC3
    # assets (WP-049a s1): the catalogue and the asset settings
    ("asset.settings_changed", AuditCategory.CONFIGURATION, "assets"),
    # Assets (WP-049a s2, REQ-AST-001 AC: privileged record actions).
    ("asset.created", AuditCategory.RECORDS, "assets"),
    ("asset.updated", AuditCategory.RECORDS, "assets"),
    ("asset.deleted", AuditCategory.RECORDS, "assets"),
    ("asset.restored", AuditCategory.RECORDS, "assets"),
    ("asset.moved", AuditCategory.RECORDS, "assets"),
    ("asset.disposed", AuditCategory.RECORDS, "assets"),
    ("asset.assigned", AuditCategory.RECORDS, "assets"),
    ("asset.handed_over", AuditCategory.RECORDS, "assets"),  # WP-047a S5: a fulfilment hand-over
    ("asset.unassigned", AuditCategory.RECORDS, "assets"),
    ("asset.linked", AuditCategory.RECORDS, "assets"),
    ("asset.unlinked", AuditCategory.RECORDS, "assets"),
    ("asset.loanable_set", AuditCategory.RECORDS, "assets"),
    ("asset_loan.created", AuditCategory.RECORDS, "assets"),
    ("asset_loan.returned", AuditCategory.RECORDS, "assets"),
    # WP-049b s1: consumable stock (REQ-AST-033, 034), minimum stock (035), bookings (032)
    ("asset_consumable.created", AuditCategory.RECORDS, "assets"),
    ("asset_consumable.updated", AuditCategory.RECORDS, "assets"),
    ("asset_consumable.deleted", AuditCategory.RECORDS, "assets"),
    ("asset_consumable.received", AuditCategory.RECORDS, "assets"),
    ("asset_consumable.allocated", AuditCategory.RECORDS, "assets"),
    ("asset_consumable.adjusted", AuditCategory.RECORDS, "assets"),
    ("asset_consumable.returned", AuditCategory.RECORDS, "assets"),
    ("asset_stock_rule.created", AuditCategory.CONFIGURATION, "assets"),
    ("asset_stock_rule.updated", AuditCategory.CONFIGURATION, "assets"),
    ("asset_stock_rule.deleted", AuditCategory.CONFIGURATION, "assets"),
    ("asset_booking.created", AuditCategory.RECORDS, "assets"),
    ("asset_booking.cancelled", AuditCategory.RECORDS, "assets"),
    ("asset_booking.handed_over", AuditCategory.RECORDS, "assets"),
    # WP-049b s2: an asset's cost lines (REQ-AST-036) and notes (REQ-AST-050).
    ("asset_cost.created", AuditCategory.RECORDS, "assets"),
    ("asset_cost.updated", AuditCategory.RECORDS, "assets"),
    ("asset_cost.deleted", AuditCategory.RECORDS, "assets"),
    ("asset_note.created", AuditCategory.RECORDS, "assets"),
    ("asset_note.updated", AuditCategory.RECORDS, "assets"),
    ("asset_note.deleted", AuditCategory.RECORDS, "assets"),
    # WP-049b s3: labels (REQ-AST-039), audits (042, 043), scan history (054), the overdue rule
    ("asset_label.requested", AuditCategory.RECORDS, "assets"),
    ("asset_label.reprinted", AuditCategory.RECORDS, "assets"),
    ("asset_label.downloaded", AuditCategory.DATA, "assets"),
    ("asset_audit.created", AuditCategory.RECORDS, "assets"),
    ("asset_audit.updated", AuditCategory.RECORDS, "assets"),
    ("asset_audit.started", AuditCategory.RECORDS, "assets"),
    ("asset_audit.closed", AuditCategory.RECORDS, "assets"),
    ("asset_audit.item_marked", AuditCategory.RECORDS, "assets"),
    ("asset_audit.fixes_applied", AuditCategory.RECORDS, "assets"),
    ("asset_overdue_rule.changed", AuditCategory.CONFIGURATION, "assets"),
    ("asset_overdue_rule.ran", AuditCategory.RECORDS, "assets"),
    ("asset_overdue_rule.trash_paused", AuditCategory.RECORDS, "assets"),
    ("asset_scan.cleaned_up", AuditCategory.DATA, "assets"),
    ("asset_group.created", AuditCategory.RECORDS, "assets"),
    ("asset_group.updated", AuditCategory.RECORDS, "assets"),
    ("asset_group.deleted", AuditCategory.RECORDS, "assets"),
    ("asset_group.members_added", AuditCategory.RECORDS, "assets"),
    ("asset_group.member_removed", AuditCategory.RECORDS, "assets"),
    ("asset.copied", AuditCategory.RECORDS, "assets"),
    # WP-049b S4b: bulk jobs (REQ-AST-051), merges (052), imports (053).
    ("asset.bulk_started", AuditCategory.RECORDS, "assets"),
    ("asset.merged", AuditCategory.RECORDS, "assets"),
    ("asset_import.started", AuditCategory.DATA, "assets"),
    ("asset_import.run", AuditCategory.DATA, "assets"),
    # a save's lifecycle events that no route names (WP-064, domain/lifecycle.py)
    ("asset.relocated", AuditCategory.RECORDS, "assets"),
    ("asset.product_changed", AuditCategory.RECORDS, "assets"),
    # Vendors (REQ-PUR-001, WP-049a s2).
    ("vendor.created", AuditCategory.CONFIGURATION, "procurement"),
    ("vendor.updated", AuditCategory.CONFIGURATION, "procurement"),
    ("vendor.deleted", AuditCategory.CONFIGURATION, "procurement"),
    # Item 34 S3 (D-256): who saw a vendor's IBAN in clear, never the IBAN.
    ("vendor.iban_revealed", AuditCategory.SECURITY, "procurement"),
    # Item 34 (VMQA-84 S1): vendor categories and contacts; an erasure is a data action (Q4).
    ("vendor_category.created", AuditCategory.CONFIGURATION, "procurement"),
    ("vendor_category.updated", AuditCategory.CONFIGURATION, "procurement"),
    ("vendor_category.deleted", AuditCategory.CONFIGURATION, "procurement"),
    ("vendor_contact.added", AuditCategory.RECORDS, "procurement"),
    ("vendor_contact.updated", AuditCategory.RECORDS, "procurement"),
    ("vendor_contact.removed", AuditCategory.RECORDS, "procurement"),
    ("vendor_contact.erased", AuditCategory.DATA, "procurement"),
    # Item 34 S2: vendor documents (their files are audited by the files service).
    ("vendor_document.added", AuditCategory.RECORDS, "procurement"),
    ("vendor_document.updated", AuditCategory.RECORDS, "procurement"),
    ("vendor_document.removed", AuditCategory.RECORDS, "procurement"),
    # Contracts (REQ-CON-001..005, 012; WP-054 S1).
    ("contract.created", AuditCategory.RECORDS, "procurement"),
    ("contract.updated", AuditCategory.RECORDS, "procurement"),
    ("contract.status_changed", AuditCategory.RECORDS, "procurement"),
    ("contract.items_changed", AuditCategory.RECORDS, "procurement"),
    ("contract.deleted", AuditCategory.RECORDS, "procurement"),
    ("contract.restored", AuditCategory.RECORDS, "procurement"),
    ("contract.renewed", AuditCategory.RECORDS, "procurement"),  # WP-065 B4
    ("contract_type.created", AuditCategory.CONFIGURATION, "procurement"),
    ("contract_type.updated", AuditCategory.CONFIGURATION, "procurement"),
    ("contract_type.deleted", AuditCategory.CONFIGURATION, "procurement"),
    # WP-065 B1: purchase orders.
    ("purchase_order.created", AuditCategory.RECORDS, "procurement"),
    ("purchase_order.updated", AuditCategory.RECORDS, "procurement"),
    ("purchase_order.status_changed", AuditCategory.RECORDS, "procurement"),
    ("purchase_order.lines_changed", AuditCategory.RECORDS, "procurement"),
    ("purchase_order.deleted", AuditCategory.RECORDS, "procurement"),
    ("purchase_order.restored", AuditCategory.RECORDS, "procurement"),
    ("purchase_order.received", AuditCategory.RECORDS, "procurement"),  # WP-065 B3
    # WP-065 B5: invoices and the three-way match (accept/dispute are money decisions).
    ("purchase_order.invoice_added", AuditCategory.RECORDS, "procurement"),
    ("purchase_order.invoice_changed", AuditCategory.RECORDS, "procurement"),
    ("purchase_order.invoice_removed", AuditCategory.RECORDS, "procurement"),
    ("purchase_order.invoice_accepted", AuditCategory.RECORDS, "procurement"),
    ("purchase_order.invoice_disputed", AuditCategory.RECORDS, "procurement"),
    ("procurement.approval_limit_saved", AuditCategory.CONFIGURATION, "procurement"),  # B2
    ("procurement.approval_limit_removed", AuditCategory.CONFIGURATION, "procurement"),  # B2
    ("purchase_order.approval_own_side", AuditCategory.SECURITY, "procurement"),  # B2, ADR-060 §5
    ("procurement.settings_changed", AuditCategory.CONFIGURATION, "procurement"),  # D-234
    ("asset.state_saved", AuditCategory.CONFIGURATION, "assets"),
    # WP-065 L1, the software catalogue (REQ-SAM-001..004).
    ("software.title_saved", AuditCategory.RECORDS, "assets"),
    ("software.title_deleted", AuditCategory.RECORDS, "assets"),
    ("software.manufacturer_saved", AuditCategory.CONFIGURATION, "assets"),
    ("software.manufacturers_merged", AuditCategory.CONFIGURATION, "assets"),
    ("software.category_saved", AuditCategory.CONFIGURATION, "assets"),
    ("software.category_deleted", AuditCategory.CONFIGURATION, "assets"),
    ("software.type_saved", AuditCategory.CONFIGURATION, "assets"),
    ("software.type_deleted", AuditCategory.CONFIGURATION, "assets"),
    # WP-065 L2: licences and their types; every reveal of a licence's keys (REQ-SAM-011 AC2).
    ("software.licence_saved", AuditCategory.RECORDS, "assets"),
    ("software.licence_renewed", AuditCategory.RECORDS, "assets"),
    ("software.licence_deleted", AuditCategory.RECORDS, "assets"),
    ("software.licence_type_saved", AuditCategory.CONFIGURATION, "assets"),
    ("software.licence_type_deleted", AuditCategory.CONFIGURATION, "assets"),
    ("software.licence_keys_revealed", AuditCategory.SECURITY, "assets"),
    # WP-065 L4: installations and licence allocation (REQ-SAM-005, -013).
    ("software.installation_added", AuditCategory.RECORDS, "assets"),
    ("software.installation_uninstalled", AuditCategory.RECORDS, "assets"),
    ("software.licence_allocated", AuditCategory.RECORDS, "assets"),
    ("software.allocation_released", AuditCategory.RECORDS, "assets"),
    ("software.auto_allocated", AuditCategory.RECORDS, "assets"),
    ("asset.state_deleted", AuditCategory.CONFIGURATION, "assets"),
    ("asset.life_cycle_saved", AuditCategory.CONFIGURATION, "assets"),
    ("asset.life_cycle_deleted", AuditCategory.CONFIGURATION, "assets"),
    ("asset.product_type_saved", AuditCategory.CONFIGURATION, "assets"),
    ("asset.product_type_deleted", AuditCategory.CONFIGURATION, "assets"),
    ("asset.product_saved", AuditCategory.CONFIGURATION, "assets"),
    ("asset.product_deleted", AuditCategory.CONFIGURATION, "assets"),
    # ai (WP-037)
    ("ai.settings_changed", AuditCategory.CONFIGURATION, "ai"),
    # REQ-AI-033 (WP-059a S4): opening one AI call log entry (who and when).
    ("ai.call_viewed", AuditCategory.DATA, "ai"),
    # REQ-AI-019 (WP-059a S2b): a tenant's masking patterns.
    ("ai.mask_pattern_added", AuditCategory.CONFIGURATION, "ai"),
    ("ai.mask_pattern_changed", AuditCategory.CONFIGURATION, "ai"),
    ("ai.mask_pattern_removed", AuditCategory.CONFIGURATION, "ai"),
    # D-131: every deletion of AI conversation text is audited (retention purge, erasure)
    ("ai.calls_purged", AuditCategory.DATA, "ai"),
    ("ai.calls_erased", AuditCategory.DATA, "ai"),
    ("ai.summaries_erased", AuditCategory.DATA, "ai"),
    ("ai.embeddings_purged", AuditCategory.DATA, "ai"),
    # licence
    ("licence.read_only_entered", AuditCategory.LICENCE, "licensing"),
    # sensitive reads (REQ-AUD-004): one action per read category
    ("read.audit_log", AuditCategory.READS, "audit"),
    ("read.access_information", AuditCategory.READS, "identity_access"),
    ("read.security_settings", AuditCategory.READS, "identity_access"),
    ("read.secrets", AuditCategory.READS, "integrations"),
    ("read.exports", AuditCategory.READS, "audit"),
)

# A save's lifecycle events (WP-064, domain/lifecycle.py): every code the event table can produce
# is a records action of the table's module. Codes written by hand above keep their entries.
for _spec in RECORD_TYPES.values():
    for _code in sorted(_spec.events()):
        ACTIONS.setdefault(_code, Action(_code, AuditCategory.RECORDS, _spec.module))


def action(code: str) -> Action:
    """The registered action, or KeyError (a programming error: register it above)."""
    return ACTIONS[code]


def read_action(category: ReadCategory) -> Action:
    """The action logged for a read of `category`."""
    return ACTIONS[f"read.{category.value}"]

"""Every enum value the API can send has an English and an Arabic label (CLAUDE.md rule d, WP-010).

Walks the OpenAPI contract as the code builds it (`tooling.export_openapi.build_schema`; the
file is generated, never committed, D-127) and finds every enum: named schemas (`UserType`) and
inline property enums (`UserDetail.status`). Each must be mapped to a label prefix below, and
every value must have a label `<prefix>.<value>` in en and ar. A new enum without a mapping
fails here, so nobody ships a code the UI cannot translate. Error codes, event types and the
licence catalogue have their own checks (test_error_labels.py, test_event_labels.py,
test_licensing_labels.py).
"""

from collections.abc import Iterator
from typing import Any

import pytest

from tests.test_error_labels import label_keys

# Enum location in the contract -> label prefix the UI uses.
ENUM_PREFIXES: dict[str, str] = {
    # WP-065 L2: software licences and their types.
    "SoftwareLicenceOut.kind": "software_licence_kind",
    "SoftwareInstallationOut.source": "software_installation_source",  # WP-065 L4
    "ComplianceOut.status": "software_compliance",  # WP-065 L5
    "TitleComplianceOut.status": "software_compliance",
    "ReceivedLineOut.made": "receipt_line_made",  # WP-065 B3
    "ApprovalStageIn.rule": "po_approval_rule",  # WP-065 B2
    "ApprovalApproverIn.kind": "po_approver_kind",  # WP-065 B2
    "SoftwareLicenceListItem.kind": "software_licence_kind",
    "SoftwareLicenceTypeIn.allowance": "software_licence_allowance",
    "SoftwareLicenceTypeIn.tracked_by": "software_licence_tracked_by",
    "SoftwareLicenceTypeOut.allowance": "software_licence_allowance",
    "SoftwareLicenceTypeOut.tracked_by": "software_licence_tracked_by",
    # REQ-DSH-027: who a dashboard is shared with, and with which right.
    "DashboardShareIn.kind": "dashboard_share_kind",
    "DashboardShareOut.kind": "dashboard_share_kind",
    "DashboardShareIn.access": "dashboard_share_access",
    "DashboardShareOut.access": "dashboard_share_access",
    # REQ-SLA-007: a site's SLA policies mode.
    "SlaSiteModeIn.mode": "sla_site_mode",
    "SlaSiteModeOut.mode": "sla_site_mode",
    # REQ-CAT-015: who may see and request a catalog item.
    "AudienceRuleIn.effect": "catalog_audience_effect",
    "AudienceRuleOut.effect": "catalog_audience_effect",
    "AudienceRuleIn.principal_kind": "catalog_audience_kind",
    "AudienceRuleOut.principal_kind": "catalog_audience_kind",
    # REQ-CHG-082: which way a change's impact is walked.
    "ChangeImpactOut.direction": "change_impact_direction",
    # REQ-CAT-022: what happens to a request over its item's limit.
    "CatalogItemIn.over_limit": "catalog_over_limit",
    "CatalogItemOut.over_limit": "catalog_over_limit",
    # WP-047b S4a (REQ-CAT-025 AC2): how a question, stage or task differs between versions.
    "CatalogPartDiffOut.kind": "catalog_version_diff",
    # WP-060 S7 (REQ-KB-088): article imports.
    "KbImportMode": "kb_import_mode",
    "ImportRunMode": "import_mode",
    "ImportDecision": "import_decision",
    "ImportOutcome": "import_outcome",
    "ImportRunStatus": "import_status",
    "KbImportStatus": "kb_import_status",
    "KbImportOutcome": "kb_import_outcome",
    "KbImportOut.file_format": "people_import_format",
    # #579 part 2 (D-190): a tenant's sign-in addresses' registration state.
    "SignInAddressesOut.state": "sign_in_address_state",
    "ChargeTo": "catalog_charge_to",  # WP-047b S1
    "PricePeriod": "price_period",  # WP-047b S1
    "AssetScope": "catalog_asset_scope",  # WP-047b S2c
    # WP-047a S5 (REQ-SR-049, -050, -056): fulfilment plan steps.
    "PlanStepKind": "plan_step_kind",
    "TaskFieldKind": "task_field_kind",
    "TaskOwnerKind": "task_owner_kind",
    "WaitKind": "workflow_wait_kind",
    # WP-057 S5a: SIEM destinations.
    "SiemFormat": "siem_format",
    "SiemKind": "siem_destination_kind",
    "SiemTransport": "siem_transport",
    "SiemStream": "siem_stream",
    "SiemTestOut.result": "siem_test_result",
    "SecurityArea": "security_area",  # WP-057 S4d: the security overview's tiles
    # WP-057 S4c-1 (D-173): vendor support grants.
    "SupportGrantIn.access": "support_grant_access",
    "SupportGrantOut.access": "support_grant_access",
    "SupportGrantMadeOut.access": "support_grant_access",
    "SupportSessionOut.access": "support_grant_access",
    "SupportGrantIn.verification": "support_grant_verification",
    "SupportGrantOut.verification": "support_grant_verification",
    "SupportGrantMadeOut.verification": "support_grant_verification",
    "SupportGrantOut.state": "support_grant_state",
    "SupportGrantMadeOut.state": "support_grant_state",
    "SupportGrantMadeOut.delivery": "support_grant_delivery",
    "SecuritySeverity": "security_severity",
    "FieldMode": "field_mode",  # ADR-047: field access per role
    "Resource": "resource_access_resource",  # ADR-053: what a rule narrows
    "ErasureState": "people_erasure.state",  # GDPR erasure (D-171, ADR-052)
    "ErasureReason": "people_erasure.reason",
    "MentionMatchKind": "people_erasure.match_kind",  # the mentions report (ADR-052 S1b)
    "MentionState": "people_erasure.mention_state",
    "PlaceOut.kind": "sign_in_place_kind",  # WP-057 S2b-1 (D-170)
    "PersonalDataAccessOut.kind": "access_kind",  # WP-057 S3b-1 (REQ-AUD-017)
    "HeldElsewhereOut.kind": "held_elsewhere_kind",  # WP-057 S5c-1b (D-188)
    "InviteLinkPeekOut.app": "sign_in_app",  # WP-057 S2b-2: console or portal (REQ-SEC-021)
    "TemplateKind": "text_template_kind",  # WP-046a S5a
    "TemplateVisibility": "text_template_visibility",
    "VersionState": "lifecycle_version_state",  # ADR-049 (WP-046a S4)
    "ReleaseFollowUpIn.kind": "work_item_type",  # WP-058b S4
    "ReleaseFollowUpOut.relation": "releases.failed.relation",
    "InstanceOut.status": "workflow_instance_status",  # WP-048b
    "WorkItemClosureOut.task_dependency_mode": "task_dependency_mode",  # WP-046a S1
    "WorkItemClosurePatch.task_dependency_mode": "task_dependency_mode",
    "JobIn.kind": "workflow_job_kind",  # WP-048b S3
    "JobOut.kind": "workflow_job_kind",
    "JobOut.status": "workflow_job_status",
    "WaitEvent": "workflow_wait_event",  # S3e: the change a test run hears
    "TestRunOut.status": "workflow_instance_status",  # S3e: a test run's states are a run's
    "NodeType": "workflow_node_type",  # S4: the designer's palette
    "NodeCategory": "workflow_node_category",
    "AiSettingsOut.summary_sources[]": "ai_summary_source",
    "DuplicateOut.reasons[]": "duplicate_reason",
    "DuplicatesOut.method": "duplicate_method",
    "WritingIn.kind": "ai_writing_kind",
    "WritingIn.mode": "ai_writing_mode",
    # AI gateway (WP-037)
    "AiArea": "ai_area",
    # Problems' evidence panel (WP-044b)
    "EvidenceSource": "problem_evidence_source",
    "ApprovalPurpose": "approval_purpose",
    "RecipientSet": "problem_recipient_set",
    "CopyPart": "problem_follow_up_copy",
    "RecordCopyPart": "record_copy_part",  # WP-046a S5c (REQ-INC-033)
    "OutcomeIn.outcome": "ai_outcome",
    # CMDB (WP-053 S1)
    "CiImpact": "cmdb_impact",
    "CiSource": "cmdb_ci_source",
    "CiStateCategory": "cmdb_state_category",
    # WP-053 S4a: attribute sources and sync rules.
    "AttributeSource": "cmdb_attribute_source",
    "SyncOutcome": "cmdb_sync_outcome",
    "SyncRunStatus": "cmdb_sync_run_status",
    "SyncSourceKind": "cmdb_sync_source",
    "SyncTrigger": "cmdb_sync_trigger",
    "SyncValueKind": "cmdb_sync_value_kind",
    "CiSkippedAsset.reason": "cmdb_skip_reason",
    "CiHistoryEntryOut.actor_type": "actor_type",
    # CMDB relationships, maps, views and versions (WP-053 S2)
    "RelationshipDirection": "cmdb_relationship_direction",
    "CiDowntimeState": "cmdb_downtime_state",  # WP-053 S5b (0198)
    "CiDowntimeSource": "cmdb_downtime_source",
    "CiDowntimePhase": "cmdb_downtime_phase",
    "BusinessViewLayout": "cmdb_view_layout",
    "CiAttributeChangeOut.kind": "cmdb_compare_kind",
    # Who a business service serves (0185)
    "AudienceKind": "audience_kind",
    # CMDB impact (WP-053 S3b)
    "ImpactDirection": "cmdb_impact_direction",
    "ImpactOut.affected_users_reason": "cmdb_impact_users_reason",
    # Asset catalogue (WP-049a)
    "AssetAgeBasis": "asset_age_basis",
    "AssetDepreciationMethod": "asset_depreciation",
    # The asset list's built-in views (WP-049b s4a)
    "AssetView": "asset_view",
    # Bulk jobs, merges and imports (WP-049b S4b)
    "AssetBulkAction": "asset_bulk_action",
    "AssetBulkStatus": "asset_bulk_status",
    "AssetBulkOutcome": "asset_bulk_outcome",
    "AssetBulkChanges.holder_kind": "asset_holder_kind",
    "AssetImportStatus": "asset_import_status",
    "AssetImportOut.file_format": "people_import_format",
    "ImportKind": "asset_import_kind",
    "ImportMatch": "asset_import_match",
    "ImportMode": "asset_import_mode",
    "MergeSide": "asset_merge_side",
    # CI merges and imports (WP-053 S4b)
    "CiMergeSide": "cmdb_merge_side",
    "CiImportKind": "cmdb_import_kind",
    "CiImportMode": "cmdb_import_mode",
    "CiImportMatch": "cmdb_import_match",
    "CiImportStatus": "cmdb_import_status",
    "CiImportOut.file_format": "people_import_format",
    # Asset financials (WP-049b s2)
    "DepreciationChoice": "asset_depreciation",
    "CostKind": "asset_cost_kind",
    "RateState": "people.cost_rate.state",  # a person's cost per hour (REQ-INC-068)
    "TermsSource": "asset_terms_source",
    # Labels, audits, scans and the overdue rule (WP-049b s3)
    "AssetChangeOriginOut.kind": "asset_change_origin",
    "AssetChangeOriginOut.reason_code": "asset_change_reason",
    "AuditFix": "asset_audit_fix",
    "AuditItemKind": "asset_audit_item_kind",
    "AuditItemResult": "asset_audit_result",
    "AuditKind": "asset_audit_kind",
    "AuditMarkMethod": "asset_audit_method",
    "AuditScanIn.result": "asset_audit_result",
    "AuditState": "asset_audit_state",
    "AuditHolderIn.kind": "asset_holder_kind",
    "LabelJobStatus": "asset_label_job_status",
    "LabelLayout": "asset_label_layout",
    "LabelTarget": "asset_label_target",
    "LabelsIn.language": "locale",
    "OverdueAction": "asset_overdue_action",
    "ScanFailure": "asset_scan_failure",
    "ScanResult": "asset_scan_result",
    "ScanSource": "asset_scan_source",
    "ScanType": "asset_scan_type",
    "Symbology": "asset_label_symbology",
    "AssetStateCategory": "asset_state_category",
    "AssetDisposalIn.method": "asset_disposal_method",
    "AssetHolderIn.kind": "asset_holder_kind",
    "AssetLinkIn.kind": "asset_link_kind",
    "AssetDisposalIn.components": "asset_components_choice",
    # WP-065 B9 (D-232): disposal approval.
    "DisposalRequestIn.method": "asset_disposal_method",
    "DisposalRequestIn.components": "asset_components_choice",
    "DisposalStageIn.rule": "po_approval_rule",
    "DisposalApprovalMode": "asset_disposal_approval_mode",
    "DisposalRequestStatus": "asset_disposal_request_status",
    "DataWipeMethod": "asset_wipe_method",  # D-257: how a device's data was wiped
    "AcknowledgementOut.status": "asset_ack_status",
    "AssetGroupIn.kind": "asset_group_kind",
    "LoanOut.status": "asset_loan_status",
    "LoanReturnIn.outcome": "asset_return_outcome",
    # WP-049b s1: the stock ledger and bookings ahead
    "AssetMovementOut.kind": "asset_movement_kind",
    "AssetAllocationIn.recipient_kind": "asset_recipient_kind",
    "AssetBookingOut.status": "asset_booking_status",
    "AssetBookingOut.channel": "asset_booking_channel",
    "AssetGroupOut.kind": "asset_group_kind",
    "AcknowledgementAnswerIn.channel": "asset_ack_channel",
    "AssetTypeCategory": "asset_type_category",
    "AssetTypeKind": "asset_type_kind",
    # SLA set-up (WP-025)
    "ActionKind": "sla_action_kind",
    "Anchor": "sla_level_anchor",
    "RecipientKind": "sla_recipient_kind",
    "HolidayPart": "sla_holiday_part",
    "CalendarSource": "sla_calendar_source",
    "PriorityRule": "sla_priority_rule",
    "ReopenRule": "sla_reopen_rule",
    "TargetKind": "sla_target_kind",
    # The record's SLA panel (WP-025 s2)
    "SlaTargetOut.kind": "sla_target_kind",
    "SlaTargetOut.state": "sla_target_state",
    "SlaLevelRunOut.anchor": "sla_level_anchor",
    "SlaLevelRunOut.state": "sla_run_state",
    "SlaTargetOut.met_how": "sla_met_how",
    "WorkItemSlaOut.reason": "sla_applied_reason",
    "WorkItemSlaOut.chosen_by": "sla_chosen_by",  # REQ-SLA-008 (WP-048a S2)
    "SlaReapplyJobOut.status": "sla_reapply_status",  # REQ-SLA-031 (WP-048a S2)
    "ImpactRecordOut.type": "work_item_type",  # REQ-PRB-007 AC2
    "PortalTypeCount.type": "work_item_type",  # portal pass G1: the home tile per tab
    "PortalWaitingOut.kind": "portal_waiting",  # portal pass fix 4: a card's "waiting on"
    "SlaPolicyTestCheckedOut.outcome": "sla_test_outcome",  # REQ-SLA-032
    "NotifySet": "notify_set",  # REQ-NTF-025
    "CandidateOut.outcome": "assignment_candidate",  # REQ-ASG-015
    "RuleCheckOut.outcome": "routing_rule_check",  # REQ-ASG-015
    "SlaReapplyJobOut.failure_code": "sla_reapply_failure",  # lane B, #757
    "TargetUnit": "sla_target_unit",
    "WeekPreset": "sla_week_preset",
    # Mailboxes (WP-024)
    "AfterFetch": "mailbox_after_fetch",
    "ConnectionSecurity": "mailbox_security",
    "MailboxCreates": "mailbox_creates",
    "MailboxState": "mailbox_state",
    "UnknownSenders": "mailbox_unknown_senders",
    # Microsoft 365 and Gmail mailboxes (WP-024 session 2)
    "MailboxProtocol": "mailbox_protocol",
    "AuthModel": "mailbox_auth_model",
    "CredentialKind": "mailbox_credential_kind",
    "WaitingOut.outcome": "mail_outcome",
    # Connector catalogue (WP-040)
    "ConnectorCategory": "connector_category",
    "ConnectorStatus": "connector_status",
    "SecretType": "secret_type",
    # WP-065 I1: an import source's connector, mode and credential type.
    "ImportSourceIn.connector": "import_source_connector",
    "ImportSourceIn.mode": "import_mode",
    "ImportSourceCredentialIn.secret_type": "secret_type",
    # Notifications (WP-023)
    "NotificationCategory": "notification_category",
    # Tasks, worklogs and links (WP-020e)
    "TaskStatus": "task_status",
    "TaskPriority": "task_priority",
    "LabelPosition": "form_label_position",  # WP-046a S5b
    "RuleAction": "form_rule_action",
    "WorklogType": "worklog_type",
    "LinkKind": "link_kind",
    "PortalSettingsOut.search_sources[]": "portal.search.group",
    "WorkItemTypeCode": "work_item_type",
    "WorkItemLinkOut.relation": "link_relation",
    "WorkItemTaskMoveIn.direction": "task_move_direction",
    # Incident lists and bulk jobs (WP-020d)
    "BulkAction": "bulk_action",
    "BulkOutcome": "bulk_outcome",
    "BulkStatus": "bulk_status",
    "ViewVisibility": "view_visibility",
    "RowColourBy": "row_colour_by",  # WP-046b S3a (REQ-INC-115)
    "ListLayout": "list_layout",  # WP-046b S3b (REQ-INC-111)
    "BoardGroupBy": "board_group_by",
    "RequesterCancel": "requester_cancel",  # WP-046b S5 (REQ-INC-148)
    "CancellationDeciders": "cancellation_deciders",  # WP-046b S5 condition 1
    "NotificationChannel": "notification_channel",
    "ConditionOperator": "notification_condition_operator",
    "NotificationDeliveryOut.state": "notification_state",
    # Dashboard widgets, decision D-114
    "FlowSpec.bucket": "report_bucket",
    "RecordsSpec-Input.sort": "dashboard_records_sort",
    "RecordsSpec-Output.sort": "dashboard_records_sort",
    # Knowledge (WP-033)
    "ArticleIn.language": "locale",
    "ArticleIn.requesters": "kb_requesters",
    "ArticlePatch.requesters": "kb_requesters",
    "TopicIn.requesters": "kb_requesters",
    "TopicPatch.requesters": "kb_requesters",
    "VoteIn.reason": "kb_vote_reason",
    "RecordRef.how": "kb_link_source",
    # API keys (WP-041)
    "ApiKeyOut.status": "api_key_status",
    "ApiKeyCreatedOut.status": "api_key_status",
    "ApiKeyOut.out_of_policy[]": "api_key_policy_gap",  # WP-057 S4a (REQ-SEC-037)
    "ApiKeyCreatedOut.out_of_policy[]": "api_key_policy_gap",
    "ScopeOut.access": "api_scope_access",
    # Knowledge on incidents (WP-033 session 4)
    "ApplyIn.audience": "kb_apply_audience",
    "ApplyIn.language": "locale",
    "ApplyIn.mode": "kb_apply_mode",
    "FindingOut.field": "kb_personal_field",
    "FindingOut.kind": "kb_personal_data",
    # Reports (WP-035)
    "ChartType": "report_chart",
    "DateBucket": "report_bucket",
    "ResultOrder": "report_order",
    "ReportExportIn.content": "report_export_content",
    "ReportExportIn.format": "report_export_format",
    "WidgetAppendIn.size": "widget_size",
    "ExportFormatsOut.formats[]": "report_export_format",
    "ReportExportIn.language": "locale",
    "ReportRecordsIn.language": "locale",
    "ReportRunIn.language": "locale",
    "ArchiveIn.language": "locale",  # WP-046a S2: the zip manifest's language
    "ReportExportOut.status": "report_export_status",
    "ReportSettingsOut.week_start": "report_week_start",
    "ReportSettingsPatch.week_start": "report_week_start",
    "ReportEmailIn.content": "report_export_content",
    "ReportEmailIn.format": "report_export_format",
    "ReportScheduleIn.content": "report_export_content",
    "ReportScheduleIn.format": "report_export_format",
    "ReportScheduleIn.frequency": "report_frequency",
    "ReportScheduleOut.content": "report_export_content",
    "ReportScheduleOut.format": "report_export_format",
    "ReportScheduleOut.frequency": "report_frequency",
    "ReportScheduleOut.status": "report_schedule_status",
    "AuditActorType": "audit_actor_type",
    "AuditCategory": "audit_category",
    "AuditClient": "audit_client",
    "AuditOutcome": "audit_outcome",
    "SignInOutcome": "sign_in_outcome",  # WP-057 S1a (REQ-AUD-015)
    "SignInMethod": "sign_in_method",
    "SignInApp": "sign_in_app",
    "SsoRequired": "sso_required_mode",  # WP-057 S1b (REQ-SEC-009)
    "FingerprintStatus": "audit_fingerprint_status",  # WP-064 S2 (ADR-046)
    "ExportFilter": "audit_export_filter",
    "AuditExportIn.format": "audit_export_format",
    "ReadCategory": "audit_read_category",
    "SystemLogCode": "system_log_code",
    "SystemLogSeverity": "system_log_severity",
    "DomainState": "verified_domain_state",
    "AnnouncementAction": "announcement_action",
    "AnnouncementAudience": "announcement_audience",
    "AnnouncementSeverity": "announcement_severity",
    "AnnouncementStatus": "announcement_status",
    # Contracts (WP-054 S1).
    "ContractStatus": "contract_status",
    "ContractTerm": "contract_term",
    "ContractItemKind": "contract_item_kind",
    "ContractAction": "contract_action",
    "ContractView": "contract_view",
    "ContractTypeIn.colour": "contract_type_colour",  # REQ-CON-002
    # Purchase orders (WP-065 B1).
    "PoStatus": "purchase_order_status",
    "PoLineKind": "purchase_order_line_kind",
    "LinePeriod": "contract_line_period",  # WP-065 B6
    "EntitlementUnit": "contract_entitlement_unit",
    "MatchState": "invoice_match_state",  # WP-065 B5
    "MatchReason": "invoice_match_reason",
    "PoAction": "purchase_order_action",
    "PoView": "purchase_order_view",
    "AnnouncementVisibility": "announcement_visibility",
    "HistoryEntryOut.actor_type": "actor_type",
    "KbHistoryEntryOut.actor_type": "actor_type",
    "HistoryEntryOut.kind": "change_kind",
    "HistoryEntryOut.source": "change_source",
    "CheckStatus": "check_status",
    "EffectivePermission.scope": "scope",
    "EffectivePermission.scopes[]": "scope",
    "GrantIO.scope": "scope",
    # ADM-024 (A): a person's access, explained.
    "AccessExplainedOut.source": "access_explain_source",
    "ExplainedGrantOut.scope": "scope",
    "DroppedGrantOut.scope": "scope",
    "DroppedGrantOut.covered_by_scope": "scope",
    "OriginKind": "access_origin",
    "DropReason": "access_dropped",
    "BlockReason": "access_blocked",
    # ADM-024 (B): may a person open a record, and why.
    "RecordAccessOut.action": "access_action",
    "RecordAccessOut.source": "access_explain_source",
    "GrantVerdictOut.scope": "scope",
    "DroppedOut.scope": "scope",
    "FieldStateOut.mode": "field_mode",
    "PermissionOut.scopes[]": "scope",
    "Edition": "edition",
    "EntitlementState": "entitlement_state",
    "FailureReason": "failure_reason",
    "Feature": "feature",
    "LimitKey": "limit",
    "NavLayout": "nav_layout",
    "FormDensity": "form_density",
    # Personal preferences (WP-042): the same labels as the shared theme and instance settings.
    "ThemeMode": "appearance.theme",
    "UserOut.week_start": "instance.week_start",
    "UserOut.time_format": "instance.time_format",
    "UserOut.digits": "preferences.digits",
    "UserOut.urdu_script": "preferences.urdu_script",
    "Op": "filter_op",
    "ReadinessResponse.status": "readiness_status",
    "ReadinessResponse.event_delivery": "event_delivery_state",
    "StateReason": "entitlement_reason",
    "PausedCategory": "read_only_paused",  # ADR-055 (D-201): the read-only banner's list
    "TenantStatus": "tenant_status",
    "UserDetail.locale": "locale",
    "UserDetail.status": "user_status",
    "UserOut.locale": "locale",
    "UserType": "user_type",
    "PersonType": "user_type",  # the types a person can be given (WP-040: never `service`)
    "SyncScope": "sync_scope",  # who a directory syncs (WP-040 session 2)
    "SourceKind": "group_mapping_source",  # where a group mapping's groups come from (WP-057 S5c)
    "Security": "ldap_security",  # how an AD/LDAP directory is reached (WP-040, D-118)
    "Vendor": "ldap_vendor",  # which kind of directory
    "EmailFrom": "email_from",
    "ActionMode": "rule_action_mode",
    "AssignMethod": "assign_method",
    "Availability": "availability",
    "RuleActionIO.kind": "rule_action_kind",
    "TriggerActionIO.kind": "trigger_action_kind",
    "RuleEvent": "rule_event",
    "RuleState": "rule_state",
    "TriggerEvent": "trigger_event",
    "Relative": "transition_relative",
    "TriggerActionKind": "trigger_action_kind",
    "LoopStop": "loop_stop",
    "FieldKind": "rule_field_kind",
    "IdentitySettingsOut.password_policy_state": "password_policy_state",
    "InvitationOut.status": "invitation_status",
    "InvitationOut.delivery": "invitation_delivery",
    "AccountSecurityOut.mfa_mode": "mfa_mode",
    "MfaRoleOut.mode": "mfa_mode",
    "SignInOut.method": "sign_in_method",
    "SignInOut.outcome": "sign_in_outcome",
    "AccessSettingsIn.technician_scope": "technician_scope",
    "AccessSettingsOut.technician_scope": "technician_scope",
    "SsoBody.preset": "sso_preset",
    "SsoOut.preset": "sso_preset",
    "SsoOut.protocol": "sso_protocol",
    "SsoOut.state": "sso_state",
    "SsoTestResultOut.status": "sso_test_status",
    "ImportOut.file_format": "people_import_format",
    "ImportOut.match_on": "people_import_match",
    "ImportOut.status": "people_import_status",
    "Channel": "work_item_channel",
    "Impact": "impact",
    "Priority": "priority",
    "PrioritySource": "priority_source",
    "ReasonList": "reason_list",
    "ReasonMode": "reason_mode",
    "Scale": "scale",
    "StatusCategory": "status_category",
    "Urgency": "urgency",
    "WorkItemAction": "work_item_action",
    "PickList": "pick_list",
    # The stage engine and releases (WP-058a)
    "RailState": "rail_state",
    "ReleaseRisk": "release_risk",
    "ChangeCopyIn.parts[]": "change_copy_part",  # WP-045a (REQ-CHG-003)
    "RiskLevel": "risk_level",  # WP-045b (REQ-CHG-056)
    "BoardRule": "change_board_rule",  # WP-045b S2 (REQ-CHG-042)
    "BoardChoice": "change_board_choice",  # WP-045b S3 (REQ-CHG-041)
    "WindowKind": "change_window_kind",  # WP-045c (REQ-CHG-075, -076)
    "WindowMode": "change_window_mode",  # WP-045c (REQ-CHG-077)
    "WindowOut.repeat": "window_repeat",  # D-156: none, weekly, monthly
    "WindowIn.repeat": "window_repeat",
    "WindowPatch.repeat": "window_repeat",
    "ConflictKind": "change_conflict",  # WP-045c (REQ-CHG-073, -074)
    "Watched": "reapproval_field",  # WP-045b S4 (REQ-CHG-053)
    "OnChange": "reapproval_effect",
    "StageOutcome": "stage_outcome",
    "DowntimePhase": "downtime_phase",
    "LevelRule": "approval_rule",
    "TemplateField": "work_item.field",
    "DeliveryReason": "delivery_reason",
    "DeliveryState": "delivery_state",
    "EntryKind": "entry_kind",
    "FirstResponseAction": "first_response_action",
    "CommandField": "mail_command_field",  # WP-046a S6: what a mail may set
    "BlockKind": "mail_block_kind",  # WP-046a S6: what a block rule looks at
    "FollowReason": "follow_reason",
    "ReplyMode": "reply_mode",
    "TypingIn.state": "typing_state",
    "Visibility": "visibility",
    "WorkItemHistoryEntryOut.actor_type": "actor_type",
    "WorkItemHistoryEntryOut.kind": "change_kind",
    "WorkItemHistoryEntryOut.source": "change_source",
    # Files (WP-022)
    "Disposition": "file_disposition",
    "FileState": "file_state",
    "Kind": "file_kind",
    "OwnerType": "file_owner_type",
    # Branding and domains (WP-017).
    "CheckCode": "branding.check",
    "DomainStatus": "domain_status",
    "TlsMode": "domain_tls_mode",
    "TlsStatus": "domain_tls_status",
    "StatusOut.warnings[]": "file_warning",
    # Custom fields (WP-026)
    "ChoiceDisplay": "custom_field_display",
    "CustomFieldEntity": "custom_field_entity",
    "FieldType": "custom_field_type",
    "IndexState": "custom_field_index_state",
    "SealState": "custom_field_seal_state",
    # The service catalog (WP-030)
    "ApprovalStatus": "approval_status",
    "OnBehalfScope": "work_item_on_behalf_scope",
    # WP-030 s2: the approval engine.
    "ApprovalState": "approval_state",
    "ApproverOrigin": "approval_origin",
    "Decision": "approval_decision",
    "DecisionChannel": "approval_channel",
    "RouteReason": "approval_route_reason",
    "ApproverKind": "catalog_approver_kind",
    "StageRule": "approval_rule",  # WP-047a S2a: the level engine's codes (LevelRule)
    "SkipReason": "approval_skip_reason",
    "AutoReason": "approval_auto_reason",  # WP-047a S2b (REQ-SR-033)
    # WP-047a S3a (REQ-SR-034, -037)
    "Addressee": "approval_clarification_addressee",
    "ClarificationState": "approval_clarification_state",
    "EscalationTarget": "approval_escalate_to",
    "RestartOn": "restart_on",  # WP-047a S3b (REQ-SR-041)
    "LinkOnlyRefusal": "errors.field",  # D-244: the editor shows the save refusal's own message
    # catalog administration (WP-031)
    "ItemKind": "catalog_item_kind",
    "ItemStatus": "catalog_item_status",
    "QuestionAudience": "catalog_question_audience",
    "ItemAudience": "catalog_item_audience",
    "QuestionKind": "catalog_question_kind",
    "IndexFailure": "custom_field_index_error",
    # The portal (WP-028)
    "PortalStatus": "portal_status",
    "KnownProblem": "known_problem",  # WP-044c D15 (REQ-PRB-075)
    # WP-044c D16 (REQ-PRB-068): repeat incident rules
    "RepeatRuleOut.match": "repeat_match",
    "RepeatRuleIn.match": "repeat_match",
    "RepeatRulePatch.match": "repeat_match",
    "RepeatHandleIn.outcome": "repeat_outcome",
    "PortalReach": "portal_reach",
    "PortalState": "portal_state",
}


def enums(schemas: dict[str, Any]) -> Iterator[tuple[str, list[str]]]:
    """(location, values) for every enum in the component schemas."""
    for name, schema in schemas.items():
        if "enum" in schema:
            yield name, schema["enum"]
        for prop, spec in schema.get("properties", {}).items():
            if "enum" in spec:
                yield f"{name}.{prop}", spec["enum"]
            if "enum" in spec.get("items", {}):  # list of codes, e.g. scopes: [...]
                yield f"{name}.{prop}[]", spec["items"]["enum"]


@pytest.fixture
def contract_enums(openapi_contract: dict[str, Any]) -> list[tuple[str, list[str]]]:
    return list(enums(openapi_contract["components"]["schemas"]))


def test_every_enum_in_the_contract_has_a_label_prefix(
    contract_enums: list[tuple[str, list[str]]],
) -> None:
    unmapped = sorted(location for location, _ in contract_enums if location not in ENUM_PREFIXES)
    assert unmapped == [], "add these to ENUM_PREFIXES (and their labels)"
    assert len(contract_enums) >= 14  # the walker must find the enums at all


@pytest.mark.parametrize("locale", ["en", "ar"])
def test_every_enum_value_has_a_label(
    locale: str, contract_enums: list[tuple[str, list[str]]]
) -> None:
    keys = label_keys(locale)
    missing = sorted(
        f"{ENUM_PREFIXES[location]}.{value}"
        for location, values in contract_enums
        if location in ENUM_PREFIXES
        for value in values
        if f"{ENUM_PREFIXES[location]}.{value}" not in keys
    )
    assert missing == [], f"add these keys to packages/labels/src/resources/{locale}.ts"

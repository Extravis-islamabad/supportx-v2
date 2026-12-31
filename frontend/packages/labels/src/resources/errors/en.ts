// errors labels (see ../README.md). English is the reference.
export const en = {
  'checklist_import_failure.not_text': 'The file is not a UTF-8 text (CSV) file.',
  'checklist_import_failure.too_large': 'The file is larger than 5 MB.',
  'checklist_import_failure.too_many_columns': 'A row has more than 40 columns.',
  'checklist_import_failure.too_many_rows': 'The file has more than 5,000 rows.',
  'checklist_import_reason.empty': 'Empty row',
  'checklist_import_reason.too_many_items': "Past the checklist's item limit",
  'checklist_import_reason.value_too_long': 'Longer than 500 characters',
  'errors.action_link_expired': 'This link has expired. Open the request in the app instead.',
  'errors.action_link_not_found': 'This link is not valid.',
  'errors.action_link_revoked': 'This is no longer needed: the request was decided or withdrawn.',
  'errors.action_link_sign_in_required': 'Sign in to approve or reject this request.',
  'errors.action_link_stale': 'The request changed since this link was sent. Open it in the app.',
  'errors.action_link_used': 'This link has already been used.',
  'errors.admin_email_in_use': 'This email address already belongs to another account.',
  'errors.admin_inactive': 'This person is inactive. Reactivate them first.',
  'errors.admin_not_a_technician': 'The administrator must be a technician.',
  'errors.ai_call_not_found': 'This AI answer does not exist or is not yours.',
  'errors.ai_feature_off': 'This AI feature is switched off for your organisation.',
  'errors.ai_mask_pattern_name_taken': 'Another pattern already has this name.',
  'errors.ai_mask_patterns_too_many': 'You can have at most {{max}} masking patterns.',
  'errors.ai_not_configured':
    "AI isn't set up on this server. Ask your administrator to connect a model.",
  'errors.ai_output_unsafe':
    "The AI's answer was withheld: it did not pass the check for harmful content. Try again, or write it yourself.",
  'errors.ai_record_not_visible': 'You cannot see this record, so AI cannot work on it.',
  'errors.ai_summary_nothing':
    'There is nothing to summarise yet: no description, replies or notes.',
  'errors.ai_unavailable': 'The AI model is not answering. Try again in a moment.',
  'errors.ai_writing_instruction_required': 'Say what the text should say.',
  'errors.ai_writing_language_required': 'Choose the language to translate into.',
  'errors.ai_writing_text_required': 'Write some text first, then ask for help with it.',
  'errors.alias_not_found': 'No record you can open has this number now.',
  'errors.already_known_error': '{{display_id}} is already a known error.',
  'errors.already_major': '{{display_id}} is already a major incident.',
  'errors.already_on_version': 'This run is already on that version.',
  'errors.already_taken': '{{taken_by}} has just taken this. Reload to see it.',
  'errors.already_yours': 'It is already assigned to you.',
  'errors.announcement_not_found': 'This announcement does not exist or is not available to you.',
  'errors.api_key_allowlist_invalid':
    'Enter up to 20 valid addresses or networks, such as 10.0.0.0/8.',
  'errors.api_key_expired': 'This API key has expired.',
  'errors.api_key_expiry_past': 'The expiry date must be in the future.',
  'errors.api_key_expiry_required':
    'Choose an expiry date: your organisation does not allow keys that never expire.',
  'errors.api_key_expiry_too_far': 'A key can last at most one year.',
  'errors.api_key_invalid': 'This API key is not valid.',
  'errors.api_key_ip_refused': 'This API key may not be used from this address.',
  'errors.api_key_name_invalid': 'Enter a name of up to 100 characters.',
  'errors.api_key_not_allowed': 'API keys cannot be used here: sign in through the browser.',
  'errors.api_key_not_found': 'This API key does not exist or is not yours.',
  'errors.api_key_owner_inactive': 'The owner of this API key is no longer active.',
  'errors.api_key_owner_managed':
    "This key belongs to a connector's, workflow's or import source's identity, which can't hold API keys. Make a key for a service account instead.",
  'errors.api_key_owner_not_service':
    'Keys for someone else can only belong to a service identity.',
  'errors.api_key_revoked': 'This API key has been revoked.',
  'errors.api_key_scope_unknown': 'Choose at least one of the scopes offered.',
  'errors.api_key_vendor_support': "An Extravis support account can't hold API keys.",
  'errors.api_keys_people_off': 'Your organisation does not let people make their own API keys.',
  'errors.api_keys_unavailable': 'API keys are not set up on this installation.',
  'errors.api_scope_missing': 'This API key does not have the scope {{scope}}.',
  'errors.approval_changed': 'This approval changed meanwhile. Open it again.',
  'errors.approval_closed': 'This approval is already decided or no longer needed.',
  'errors.approval_delegation_not_found': 'This delegation no longer exists.',
  'errors.approval_expired': 'This approval expired before it was decided.',
  'errors.approval_limit_not_found': 'This approval limit no longer exists.',
  'errors.approval_limit_overlap': 'This overlaps another approval limit for {{currency}}.',
  'errors.approval_limits_no_band':
    "This order's total falls outside the approval limits for {{currency}}. Ask an administrator to cover it.",
  'errors.approval_limits_no_currency':
    'No approval limits are set for {{currency}} orders. Ask an administrator to add them.',
  'errors.approval_limits_stage_empty':
    'Approval stage {{stage}} has nobody who can approve. Ask an administrator to fix the approval limits.',
  'errors.approval_not_found': 'This approval was not found.',
  'errors.approval_not_running':
    '{{display_id}} has no approval waiting, so its approvers can no longer be changed.',
  'errors.approval_one_by_one':
    'This one is decided on its own, with its amount in view: open it to approve.',
  'errors.approval_own_request':
    'You cannot approve your own request through a group you belong to.',
  'errors.approval_own_side':
    "You raised this, or are deciding for the person who did, so you can't approve it.",
  'errors.approval_pending': '{{display_id}} already waits for an approval.',
  'errors.approval_segregation': 'You cannot approve your own request.',
  'errors.approvals_unavailable': "Approvals can't be requested right now. Try again later.",
  'errors.archive_busy': 'You already have two downloads running. Try again in a minute.',
  'errors.archive_too_large': 'These files come to more than {{max_mb}} MB. Pick fewer files.',
  'errors.archive_too_many_files': 'You can download up to {{max}} files at once.',
  'errors.asset_acknowledgement_answered': 'You have already answered this one.',
  'errors.asset_acknowledgement_not_found':
    "That acknowledgement isn't yours, or no longer exists.",
  'errors.asset_already_disposed': 'This asset already has a disposal record.',
  'errors.asset_assigned_elsewhere':
    'This asset is assigned to someone else. Free it before handing it over.',
  'errors.asset_audit_closed': 'This audit is closed and can no longer change.',
  'errors.asset_audit_item_not_found': 'That item is not part of this audit.',
  'errors.asset_audit_not_auditor': 'Only the auditors named on this audit can mark its items.',
  'errors.asset_audit_not_draft': 'This audit has already started.',
  'errors.asset_audit_not_found': "This audit does not exist, or you can't see it.",
  'errors.asset_audit_not_running': 'This audit is not running: start it first.',
  'errors.asset_audit_scope_frozen':
    'The scope is fixed once an audit starts: only the name, description, end date and auditors can change.',
  'errors.asset_audit_too_large': 'This scope holds more than {{max}} assets: narrow it down.',
  'errors.asset_batch_not_found': 'That batch is not at this site.',
  'errors.asset_book_for_yourself': 'In the portal you can book only for yourself.',
  'errors.asset_booked': '{{asset}} is booked for part of that time.',
  'errors.asset_booking_not_found': 'This booking no longer exists.',
  'errors.asset_booking_not_open': 'This booking was already handed over or cancelled.',
  'errors.asset_booking_taken':
    'That time is already taken. The next free day starts {{next_free}}.',
  'errors.asset_bulk_empty': 'Choose at least one asset.',
  'errors.asset_bulk_job_not_found': 'This bulk change was not found.',
  'errors.asset_bulk_too_many': 'Choose at most {{max}} assets at once.',
  'errors.asset_consumable_batch_tracking_fixed':
    'Batch tracking is chosen when a consumable is added and cannot be switched later. Add the product again as a new consumable instead.',
  'errors.asset_consumable_exists': 'This product is already kept as a consumable.',
  'errors.asset_consumable_has_stock':
    'There are still {{quantity}} in stock. Allocate or adjust them to zero first.',
  'errors.asset_consumable_not_found': 'This consumable no longer exists.',
  'errors.asset_copy_limit': 'Make between 1 and {{max}} copies at once.',
  'errors.asset_cost_not_found': 'This cost line no longer exists.',
  'errors.asset_disposal_approval_not_required':
    'This asset can be disposed of directly: its disposal needs no approval.',
  'errors.asset_disposal_component_wipe_required':
    "This asset's component {{asset}} stores data: record how it was wiped before disposing of them together.",
  'errors.asset_disposal_needs_approval':
    'Disposing of this asset needs an approved disposal request first.',
  'errors.asset_disposal_no_stages':
    'Disposal approval has no approval stages. Ask an administrator to set them.',
  'errors.asset_disposal_not_found': 'This asset has no disposal record.',
  'errors.asset_disposal_request_closed': 'This disposal request is already closed.',
  'errors.asset_disposal_request_not_approved':
    "This disposal request is not approved, so the asset can't be disposed of yet.",
  'errors.asset_disposal_request_not_found': 'This asset has no disposal request.',
  'errors.asset_disposal_request_open': 'This asset already has an open disposal request.',
  'errors.asset_disposal_too_many_approvers':
    'Approval stage {{stage}} names more than {{max}} people. Ask an administrator to narrow it.',
  'errors.asset_disposal_wipe_exists':
    'This asset already has a data-wipe record: change that one instead.',
  'errors.asset_disposal_wipe_not_found': 'This asset has no data-wipe record (any more).',
  'errors.asset_disposal_wipe_required':
    'This device stores data: record how it was wiped before disposing of it.',
  'errors.asset_disposed_read_only':
    'This asset is disposed, so it is read-only. Changing it needs the permission to change disposed assets.',
  'errors.asset_field_not_allowed':
    "Through your ticket you can change only this asset's state, location, notes and fitted parts. Ask an asset manager for anything else.",
  'errors.asset_group_dynamic':
    "A dynamic group's members come from its filter; change the filter instead.",
  'errors.asset_group_name_taken': 'Another group already has this name.',
  'errors.asset_group_not_found': 'That group no longer exists.',
  'errors.asset_handover_end_of_life':
    "This asset is retired or disposed, so it can't be handed over.",
  'errors.asset_has_components':
    'It has fitted components ({{count}}): detach them or dispose of them too.',
  'errors.asset_import_cell_too_long': 'A cell in row {{detail}} is longer than 5,000 characters.',
  'errors.asset_import_exists': 'A record with this key already exists, and the import only adds.',
  'errors.asset_import_file_empty': 'The file has no rows to import.',
  'errors.asset_import_file_not_readable': 'Use a CSV file or an Excel workbook ({{xlsx}}).',
  'errors.asset_import_file_not_utf8': 'Save the CSV file as UTF-8 and try again.',
  'errors.asset_import_file_too_large': 'The file is larger than {{max_mb}} MB.',
  'errors.asset_import_file_unsafe':
    'The workbook unpacks to far more than its size, so it was not opened.',
  'errors.asset_import_mapping_columns':
    'The file has {{expected}} columns, but {{found}} were matched. Choose the file again.',
  'errors.asset_import_mapping_duplicate':
    'Column {{column}} is matched to a field another column already fills.',
  'errors.asset_import_mapping_invalid':
    'The column matching could not be read. Match the columns again.',
  'errors.asset_import_mapping_required': 'Match a column to each required field.',
  'errors.asset_import_mapping_unknown_field':
    'Column {{column}} is matched to a field this import cannot fill.',
  'errors.asset_import_match_invalid': 'This kind of file cannot be matched that way.',
  'errors.asset_import_no_header': 'The first row must name the columns.',
  'errors.asset_import_no_match': 'No record matches this row, and the import only updates.',
  'errors.asset_import_not_checked': 'Only a checked file can be imported. Check it again.',
  'errors.asset_import_not_found': 'This import was not found.',
  'errors.asset_import_too_many_columns': 'The file has more than 40 columns.',
  'errors.asset_import_too_many_rows': 'More than {{max_rows}} rows. Split the file.',
  'errors.asset_label_job_not_found': "These labels don't exist, or someone else asked for them.",
  'errors.asset_label_job_not_ready': 'The labels are not ready to download.',
  'errors.asset_label_print_not_found': 'That print is no longer in the label history.',
  'errors.asset_labels_failed': 'The labels could not be made. Try again.',
  'errors.asset_labels_too_large': 'The labels would make too large a file: print fewer at once.',
  'errors.asset_life_cycle_in_use':
    'Product types still use this life cycle ({{used}}). Move them to another one first.',
  'errors.asset_life_cycle_not_found': 'This life cycle does not exist.',
  'errors.asset_life_cycle_protected':
    "The default life cycle can't be deleted. Make another one the default first.",
  'errors.asset_limit_reached':
    "Every IT asset slot in your organisation's plan is in use. Dispose of an asset or ask your administrator to add more.",
  'errors.asset_link_exists': 'These two assets are already linked that way.',
  'errors.asset_link_not_found': 'That link no longer exists.',
  'errors.asset_loan_not_found': 'That loan is closed or no longer exists.',
  'errors.asset_merge_booking_clash':
    '{{asset}} is already booked from {{starts_at}} to {{ends_at}}, the same time as a loan or booking that would move to it. Change that booking before merging.',
  'errors.asset_merge_both_on_loan':
    '{{asset}} and {{merged}} are both on loan. Take one of them back before merging.',
  'errors.asset_merge_loan_clash':
    '{{asset}} is on loan {{loan}} until {{ends_at}}, the same time as a booking that would move to it. Change that booking or take the asset back before merging.',
  'errors.asset_merge_nested': 'One of these assets is fitted to the other. Take it out first.',
  'errors.asset_merge_same': 'Choose two different assets.',
  'errors.asset_merge_site_not_managed':
    'You do not manage assets at both sites, so these cannot be merged.',
  'errors.asset_merge_survivor_held':
    '{{asset}} is already held by someone else. Take it back from them first, or keep the other asset.',
  'errors.asset_merged': 'This asset was merged into another one.',
  'errors.asset_move_not_allowed': "This asset can't move to that state from where it is now.",
  'errors.asset_move_not_allowed_through_ticket':
    'Retiring or disposing of an asset is not done through a ticket. Ask an asset manager.',
  'errors.asset_no_default_state':
    'There is no default state to move the asset to. Ask an admin to check the asset states.',
  'errors.asset_no_disposed_state':
    'There is no disposed state to move the asset to. Ask an admin to check the asset states.',
  'errors.asset_not_a_component':
    'Only a component that nobody holds can be fitted through your ticket. Ask an asset manager to give out a whole asset.',
  'errors.asset_not_bookable':
    '{{asset}} cannot be booked: only loanable assets that are not retired or disposed can be.',
  'errors.asset_not_found': "This asset no longer exists, or you can't see it.",
  'errors.asset_not_loanable': "{{asset}} can't be loaned: it isn't loanable, or isn't in stock.",
  'errors.asset_not_on_this_loan': "That asset isn't out on this loan.",
  'errors.asset_note_not_found': 'This note no longer exists.',
  'errors.asset_on_loan': '{{asset}} is already out on a loan.',
  'errors.asset_portal_booking_off': 'Your organisation does not take bookings in the portal.',
  'errors.asset_product_ambiguous': 'More than one product has this name.',
  'errors.asset_product_not_found': 'This product does not exist.',
  'errors.asset_product_type_has_children':
    'Other product types sit under this one ({{used}}). Move or delete them first.',
  'errors.asset_product_type_in_use': 'Products still use this product type ({{used}}).',
  'errors.asset_product_type_not_found': 'This product type does not exist.',
  'errors.asset_restore_merged':
    'This asset was merged into {{asset}}. Confirm to restore it on its own.',
  'errors.asset_site_not_managed': 'You can only add or move assets to the sites you manage.',
  'errors.asset_state_in_use':
    'Moves in life cycles still use this state ({{used}}). Remove them first.',
  'errors.asset_state_not_found': 'This asset state does not exist.',
  'errors.asset_state_protected':
    "This state is used by loans, disposal or as its category's default, so it can't be deleted.",
  'errors.asset_stock_not_found': 'That stock no longer exists.',
  'errors.asset_stock_ran_out': 'Stock ran out: someone else took the last of it.',
  'errors.asset_stock_rule_exists': 'There is already a minimum for this and this site.',
  'errors.asset_stock_rule_not_found': 'This minimum no longer exists.',
  'errors.asset_stock_short': 'Not enough in stock: only {{available}} available.',
  'errors.assignment_from_identity_provider':
    "This access comes from a group mapping. It changes when the person's group changes, or when an admin removes the mapping.",
  'errors.audit_archive_missing': 'The archive file is no longer in storage.',
  'errors.audit_archive_not_found': 'This archive does not exist.',
  'errors.audit_archive_not_ready': 'Only a verified archive can be restored.',
  'errors.audit_archive_not_restored': 'Restore this archive first to read its entries.',
  'errors.audit_archive_out_of_order':
    'Entries of this month were sealed out of order; ask support to check the audit log.',
  'errors.audit_archive_unsealed':
    'Some entries of this month are not sealed yet, so it cannot be archived.',
  'errors.audit_archive_unverified':
    'The archive did not pass verification when read back from storage.',
  'errors.audit_entry_not_found': 'This audit entry does not exist.',
  'errors.audit_export_not_found': 'This export does not exist.',
  'errors.audit_export_not_ready':
    'This export cannot be downloaded (not ready, failed or expired).',
  'errors.audit_export_too_large': 'Too many entries for one export. Choose a shorter time range.',
  'errors.auth_not_configured': 'Sign-in is not configured for this installation.',
  'errors.authentication_failed': 'The mail server refused the sign-in.',
  'errors.authorization_unavailable':
    'Permissions cannot be checked right now. Please try again shortly.',
  'errors.bad_request': 'The request could not be processed.',
  'errors.brand_colour_contrast':
    'This colour is hard to read: text on it falls below the WCAG AA contrast level. Use the suggested colour or choose a darker one.',
  'errors.branding_not_found': 'This brand was not found.',
  'errors.break_glass_admin_only': 'Only a tenant administrator can name emergency administrators.',
  'errors.break_glass_ip_exempt_needs_break_glass':
    'Only an emergency administrator can be exempt from the IP allow-lists.',
  'errors.break_glass_needs_admin':
    'Only a tenant administrator can be an emergency administrator.',
  'errors.break_glass_needs_mfa':
    'This emergency account needs two-step sign-in set up before it can be used.',
  'errors.break_glass_not_self':
    'Another administrator must name you as an emergency administrator.',
  'errors.bulk_job_not_found': 'This bulk change was not found.',
  'errors.calendar_in_use':
    'Sites or support groups still use this calendar. Give them another calendar first.',
  'errors.calendar_not_found': 'This calendar does not exist or was deleted.',
  'errors.cancellation_already_asked':
    'You have already asked to cancel this. The team will decide.',
  'errors.cancellation_request_not_found': 'There is no ask to cancel waiting on this record.',
  'errors.cannot_block_own_sign_in': 'You cannot block your own sign-in.',
  'errors.cannot_deactivate_self': 'You cannot deactivate yourself.',
  'errors.cannot_publish': 'This announcement cannot be published yet.',
  'errors.cannot_stop_own_sign_in': 'You cannot stop your own sign-in.',
  'errors.catalog_item_in_use':
    'This item has requests, so it cannot be deleted. Retire it instead.',
  'errors.catalog_item_incomplete':
    'The item was not complete at its planned publish time, so it stayed a draft.',
  'errors.catalog_item_not_found': 'This catalogue item does not exist or is not open to you.',
  'errors.catalog_item_not_published': 'This item is not published yet. Publish it first.',
  'errors.catalog_item_nothing_to_discard': 'There are no unpublished changes to discard.',
  'errors.catalog_item_nothing_to_publish': 'There are no unpublished changes to publish.',
  'errors.catalog_item_retired': 'This item is no longer offered, so it cannot be requested again.',
  'errors.catalog_item_unavailable': 'This item is not available to you now.',
  'errors.catalog_item_version_not_found': 'That version of the item could not be found.',
  'errors.category_not_found': 'This category does not exist.',
  'errors.certificate_invalid':
    'The certificate could not be read. Paste the PEM with its private key.',
  'errors.certificate_key_mismatch': 'The private key does not belong to this certificate.',
  'errors.certificate_not_valid_now': 'The certificate has expired or is not valid yet.',
  'errors.certificate_unreadable': 'The certificate cannot be read: paste it in PEM format.',
  'errors.certificate_wrong_host': 'The certificate does not name this domain.',
  'errors.change_source_not_found': 'The record this change was made for was not found.',
  'errors.change_window_blocked':
    'A freeze blocks this time. Choose another time, or someone allowed to may let it go ahead with a reason.',
  'errors.checklist_item_not_found': 'This checklist item is no longer there.',
  'errors.checklist_library_not_found':
    'This library checklist is no longer there or is no longer offered.',
  'errors.checklist_not_found': 'This checklist is no longer there.',
  'errors.clarification_open':
    'A question on this approval is still open. Wait for the answer, or decide.',
  'errors.client_id_invalid': "Enter the sync app's application (client) ID.",
  'errors.closure_rules': 'Some things are needed before this can be done.',
  'errors.cmdb_asset_has_ci': 'This asset already has another configuration item.',
  'errors.cmdb_built_in_locked': 'Built-in types and states keep their code, place and category.',
  'errors.cmdb_business_view_not_found': 'This business view does not exist, or you cannot see it.',
  'errors.cmdb_business_view_not_owner':
    "Only the view's owner or a CMDB administrator can change or remove it.",
  'errors.cmdb_ci_baseline_not_found':
    'This configuration item has no such baseline, or it has been deleted.',
  'errors.cmdb_ci_merged': 'This configuration item was merged into another one.',
  'errors.cmdb_ci_not_found': 'This configuration item does not exist, or you cannot see it.',
  'errors.cmdb_ci_restore_merged':
    'This configuration item was merged into another ({{display_id}}). Restoring it brings it back on its own; nothing moves back.',
  'errors.cmdb_ci_state_in_use': 'Configuration items still hold this state ({{ci_count}}).',
  'errors.cmdb_ci_state_not_found': 'This CI state does not exist.',
  'errors.cmdb_ci_type_change_drops_fields':
    "The new type doesn't have {{field_count}} fields this CI holds values in. Check what would be dropped, then confirm.",
  'errors.cmdb_ci_type_has_fields':
    'Custom fields belong to this type ({{field_count}}). Move or remove them first.',
  'errors.cmdb_ci_type_in_use':
    'This type is still used by {{ci_count}} configuration items and {{type_count}} types below it.',
  'errors.cmdb_ci_type_move_drops_fields':
    'Moving this type would drop custom values held by {{ci_count}} configuration items. Move or widen those fields first.',
  'errors.cmdb_ci_type_not_found': 'This CI type does not exist.',
  'errors.cmdb_ci_version_not_found': 'This configuration item has no version for that time.',
  'errors.cmdb_downtime_not_found': 'This downtime does not exist, or you cannot see it.',
  'errors.cmdb_downtime_synced': 'This downtime comes from another record. Change it there.',
  'errors.cmdb_import_ambiguous_state': 'More than one state has this name: use its code.',
  'errors.cmdb_import_cell_too_long': 'A cell holds more than 5,000 characters.',
  'errors.cmdb_import_duplicate_column': 'The file has the same column twice.',
  'errors.cmdb_import_file_empty': 'The file has no rows.',
  'errors.cmdb_import_file_not_readable': 'Use a CSV file or an Excel workbook (.xlsx).',
  'errors.cmdb_import_file_not_utf8': 'Save the CSV file as UTF-8 and try again.',
  'errors.cmdb_import_file_too_large': 'The file is larger than {{max_megabytes}} MB.',
  'errors.cmdb_import_file_unsafe':
    'The workbook unpacks to far more than its size, so it was not opened.',
  'errors.cmdb_import_missing_column': 'The file lacks a column this import needs.',
  'errors.cmdb_import_not_checked': 'Only a checked file can be imported. Check it again.',
  'errors.cmdb_import_not_found': 'This import was not found.',
  'errors.cmdb_import_too_many_columns': 'A row has more than 40 columns.',
  'errors.cmdb_import_too_many_rows': 'The file has more than {{max_rows}} rows.',
  'errors.cmdb_import_type_required': 'Choose the type of the configuration items in the file.',
  'errors.cmdb_import_unexpected': 'The import stopped unexpectedly. Try again.',
  'errors.cmdb_import_unknown_column': "The file has a column this import doesn't know.",
  'errors.cmdb_import_unknown_impact': 'Use Low, Medium, High or Critical.',
  'errors.cmdb_import_unknown_state': 'No state has this name or code.',
  'errors.cmdb_merge_both_assets':
    'Both configuration items are linked to an asset. Merge the assets first.',
  'errors.cmdb_merge_same': 'Choose two different configuration items.',
  'errors.cmdb_merge_types_differ': 'Only configuration items of the same type can be merged.',
  'errors.cmdb_relationship_exists':
    '{{display_id}} is already linked with this relationship type.',
  'errors.cmdb_relationship_not_found': 'This relationship does not exist, or you cannot see it.',
  'errors.cmdb_relationship_self': 'A CI cannot be linked to itself.',
  'errors.cmdb_relationship_target_denied':
    'You cannot change {{display_id}}, so it cannot be linked or unlinked here.',
  'errors.cmdb_relationship_type_in_use':
    'This relationship type is still used by {{relationship_count}} relationships.',
  'errors.cmdb_relationship_type_not_found': 'This relationship type does not exist.',
  'errors.cmdb_sync_author_restricted':
    'Only someone who sees every asset and every CI can make or change sync rules.',
  'errors.cmdb_sync_rule_not_found': 'This sync rule does not exist.',
  'errors.cmdb_sync_run_not_found': 'This sync run does not exist.',
  'errors.command_in_flight':
    'This run is waiting on a step that would move to a different kind of step. Let it finish first.',
  'errors.command_not_pending': 'That step is not waiting for an answer.',
  'errors.config_version_not_found': 'That version is no longer kept.',
  'errors.config_version_redacted':
    'That version held a secret, which history never keeps, so it cannot be restored. Change the current version instead.',
  'errors.conflict': 'Someone else changed this item. Reload to see the latest version.',
  'errors.console_requester_only': 'This account uses the requester portal, not the console.',
  'errors.contact_editing_off':
    'Your organisation does not let you change your contact details here. Ask your service desk.',
  'errors.contract_action_not_allowed': "That can't be done to a contract in this status.",
  'errors.contract_cannot_activate':
    "This contract can't be activated yet. Check its dates and vendor.",
  'errors.contract_cannot_renew': 'Only an active or expired fixed-term contract can be renewed.',
  'errors.contract_closed': "This contract is {{status}} and can't be changed.",
  'errors.contract_has_children':
    'Other contracts have this one as their parent ({{children}}). Change them first.',
  'errors.contract_line_not_found': "This line isn't there any more.",
  'errors.contract_line_work_not_found': "That work isn't on this line any more.",
  'errors.contract_not_found': "This contract doesn't exist or was deleted.",
  'errors.contract_type_built_in': "A built-in contract type can't be removed; retire it instead.",
  'errors.contract_type_exists': 'A contract type with this code exists already.',
  'errors.contract_type_in_use_one':
    "One contract uses this type, so it can't be removed. Retire it to keep it off new contracts.",
  'errors.contract_type_in_use_other':
    "{{count}} contracts use this type, so it can't be removed. Retire it to keep it off new contracts.",
  'errors.contract_type_not_found': "This contract type doesn't exist or was removed.",
  'errors.contract_work_unavailable':
    "Contract usage can't be worked out right now. Try again shortly.",
  'errors.conversation_entry_not_found': 'This reply or note no longer exists.',
  'errors.copy_reference': 'Copy reference',
  'errors.cost_centre_in_use_one':
    "One record uses this cost centre, so it can't be removed. Retire it instead.",
  'errors.cost_centre_in_use_other':
    "{{count}} records use this cost centre, so it can't be removed. Retire it instead.",
  'errors.cost_centre_not_found': "This cost centre doesn't exist or was removed.",
  'errors.cost_rate_date_taken':
    'This person already has a rate from that moment. Change that one instead.',
  'errors.cost_rate_not_found': 'The rate was not found.',
  'errors.cost_rate_superseded':
    'A later rate is already in force, so this one can no longer change. Set a new rate instead.',
  'errors.csrf_failed': 'This request could not be verified. Please reload the page and try again.',
  'errors.currency_change_needs_confirmation':
    'Changing the base currency needs a confirmation: amounts already recorded stay in the old one.',
  'errors.custom_field_entity_not_found':
    'Custom fields are not available for this kind of record.',
  'errors.custom_field_in_automation':
    "This field can't be made sensitive while automation uses it: {{names}} (in all {{total}}). Remove it from those rules first.",
  'errors.custom_field_in_use':
    'Records hold values in this field. Retire it to keep it on old records, or remove it: old values stay in the history.',
  'errors.custom_field_limit_reached':
    'This kind of record already has {{limit}} custom fields, the most allowed. Remove or reuse one first.',
  'errors.custom_field_not_found': 'This custom field does not exist (any more).',
  'errors.custom_field_scope_in_use':
    'Records already hold values in this field, so it can only apply to more types now, never fewer.',
  'errors.custom_field_sensitive_unsupported':
    'Fields of this kind of record cannot be marked sensitive.',
  'errors.custom_field_used_by_rule':
    'Automation rules use this field ({{rules}}). Change or remove those rules first.',
  'errors.dashboard_not_editable':
    'Only its owner can change this dashboard. Copy it to make your own.',
  'errors.dashboard_not_found': 'This dashboard does not exist or is not shared with you.',
  'errors.dashboard_not_shareable':
    "You may change this dashboard's layout, but not who it is shared with.",
  'errors.dashboard_shares_use_shares_endpoint':
    'This dashboard is shared in ways these settings cannot show. Use Share to change who sees it.',
  'errors.database_not_configured':
    'The service is not fully configured yet. Please contact your administrator.',
  'errors.database_unavailable':
    "The database isn't answering right now. Please try again in a moment.",
  'errors.default_board_kept':
    'The default change advisory board cannot be removed. Changes that no other board reviews go to it.',
  'errors.default_desk_code_unavailable':
    'The IT desk could not be set up: every code it could take is used by another desk. Rename one of those desks.',
  'errors.default_site_required':
    'The default site cannot be removed. Make another site the default first.',
  'errors.delivery_not_failed': 'This reply has not failed, so there is nothing to resend.',
  'errors.department_not_found': 'This department no longer exists.',
  'errors.desk_limit_reached': 'Your licence allows no more desks.',
  'errors.directory_disabled': 'This directory is switched off. Switch it on to sync.',
  'errors.directory_group_invalid':
    'One of the directory groups is not valid. Choose it again from the list.',
  'errors.directory_groups_required': 'Choose at least one group to sync.',
  'errors.directory_name_taken': 'Another directory already has this name.',
  'errors.directory_not_found': 'The directory was not found.',
  'errors.directory_secret_missing':
    'No working client secret or certificate is stored. Enter it again.',
  'errors.directory_tenant_invalid': "Enter the directory's tenant ID or its primary domain.",
  'errors.directory_unavailable':
    'The directory did not answer or refused the sync app. Try again in a moment.',
  'errors.domain_address_not_allowed': 'The domain points to an address SupportX does not contact.',
  'errors.domain_already_added': 'This domain is already in your list.',
  'errors.domain_check_failed': 'The domain answered, but not like this SupportX.',
  'errors.domain_invalid': 'Enter a domain name such as help.example.com.',
  'errors.domain_limit': 'You can add at most {{max}} domains.',
  'errors.domain_manual_verify_not_allowed':
    "Verifying a domain by hand isn't allowed on this installation: publish its DNS record instead.",
  'errors.domain_not_found': 'This domain was not found.',
  'errors.domain_not_reachable': 'The domain could not be reached.',
  'errors.domain_not_resolving': 'The domain has no DNS record yet.',
  'errors.domain_reserved':
    "Addresses under this installation's own domain are given automatically.",
  'errors.domain_taken': 'This domain is already used.',
  'errors.domain_verified_elsewhere': 'Another organisation has already verified this domain.',
  'errors.domain_wrong_answer':
    'The domain does not point to this SupportX yet: check its DNS record.',
  'errors.domains_not_configured': 'Custom domains are not set up on this installation.',
  'errors.downtime_not_found': 'This downtime window does not exist.',
  'errors.draft_not_found': 'There is no kept draft.',
  'errors.duplicate_move': 'The same move is listed twice from one status. Keep one.',
  'errors.entitlement_required': 'Your plan does not include this feature.',
  'errors.entitlement_required.detail': '{{feature}} is not part of your organisation’s plan.',
  'errors.entitlements_unavailable':
    'Licence information is temporarily unavailable. Please try again shortly.',
  'errors.erasure_already_open': 'An erasure of this person is already open.',
  'errors.erasure_approval_invalid': 'The approval of this erasure is no longer valid.',
  'errors.erasure_break_glass_account':
    'A break-glass account cannot be erased. Remove it from break-glass first.',
  'errors.erasure_directory_sync_unsafe':
    "This erasure cannot be approved yet: directory sync could still write the person's details back.",
  'errors.erasure_identity_unavailable':
    'The sign-in service could not be reached. The erasure will try again.',
  'errors.erasure_mention_not_found':
    'That mention was not found in this erasure, or you cannot see the record it is in.',
  'errors.erasure_mention_port_missing':
    'That mention cannot be changed: the part of the product it is in is not available.',
  'errors.erasure_needs_another_admin': 'Another administrator must approve this erasure.',
  'errors.erasure_not_found': 'This erasure no longer exists.',
  'errors.erasure_not_pending': 'This erasure can no longer be changed.',
  'errors.erasure_of_self': 'You cannot erase yourself.',
  'errors.erasure_port_kind_undeclared':
    'A part of the product reported something it did not declare. Contact support.',
  'errors.erasure_port_missing':
    'Part of the product cannot erase personal data yet. Contact support.',
  'errors.erasure_records_unavailable':
    'The records this person requested could not be listed just now. The erasure will try again.',
  'errors.erasure_redaction_too_long':
    'This passage cannot be redacted here: the marker would make the text longer than the field allows. Shorten the text first.',
  'errors.erasure_report_not_reviewed':
    'This erasure cannot be approved yet: an admin must first review the report of where the person is named.',
  'errors.erasure_report_unavailable':
    'This erasure cannot be approved yet: the report of where the person is named is not complete.',
  'errors.erasure_request_expired':
    'This erasure request has expired. Ask again if it is still needed.',
  'errors.erasure_sessions_unavailable':
    'Sessions could not be ended just now. The erasure will try again.',
  'errors.erasure_signed_history_kept':
    'This erasure cannot be approved or run yet: a redacted passage is still kept in signed record history, which cannot be redacted yet.',
  'errors.erasure_step_failed': 'A step of the erasure did not work. It will try again.',
  'errors.erasure_storage_unavailable':
    'The file store could not be reached to delete report exports. The erasure will try again.',
  'errors.fast_forward_range': 'Move the clock on by between 1 second and {{max}} seconds.',
  'errors.field.above_maximum': 'Maximum is {{max}}.',
  'errors.field.action_not_offered': 'This kind of record cannot take this action.',
  'errors.field.address_not_allowed':
    "This server address can't be used. Use the mail server's public name.",
  'errors.field.ai_feature_unknown': 'Choose only features from the list.',
  'errors.field.ai_mask_pattern_backreference': 'Back-references such as \\1 are not allowed.',
  'errors.field.ai_mask_pattern_empty': 'Enter a pattern.',
  'errors.field.ai_mask_pattern_invalid': 'This is not a valid regular expression.',
  'errors.field.ai_mask_pattern_matches_empty': 'The pattern must not match empty text.',
  'errors.field.ai_mask_pattern_nested_quantifier':
    'A repeated part cannot hold another repeat, a choice (|) or a group, such as (a+)+ or (a|b)+: it can be very slow.',
  'errors.field.ai_mask_pattern_repeat_too_large':
    'A counted repeat can be at most 64, such as {1,64}.',
  'errors.field.ai_mask_pattern_too_long': 'A pattern can be at most 200 characters.',
  'errors.field.ai_mask_pattern_too_many_repeats':
    'Use at most one open-ended repeat (*, + or {n,}); give the others a limit, such as {1,20}.',
  'errors.field.ai_mask_pattern_unsupported':
    'Look-behind and inline flags such as (?i) are not allowed.',
  'errors.field.ai_retention_out_of_range': 'Keep the text between 1 and 365 days.',
  'errors.field.ai_summary_source_unknown':
    'Choose from the description, replies, public notes and private notes.',
  'errors.field.ai_summary_sources_empty': 'Choose at least one part for summaries to read.',
  'errors.field.already_has_parent': 'That incident already has a parent; remove it there first.',
  'errors.field.already_linked': 'These records are already linked.',
  'errors.field.announcement_message_required': 'Write the message people will see.',
  'errors.field.api_key_allowlist_invalid':
    'Enter up to 20 valid addresses or networks, such as 10.0.0.0/8.',
  'errors.field.api_key_expiry_past': 'The expiry date must be in the future.',
  'errors.field.api_key_expiry_required':
    'Choose an expiry date: your organisation does not allow keys that never expire.',
  'errors.field.api_key_expiry_too_far': 'A key can last at most {{max_days}} days here.',
  'errors.field.api_key_ip_range_required':
    'This organisation asks every new key to name the addresses it may be used from.',
  'errors.field.api_key_name_invalid': 'Enter a name of up to 100 characters.',
  'errors.field.api_key_owner_managed':
    "This identity belongs to a connector, workflow or import source and can't hold an API key. Use a service account.",
  'errors.field.api_key_owner_not_service':
    'Keys for someone else can only belong to a service identity.',
  'errors.field.api_key_scope_unknown': 'Choose at least one of the scopes offered.',
  'errors.field.approval_limit_no_approvers': 'Each stage needs between 1 and 20 approvers.',
  'errors.field.approval_limit_no_stages': 'Add at least one approval stage.',
  'errors.field.approval_limit_range': 'The maximum must be more than the minimum.',
  'errors.field.approver_already_named': 'This person is already an approver of this stage.',
  'errors.field.approver_is_requester': 'You cannot approve your own request; name someone else.',
  'errors.field.approver_is_you':
    "You can't name yourself: whoever changes an approval can't also approve it.",
  'errors.field.approver_not_active': 'Choose an active person.',
  'errors.field.approver_not_eligible':
    "A person named can't approve it: they're inactive or don't hold the approving right.",
  'errors.field.asset_api_name_taken': 'Another product type has this API name.',
  'errors.field.asset_batch_expires_before_made': 'The expiry date is before the date it was made.',
  'errors.field.asset_batch_required': 'This consumable is tracked in batches: name the batch.',
  'errors.field.asset_booking_ends_before_start': 'The end must be after the start.',
  'errors.field.asset_booking_too_long': 'A booking can last at most {{days}} days.',
  'errors.field.asset_currency_not_base':
    "Use {{base}}, your organisation's base currency, so totals never mix currencies.",
  'errors.field.asset_disposal_no_product_types': 'Choose at least one product type.',
  'errors.field.asset_disposal_no_stages': 'Add at least one approval stage.',
  'errors.field.asset_disposal_stage_no_approvers':
    'Name at least one person, group or role in this stage.',
  'errors.field.asset_group_static': 'Only a dynamic group has a filter.',
  'errors.field.asset_holder_not_found':
    'Choose an active person, a department or an asset you can see.',
  'errors.field.asset_identifier_invalid':
    'Use letters, digits and - . / : # only, without spaces.',
  'errors.field.asset_life_cycle_code_taken': 'Another life cycle has this code.',
  'errors.field.asset_life_cycle_default_needed':
    'There must be a default life cycle. Make another one the default instead.',
  'errors.field.asset_life_cycle_not_found': 'Choose a life cycle from the list.',
  'errors.field.asset_link_to_itself': "An asset can't be linked to itself.",
  'errors.field.asset_move_duplicate':
    'This move is already in the list, or goes to the same state.',
  'errors.field.asset_nested_in_itself':
    "An asset can't be fitted to itself or to one of its own parts.",
  'errors.field.asset_not_batch_tracked': 'This consumable is not tracked in batches.',
  'errors.field.asset_not_found': 'This asset does not exist or you may not see it.',
  'errors.field.asset_not_held':
    'Nobody holds this asset, so there is nothing to take back. Change its state instead.',
  'errors.field.asset_overdue_state_unreachable':
    'No life cycle of these product types moves an asset to this state. Choose one it can reach.',
  'errors.field.asset_price_needed_in_base':
    "Enter the price in {{base}}: an amount in another currency isn't converted.",
  'errors.field.asset_product_not_consumable': 'Choose a product of a consumable type.',
  'errors.field.asset_product_not_found': 'This product no longer exists.',
  'errors.field.asset_product_type_cycle':
    "A product type can't sit under itself or one of its own types.",
  'errors.field.asset_product_type_inherited': 'This comes from the parent type. Change it there.',
  'errors.field.asset_product_type_not_found': 'Choose a product type from the list.',
  'errors.field.asset_product_type_too_deep': 'The tree can be at most {{max}} levels deep.',
  'errors.field.asset_quantity_positive': 'Enter a quantity above zero.',
  'errors.field.asset_salvage_above_cost':
    "The salvage value can't be more than what the asset cost.",
  'errors.field.asset_serial_number_taken': 'Asset {{asset}} already has this serial number.',
  'errors.field.asset_serial_taken': 'Serial number {{serial}} already belongs to another asset.',
  'errors.field.asset_state_code_taken': 'Another state has this code.',
  'errors.field.asset_state_default_needed':
    'Each category needs a default state. Make another state the default instead.',
  'errors.field.asset_state_not_found': 'Choose states from the list.',
  'errors.field.asset_state_system':
    'Loans and disposal rely on this state, so its category stays.',
  'errors.field.asset_stock_rule_target': 'Choose either a product type or a product.',
  'errors.field.asset_tag_pattern_invalid':
    'Use the counter {n} once, with some text around it, e.g. AST-{n}.',
  'errors.field.asset_tag_taken': 'Asset {{asset}} already has this tag.',
  'errors.field.asset_take_back_only': 'A state can be chosen only when taking an asset back.',
  'errors.field.asset_take_back_state_not_allowed': 'Choose an in-stock or in-repair state.',
  'errors.field.asset_type_not_consumable': 'Choose a consumable product type.',
  'errors.field.asset_wipe_certificate_not_clean':
    'This file is still being checked, or was blocked: wait for the check, or upload another file.',
  'errors.field.asset_wipe_certificate_required': 'Add the certificate: this method needs one.',
  'errors.field.asset_wipe_date_in_future': "The wipe can't be dated after today.",
  'errors.field.asset_wipe_note_required': 'Say what was done.',
  'errors.field.asset_wipe_person_required': 'Choose the person who wiped it.',
  'errors.field.asset_wipe_vendor_required': 'Choose the vendor who wiped it.',
  'errors.field.assignment_from_identity_provider':
    "This access comes from a group mapping. It changes when the person's group changes, or when an admin removes the mapping.",
  'errors.field.assignment_test_field_unknown': 'This is not a field a new record has here.',
  'errors.field.audience_principal_unknown':
    'This site, department, group, role or person no longer exists.',
  'errors.field.audience_rule_duplicate': 'This rule is already in the list.',
  'errors.field.auto_close_needs_notifications':
    'Auto-close needs requester notifications: no channel can tell requesters of a resolution yet.',
  'errors.field.automation_action_needs_manage':
    'Only someone who manages all automation can add this step: it can reach beyond this kind of record.',
  'errors.field.automation_field_sealed':
    "Automation can't use this field: its values are sealed, and a rule would keep them in clear.",
  'errors.field.before_acquired': 'The expiry date is before the acquisition date.',
  'errors.field.before_publish': 'Retiring must come after publishing.',
  'errors.field.before_start': 'The end cannot be before the start.',
  'errors.field.below_minimum': 'Minimum is {{min}}.',
  'errors.field.board_not_found': 'This advisory board does not exist.',
  'errors.field.brand_image_svg':
    'SVG images are not accepted: they can contain scripts. Use a PNG, JPEG, WebP or ICO file.',
  'errors.field.brand_image_too_large': 'This image is too large: at most 5 MB and 25 megapixels.',
  'errors.field.brand_image_too_small': 'This image is too small: at least 16 pixels on each side.',
  'errors.field.brand_image_unreadable':
    'This image cannot be read. Use a PNG, JPEG, WebP or ICO file.',
  'errors.field.breach_reason_required': 'The SLA was breached: say why before resolving.',
  'errors.field.bucket_not_allowed': 'Only date fields can be grouped by day, week or month.',
  'errors.field.bucket_required':
    'Choose how to group the dates: by day, week, month, quarter, year or age.',
  'errors.field.builtin_type_names': 'A built-in type keeps its names.',
  'errors.field.calendar_not_found': 'Choose a calendar from the list.',
  'errors.field.cannot_link_itself': 'A record cannot be linked to itself.',
  'errors.field.cannot_merge_itself': 'A problem cannot be merged into itself.',
  'errors.field.cannot_see_record': 'This person cannot see this record, so they cannot follow it.',
  'errors.field.catalog_item_limit_reached':
    'You already asked for this within its limit ({{limit}} in {{days}} days): see {{earlier}}.',
  'errors.field.catalog_item_limit_reached_unnamed':
    "This item can't be requested for this person right now.",
  'errors.field.catalog_item_not_for_person':
    "This item isn't available to the person you're requesting for.",
  'errors.field.catalog_item_not_found': 'Choose an item from the catalogue that is open to you.',
  'errors.field.catalog_item_not_requestable':
    'Choose a published service item that people can request.',
  'errors.field.catalog_too_deep': 'Catalogue categories have at most four levels.',
  'errors.field.category_disabled': 'This category is no longer in use.',
  'errors.field.category_loop':
    'A category cannot sit inside itself or one of its own subcategories.',
  'errors.field.category_not_found': 'This category does not exist.',
  'errors.field.cell_does_not_match':
    "This cell doesn't match the report's groupings. Open it again from the report.",
  'errors.field.certificate_key_mismatch': 'The private key does not belong to this certificate.',
  'errors.field.certificate_not_valid_now': 'The certificate has expired or is not valid yet.',
  'errors.field.certificate_unreadable': 'The certificate cannot be read: paste it in PEM format.',
  'errors.field.certificate_wrong_host': 'The certificate does not name this domain.',
  'errors.field.chair_inactive': 'Choose an active person as the chair.',
  'errors.field.change_in_other_release': 'This change is already in the open release {{release}}.',
  'errors.field.change_in_other_release_unseen':
    "This change is already in another open release that you can't open.",
  'errors.field.change_would_loop':
    'A change cannot be part of itself, directly or through others.',
  'errors.field.channel_reserved':
    'Only phone or walk-up can be chosen; other channels are set automatically.',
  'errors.field.child_has_children':
    'That incident has children of its own, so it cannot become a child.',
  'errors.field.choices_required': 'Add at least one choice.',
  'errors.field.ci_not_linkable': 'You may not link this configuration item, or it does not exist.',
  'errors.field.cmdb_ci_type_loop': 'A type cannot sit below itself.',
  'errors.field.cmdb_ci_type_too_deep': 'The type tree cannot go deeper here.',
  'errors.field.cmdb_import_ambiguous':
    'More than one configuration item you can see has this name. Use its CI ID.',
  'errors.field.cmdb_import_ambiguous_state': 'More than one state has this name: use its code.',
  'errors.field.cmdb_import_not_permitted': 'You may not change this configuration item.',
  'errors.field.cmdb_import_relationship_type_unknown':
    'There is no relationship type with this code.',
  'errors.field.cmdb_import_unknown_impact': 'Use Low, Medium, High or Critical.',
  'errors.field.cmdb_import_unknown_state': 'No state has this name or code.',
  'errors.field.cmdb_not_business_service': 'Only a business service has subscribers.',
  'errors.field.cmdb_relationship_not_allowed':
    'This relationship type cannot join these two kinds of CI.',
  'errors.field.cmdb_relationship_self': 'A CI cannot be linked to itself.',
  'errors.field.cmdb_source_hand_first': 'Changes made by hand must come first here.',
  'errors.field.cmdb_source_order_incomplete': 'List every source once.',
  'errors.field.cmdb_source_too_many_overrides': 'Too many fields have an order of their own.',
  'errors.field.cmdb_source_unknown_attribute': 'There is no such CI field.',
  'errors.field.cmdb_sync_field_map_too_long': 'A rule can map at most 50 fields.',
  'errors.field.cmdb_sync_field_not_syncable': 'This asset field cannot be synced.',
  'errors.field.cmdb_sync_item_refused': 'The CI could not be saved for this asset.',
  'errors.field.cmdb_sync_kind_mismatch': 'These two fields hold different kinds of value.',
  'errors.field.cmdb_sync_name_required': 'Choose the asset field that gives the CI its name.',
  'errors.field.cmdb_sync_target_unknown': 'This CI field cannot be filled by a sync rule.',
  'errors.field.code_taken': 'Another one already uses this code.',
  'errors.field.column_not_sortable':
    "Records can't be sorted by this column, as it can hold several values.",
  'errors.field.comment_required': 'Add a comment: this item requires one.',
  'errors.field.condition_not_supported': 'Rules are not available for this permission yet.',
  'errors.field.confirm_name_mismatch': "Type the field's name exactly as it is shown.",
  'errors.field.conflict_blocks':
    'A blocking conflict cannot be acknowledged. Choose another time, or someone allowed to may let it go ahead with a reason.',
  'errors.field.conflict_not_found':
    'This conflict is no longer there. The list shows the conflicts now.',
  'errors.field.contract_auto_renew_fixed_only': 'Only a fixed-term contract renews itself.',
  'errors.field.contract_end_before_start': 'The end date must be after the start date.',
  'errors.field.contract_end_required': 'A fixed-term contract needs an end date.',
  'errors.field.contract_line_call_outs_whole': 'Call-outs are whole numbers.',
  'errors.field.contract_line_entitlement_without_unit':
    'Choose what the entitlement counts, or leave the amount empty.',
  'errors.field.contract_line_work_full':
    'This line already has {{max}} incidents, the most one line counts. Add another line for more.',
  'errors.field.contract_line_work_linked': 'That incident is already on this line.',
  'errors.field.contract_line_work_not_found': 'Choose an incident you can open.',
  'errors.field.contract_open_term_has_end': 'An open-ended contract has no end date.',
  'errors.field.contract_parent_loop':
    "A contract can't be its own parent, directly or through others.",
  'errors.field.contract_reminder_days_range':
    'Each reminder is a whole number of days, from 1 to 3650.',
  'errors.field.contract_reminder_days_repeat': 'Each lead time once only.',
  'errors.field.contract_reminders_count': 'Set between 1 and {{max}} reminders.',
  'errors.field.contract_renewal_starts_early':
    'The new period starts after the current one starts.',
  'errors.field.contract_type_built_in': "A built-in type's name can't be changed.",
  'errors.field.contract_type_inactive': "This contract type is inactive and can't be picked.",
  'errors.field.contract_type_name_too_long': 'A type name can be at most {{max}} characters.',
  'errors.field.cost_centre_code_taken': 'Another cost centre has this code.',
  'errors.field.cost_centre_inactive': "This cost centre is retired and can't be picked.",
  'errors.field.cost_centre_unknown':
    'No cost centre has this code or name. Pick one from the list.',
  'errors.field.country_invalid': 'Choose a country from the list.',
  'errors.field.criteria_required': 'Name at least one thing the rule lets through.',
  'errors.field.criteria_too_large': 'This rule names too much. Split it into smaller rules.',
  'errors.field.criterion_invalid': 'This criterion is not valid.',
  'errors.field.criterion_unknown': 'This rule cannot use that criterion.',
  'errors.field.currency_unknown': 'Choose a currency from the list.',
  'errors.field.custom_field_scope_unknown': 'This type does not exist (any more).',
  'errors.field.custom_field_scope_unsupported':
    'This kind of record has no types to limit a field to.',
  'errors.field.custom_field_sensitive_unsupported':
    'Fields of this kind of record cannot be marked sensitive.',
  'errors.field.dashboard_full':
    'This dashboard is full ({{max}} widgets). Remove one or choose another dashboard.',
  'errors.field.dashboard_not_shared': "Only a built-in or shared dashboard can be a role's home.",
  'errors.field.date_format_unknown': 'Choose a date format from the list.',
  'errors.field.date_in_future': 'Choose today or an earlier date.',
  'errors.field.date_in_past': 'Choose a time later than now.',
  'errors.field.days_out_of_range': 'Enter a number of days from {{min}} to {{max}}.',
  'errors.field.default_cannot_be_disabled':
    'The default template cannot be turned off. Make another template the default first.',
  'errors.field.default_cannot_be_inactive': 'The default cannot be made inactive.',
  'errors.field.default_cannot_be_removed':
    'The default rule cannot be removed. Switch it off instead.',
  'errors.field.default_language_not_offered':
    'The default language must be one of the languages offered.',
  'errors.field.default_required':
    'There is always a default template. Make another template the default instead.',
  'errors.field.delegate_is_delegator': "You can't delegate approvals to yourself.",
  'errors.field.delegate_not_eligible':
    "This person can't take approvals: they must be active and able to sign in.",
  'errors.field.delegation_ended': "This delegation has ended and can't be changed.",
  'errors.field.delegation_overlaps': 'Another delegation already covers these dates.',
  'errors.field.delegation_reason_too_long': 'The reason can be at most 500 characters.',
  'errors.field.delegation_too_long': 'A delegation can last at most 90 days.',
  'errors.field.department_not_found': 'Choose an active department.',
  'errors.field.dependency_loop': 'A task cannot wait for itself, directly or through other tasks.',
  'errors.field.desk_not_found': 'Choose an active desk.',
  'errors.field.dimension_not_groupable':
    'Fields with several choices cannot be used for grouping yet.',
  'errors.field.disabled_cannot_be_default': 'Turn this template on before making it the default.',
  'errors.field.domain_invalid': 'Enter a domain name such as help.example.com.',
  'errors.field.domain_public_mail': "A public e-mail domain can't belong to one organisation.",
  'errors.field.domain_public_suffix': "This is a registry's suffix, not an organisation's domain.",
  'errors.field.domain_reserved':
    "Addresses under this installation's own domain are given automatically.",
  'errors.field.domain_single_label': 'Enter a full domain, such as example.com.',
  'errors.field.domains_too_many': "You've reached the limit of domains.",
  'errors.field.downtime_too_long': 'A downtime can last at most a year.',
  'errors.field.draft_not_values': 'A draft keeps form values only.',
  'errors.field.draft_too_large': 'This draft is too large to keep.',
  'errors.field.due_in_past': 'Choose a moment in the future.',
  'errors.field.duplicate': 'This is already used.',
  'errors.field.duplicate_column': 'Each column can be listed once.',
  'errors.field.duplicate_dimension': 'This grouping is already used.',
  'errors.field.duplicate_measure': 'Each measure can be used once.',
  'errors.field.duplicate_name': 'This name is already used.',
  'errors.field.duplicate_permission': 'This permission is listed twice.',
  'errors.field.duplicate_sort_field': 'Each field can be used only once in the sort.',
  'errors.field.duplicate_value': 'This is listed more than once.',
  'errors.field.duration_mismatch': 'The duration does not match the start and end times.',
  'errors.field.email_invalid': 'Enter an e-mail address like name@example.com.',
  'errors.field.email_not_valid': 'Enter an email address, such as name@example.com.',
  'errors.field.email_required_for_sign_in':
    'An email address is needed to sign in. Add one, or make this person a contact.',
  'errors.field.email_taken': 'Another person already uses this email address.',
  'errors.field.employee_id_taken': 'Another person already has this employee ID.',
  'errors.field.end_before_start': 'The end date is before the start date.',
  'errors.field.end_or_duration_required': 'Enter an end time or a duration.',
  'errors.field.english_label_required': 'An English name is required.',
  'errors.field.english_required': 'Give an English name at least.',
  'errors.field.english_text_required':
    'Add the English text: it is shown wherever no translation exists.',
  'errors.field.erasure_confirm_name_mismatch': "Type the person's name exactly as shown.",
  'errors.field.erasure_keep_file_unknown': 'This file was not uploaded by this person.',
  'errors.field.erasure_keep_files_too_many': 'Keep at most {{max}} files.',
  'errors.field.erasure_keep_reason_required': 'Give a reason for keeping this file.',
  'errors.field.erasure_successor_is_person': 'Choose someone other than the person being erased.',
  'errors.field.erasure_successor_not_active': 'Choose an active person to take over.',
  'errors.field.exception_range_order': 'The last day must be on or after the first day.',
  'errors.field.exception_range_too_long': 'Special hours can cover at most one year.',
  'errors.field.exception_ranges_overlap':
    'These dates overlap other special hours of this calendar. Change the dates or edit the other range.',
  'errors.field.expiry_before_review': 'The expiry date must be after the review date.',
  'errors.field.fallback_fixed': 'The default policy always applies and has no conditions.',
  'errors.field.field_always_required': 'Subject and requester are always shown and required.',
  'errors.field.field_locked': 'A form rule locks this field, so it cannot be changed here.',
  'errors.field.field_not_editable_by_requester': "You can't change this field here.",
  'errors.field.field_not_filterable_sealed':
    'This field is sealed at rest: it can be filtered only by an exact value (is, is one of), and not while it is being sealed or opened.',
  'errors.field.field_not_permitted': "You can't use this field: your roles don't let you see it.",
  'errors.field.field_not_ruleable': 'This field cannot be restricted.',
  'errors.field.field_not_settable': 'A rule cannot set this field.',
  'errors.field.field_retired': 'This field is retired and takes no new values.',
  'errors.field.field_set_twice': 'This field is already set by another action of the rule.',
  'errors.field.fill_needs_see': 'Requesters can only fill in a field they can see.',
  'errors.field.filter_too_deep': 'The filter has too many nested groups.',
  'errors.field.filter_too_large': 'The filter is too large.',
  'errors.field.fixed_calendar_required': 'Choose the calendar to use.',
  'errors.field.fixed_calendar_unused':
    'A calendar is only chosen when the source is a fixed calendar.',
  'errors.field.flow_not_available': 'This kind of record has no created-vs-resolved report.',
  'errors.field.flow_without_groupings': 'A created-vs-resolved report has no groupings.',
  'errors.field.fulfiller_required': 'Assign someone to fulfil this request first.',
  'errors.field.full_sla_off':
    'Problems have target dates only. Switch on full SLAs for problems to add response targets.',
  'errors.field.group_dashboard_shared':
    "A group's dashboard can't also be shared with everyone. Take it out of the group first.",
  'errors.field.group_not_found': 'This group does not exist.',
  'errors.field.group_not_yours': 'You are not a member of this group.',
  'errors.field.group_required': 'Choose which of your groups takes it.',
  'errors.field.half_day_single_date': 'A morning or afternoon off is one day only.',
  'errors.field.handover_person_not_active': 'Choose an active person to hand the asset to.',
  'errors.field.hidden_cannot_be_required':
    'A hidden field cannot be required: nobody could fill it in.',
  'errors.field.hidden_required_needs_default':
    'A hidden required field needs a starting value, or nobody could fill it in.',
  'errors.field.holiday_list_not_found': 'Choose holiday lists from the list.',
  'errors.field.holiday_range_order': 'The last day must be on or after the first day.',
  'errors.field.holiday_range_too_long': 'A holiday can be at most one year long.',
  'errors.field.host_name_invalid': 'Enter server names only, such as mx.google.com.',
  'errors.field.https_required': 'Use an https:// address.',
  'errors.field.ical_invalid': 'This is not an iCalendar (.ics) file.',
  'errors.field.ical_not_utf8': 'The file is not a text calendar file (UTF-8).',
  'errors.field.ical_too_large': 'The file is larger than 1 MB.',
  'errors.field.ical_too_many_lines': 'The file has more than 20,000 lines.',
  'errors.field.idp_groups_claim_invalid':
    'Use letters, digits and . _ : / - only, up to 128 characters, not starting with sx_.',
  'errors.field.idp_groups_claim_reserved':
    'This claim names the person, not their groups. Use the claim that lists their groups, such as groups.',
  'errors.field.idp_groups_saml_unsupported':
    'Following groups works with OpenID Connect set-ups only for now.',
  'errors.field.import_duplicate_in_file': 'The same value is on an earlier row (row {{row}}).',
  'errors.field.import_merge_target_needed': 'Choose the record to apply this row to.',
  'errors.field.import_not_mapped': 'Choose a column for this field.',
  'errors.field.import_person_needed': 'Only a person can run this import.',
  'errors.field.import_pickup_folder_not_offered':
    'Pick one of the folders your administrator set up.',
  'errors.field.import_pickup_no_credential': "A folder source doesn't use a credential.",
  'errors.field.import_rest_match_key_required':
    'Choose how to match existing records: a REST source needs it so a repeated run never adds a record twice.',
  'errors.field.import_rest_query_not_allowed':
    'Only $select, $filter, $top (1 to 1000), $orderby and $count may be in the address. Anything else, such as a key or signature, goes in the credential.',
  'errors.field.import_rest_setting_not_for_auth':
    "This setting doesn't apply to the chosen sign-in method.",
  'errors.field.import_review_no_serial': 'No serial number reported',
  'errors.field.import_review_serial_name_conflict':
    'The serial matches one asset but the name matches another',
  'errors.field.import_source_credential_invalid': "The secret can't contain a line break.",
  'errors.field.import_source_name_required': 'Give the source a name.',
  'errors.field.import_source_schedule_range':
    'Choose a schedule between once an hour and once a week.',
  'errors.field.import_source_scope_too_large': 'The scope is too large. Keep it short and simple.',
  'errors.field.import_source_setting_invalid': "This value isn't one of the allowed choices.",
  'errors.field.import_source_setting_required': 'Fill this in.',
  'errors.field.import_source_settings_not_allowed':
    "This source takes no settings yet. Put a secret in the source's credential instead.",
  'errors.field.import_source_url_invalid':
    'Enter an https:// address with no user name, password or # part.',
  'errors.field.import_source_url_query_not_allowed':
    'Remove the part after ?. Use the credential for any token.',
  'errors.field.import_target_unknown': "This kind of record can't be imported here.",
  'errors.field.incident_actual_only':
    'An incident records the downtime it caused: actual times only.',
  'errors.field.invalid_cell_key': "This cell can't be opened. Open it again from the report.",
  'errors.field.invalid_choice': 'This is not one of the allowed values.',
  'errors.field.invalid_code': 'Use letters, digits, dots, dashes or underscores (up to 50).',
  'errors.field.invalid_colour': 'Choose a colour such as #1677ff.',
  'errors.field.invalid_count': 'There are too few or too many of these.',
  'errors.field.invalid_currency': 'Use a three-letter currency code, such as USD or SAR.',
  'errors.field.invalid_date': 'Enter a date.',
  'errors.field.invalid_email': 'These addresses are not valid: {{addresses}}',
  'errors.field.invalid_group': 'A group needs at least one condition.',
  'errors.field.invalid_json': 'The filter is not valid.',
  'errors.field.invalid_key': 'Give the field a name with at least two letters or digits.',
  'errors.field.invalid_language':
    'Names can be given in English, Arabic and Urdu, up to 200 characters each.',
  'errors.field.invalid_network': '{{value}} is not an IP address or range.',
  'errors.field.invalid_node': 'This part of the filter is not a condition or a group.',
  'errors.field.invalid_number': 'Enter a number.',
  'errors.field.invalid_pattern': 'This pattern is not a valid regular expression.',
  'errors.field.invalid_phone': 'Enter a phone number: digits, spaces, +, - and brackets.',
  'errors.field.invalid_prefix': 'Use 2 to 6 capital letters.',
  'errors.field.invalid_range': 'The start of the range is after its end.',
  'errors.field.invalid_sort': 'Choose between one and three sort fields.',
  'errors.field.invalid_tag': 'Tags may use letters, digits, spaces, dots and dashes (up to 40).',
  'errors.field.invalid_text': 'Enter text.',
  'errors.field.invalid_type': 'This value has the wrong form.',
  'errors.field.invalid_value': 'This value is not valid for the field.',
  'errors.field.invalid_website': 'Enter a web address starting with http:// or https://.',
  'errors.field.invitation_days_out_of_range': 'Use between {{min}} and {{max}} days.',
  'errors.field.invoice_due_before_received':
    "The due date can't be before the date it was received.",
  'errors.field.invoice_line_not_on_order': 'Choose a line of this purchase order.',
  'errors.field.invoice_line_twice': 'Each order line can be billed once per invoice.',
  'errors.field.invoice_no_lines': 'Bill at least one line.',
  'errors.field.invoice_number_taken': 'This order already has an invoice with this number.',
  'errors.field.invoice_reminder_needs_due_date': 'Set a due date to get a reminder.',
  'errors.field.ip_allow_everything':
    '“{{entry}}” would allow every address. Leave the list empty to allow everyone.',
  'errors.field.ip_allow_invalid':
    '“{{entry}}” is not an address or range. Use a form like 192.0.2.0/24 or 2001:db8::/32.',
  'errors.field.ip_allow_locks_you_out':
    'This list would shut you out: your address {{address}} is not in it. Add it, or a range that holds it.',
  'errors.field.ip_allow_too_many': 'Use at most {{max}} entries.',
  'errors.field.is_you': "You can't ask yourself.",
  'errors.field.kb_vote_comment_too_long': 'Keep the comment to 1,000 characters.',
  'errors.field.kb_vote_reason_for_no_only': 'A reason goes with "No" only.',
  'errors.field.kb_vote_reason_unknown': 'Choose one of the reasons offered.',
  'errors.field.key_cannot_change': "The field's API name cannot change.",
  'errors.field.kind_changed':
    "This question's kind changed. Past answers were given to the old kind.",
  'errors.field.languages_invalid': 'English is always offered; choose any of Arabic and Urdu too.',
  'errors.field.last_breach_reason':
    'This is the last reason offered while reasons are asked for: turn asking off first, or add another.',
  'errors.field.last_value': 'At least one value must stay in use.',
  'errors.field.level_does_nothing':
    'This level tells no one and does nothing. Add recipients or an action.',
  'errors.field.level_dropped':
    "This level is dropped. Past answers keep it, but new surveys can't give it.",
  'errors.field.level_too_many_actions': 'At most {{max}} actions per level.',
  'errors.field.level_too_many_recipients': 'At most {{max}} recipients per level.',
  'errors.field.levels_same_moment': 'Two levels run at the same moment. Give each its own time.',
  'errors.field.limited_template_for_requesters':
    'A template for requesters is offered to everyone: it cannot be limited to groups.',
  'errors.field.link_only_approvers':
    "Link-only approval needs approvers who are each one named person, or the requester's manager, their manager or the department head. Change the approvers or switch link-only off.",
  'errors.field.link_only_fulfilment_steps':
    'Link-only approval is off because this item has fulfilment tasks. A task may give access or hand over an asset. Remove the tasks or switch link-only off.',
  'errors.field.link_only_has_cost':
    'Link-only approval is off because this item has a price, an internal cost or a priced option. Set them to nothing or switch link-only off.',
  'errors.field.link_only_not_service':
    'Link-only approval is only for service request items. Switch it off.',
  'errors.field.link_only_workflow':
    'Link-only approval is off because this item runs a fulfilment workflow, which may give access. Remove the workflow or switch link-only off.',
  'errors.field.list_too_long': 'Too many values in this list.',
  'errors.field.logo_required': 'Upload a logo first.',
  'errors.field.longer_than_a_month': 'A monthly window can be at most 28 days long.',
  'errors.field.longer_than_a_week': 'A weekly window can last a week at most.',
  'errors.field.mailbox_address_invalid': "Enter the mailbox's e-mail address.",
  'errors.field.mailbox_auth_model_unsupported': 'Not available for this kind of mailbox.',
  'errors.field.mailbox_provider_results_graph_only':
    "Only a Microsoft 365 mailbox can trust Microsoft's own result.",
  'errors.field.managed_by_directory': 'Your directory keeps this field. Change it there.',
  'errors.field.manager_loop':
    'This person already manages that manager (directly or through others).',
  'errors.field.manager_not_changed':
    'This person already has a different manager, so the one in the file was not set.',
  'errors.field.mapping_exists': 'That group is already mapped to this role or support group.',
  'errors.field.mapping_grants_privileged_access':
    'This would give administrator-level access from outside SupportX. Allow it in the group mapping settings first.',
  'errors.field.mapping_in_use_choice_required':
    'People hold access through this group mapping. Choose whether they keep it or lose it now.',
  'errors.field.mapping_not_found': 'That group mapping no longer exists.',
  'errors.field.mapping_source_not_found':
    'That directory or single sign-on set-up no longer exists.',
  'errors.field.matrix_incomplete': 'Every impact and urgency pair needs a priority.',
  'errors.field.matrix_needs_two_groupings':
    'A matrix needs two groupings: one for its rows and one for its columns.',
  'errors.field.matrix_no_limit':
    "A matrix shows every row and column, so it can't keep only the top few.",
  'errors.field.matrix_not_for_flow': "A flow report can't be shown as a matrix.",
  'errors.field.matrix_too_wide':
    'A matrix shows up to {{max}} columns. Swap its rows and columns, or narrow the filter.',
  'errors.field.measure_not_available': 'This measure is not available yet.',
  'errors.field.message_required': 'Write the message in English at least.',
  'errors.field.mfa_grace_out_of_range': 'Use between {{min}} and {{max}} days.',
  'errors.field.mfa_mode_invalid': 'Choose off, optional or required.',
  'errors.field.mobile_invalid': 'Write the message in English, Arabic or Urdu.',
  'errors.field.mobile_limits_both':
    'Set both mobile session limits, or neither to use the web limits.',
  'errors.field.mobile_out_of_range': 'Use between 1 and 60 minutes.',
  'errors.field.mobile_too_long': 'Keep the message to 500 characters.',
  'errors.field.monitoring_base_url_insecure':
    'Use an https:// address: the API token is never sent over plain http.',
  'errors.field.monitoring_base_url_invalid':
    'Enter the address of MonetX, such as https://monetx.example.com.',
  'errors.field.monitoring_kind_invalid': 'Each MonetX kind needs 1 to 60 characters.',
  'errors.field.monitoring_kind_map_invalid': 'Give a list of MonetX kinds and what each becomes.',
  'errors.field.monitoring_kind_map_too_large': 'At most 100 kinds can be mapped.',
  'errors.field.monitoring_kind_not_lowercase': 'Write each MonetX kind in lowercase.',
  'errors.field.monitoring_kind_target_unknown': 'Choose a type that exists.',
  'errors.field.monitoring_link_template_invalid':
    "Enter an address on this connection's MonetX (the same host and port), starting with https:// or http://, with no user name in it and only the placeholder shown.",
  'errors.field.monitoring_not_a_service_account': 'Choose a service account.',
  'errors.field.monitoring_policy_template_required':
    'Choose the incident template before enabling the policy.',
  'errors.field.monitoring_service_account_rights':
    'The service account lacks these rights: {{rights}}.',
  'errors.field.month_out_of_range': 'Choose a month from the list.',
  'errors.field.move_articles_first': 'This topic still holds articles. Choose where they go.',
  'errors.field.must_be_future': 'Choose a time in the future.',
  'errors.field.my_groups_in_records':
    'A list cannot use "my groups". Use a chart, or choose groups.',
  'errors.field.name_needs_letters': 'Use at least one letter or digit in the name.',
  'errors.field.name_required': 'Enter a name.',
  'errors.field.name_taken': 'Another one already uses this name.',
  'errors.field.needs_collapsible': 'Only a collapsible section can start closed.',
  'errors.field.needs_scheduled_start': 'A reminder before the start needs a scheduled start.',
  'errors.field.no_breach_reasons':
    'Add a breach reason first: with none to choose, breached records could not be resolved.',
  'errors.field.no_default_allowed': 'This field cannot have a starting value.',
  'errors.field.no_technician': 'Nobody is assigned to this request yet.',
  'errors.field.not_a_business_service': 'Choose a business service you can see.',
  'errors.field.not_a_field': 'This field does not exist for this type.',
  'errors.field.not_a_form_field': 'This field is not on the form.',
  'errors.field.not_a_person_question': 'Choose a question of this form that asks for a person.',
  'errors.field.not_a_technician': 'Only a technician who works on problems can investigate one.',
  'errors.field.not_allowed': 'This is not allowed together with the other values.',
  'errors.field.not_allowed_for_notes': 'Notes have no recipients.',
  'errors.field.not_eligible': 'This person or group may not hold this role.',
  'errors.field.not_for_personal': 'A personal template is yours only, so it has no groups.',
  'errors.field.not_for_replies': 'Only resolution templates have categories.',
  'errors.field.not_for_this_status': 'This setting is only for statuses that wait on someone.',
  'errors.field.not_found': 'This no longer exists.',
  'errors.field.not_in_past': 'This time must be in the past.',
  'errors.field.not_shown': "This question is hidden by the form's rules, so it can't be answered.",
  'errors.field.not_visible': 'Choose one you can see.',
  'errors.field.note_too_long': 'The note can be at most {{max}} characters.',
  'errors.field.notification_group_audience_unknown': 'Choose the members or the head.',
  'errors.field.notification_group_event_unknown': 'This is not an event a group can subscribe to.',
  'errors.field.number_already_used': 'That number is already used. Choose {{minimum}} or higher.',
  'errors.field.oauth_certificate_invalid':
    'Paste the certificate and its RSA private key, both as PEM.',
  'errors.field.offset_too_large':
    'A level can be at most 30 business days from its starting point.',
  'errors.field.one_day_required': 'Choose one day of the week.',
  'errors.field.one_rating_required': 'A survey needs exactly one rating question.',
  'errors.field.one_target_required': 'Choose either a role or a support group.',
  'errors.field.operator_not_allowed': 'This comparison cannot be used with this field.',
  'errors.field.order_incomplete':
    'The list changed while you were reordering. Reload and try again.',
  'errors.field.order_must_list_every_value': 'The list changed meanwhile. Reload and try again.',
  'errors.field.out_of_range': 'This number is outside the allowed range.',
  'errors.field.out_of_scope': 'This record is outside what this import may change.',
  'errors.field.owner_not_allowed': 'This person may not manage announcements, so cannot own one.',
  'errors.field.parent_is_a_child': 'This incident is itself a child, so it cannot have children.',
  'errors.field.parent_loop': 'This would make it its own parent.',
  'errors.field.password_breached': 'This password is known from data breaches. Choose another.',
  'errors.field.password_is_email': 'It must not be your e-mail address.',
  'errors.field.password_is_username': 'It must not be your user name.',
  'errors.field.password_needs_digit': 'Add a digit.',
  'errors.field.password_needs_lower': 'Add a lower-case letter.',
  'errors.field.password_needs_special': 'Add a symbol, such as ! or #.',
  'errors.field.password_needs_upper': 'Add a capital letter.',
  'errors.field.password_policy_out_of_range': 'Use between {{min}} and {{max}}.',
  'errors.field.password_rejected': 'This password was not accepted. Choose another.',
  'errors.field.password_too_long': 'Too long: use at most 128 characters.',
  'errors.field.password_too_short': 'Too short: use more characters.',
  'errors.field.password_used_before': 'You have used this password before. Choose a new one.',
  'errors.field.pattern_mismatch': 'This value does not have the expected format.',
  'errors.field.pattern_too_complex':
    'This pattern repeats a group that itself repeats, which could make saving very slow. Simplify it, for example [A-Z]+ instead of ([A-Z]+)+.',
  'errors.field.period_time_invalid': 'Enter times as HH:MM, from 00:00 to 24:00.',
  'errors.field.period_weekday_invalid': 'Choose a day of the week.',
  'errors.field.periods_overlap':
    "Working periods overlap. A night period must also end before the next morning's period starts.",
  'errors.field.person_in_no_group':
    'This person is in no support group, so nothing can be assigned to them.',
  'errors.field.person_not_in_group': 'This person is not a member of the chosen group.',
  'errors.field.phone_not_valid': 'Enter a phone number: digits, spaces, +, - and brackets.',
  'errors.field.plain_connection_refused':
    'A connection without encryption is refused unless you allow it.',
  'errors.field.plan_waits_in_a_loop': 'These steps wait for each other, so none could start.',
  'errors.field.po_padding_range': 'Choose between 0 and 8 digits.',
  'errors.field.po_prefix_invalid': 'Use 2 to 6 capital letters, like PO.',
  'errors.field.po_restart_needs_year':
    "Turn off 'Restart each year' first. Without the year, numbers would repeat.",
  'errors.field.port_not_allowed': 'Use a mail port: 993 (TLS) or 143.',
  'errors.field.private_key_unreadable':
    'The private key cannot be read: paste it unencrypted in PEM format.',
  'errors.field.purchase_order_contract_vendor': "Pick a contract with this order's vendor.",
  'errors.field.quantity_over_max': 'You can ask for at most {{max}}.',
  'errors.field.question_too_long': 'A question can be at most 2,000 characters.',
  'errors.field.quick_sign_in_not_qa_tenant':
    "Only a QA tenant may turn the quick sign-in on. This tenant isn't on the installation's list of non-production tenants.",
  'errors.field.range_end_before_start': 'The end must be after the start.',
  'errors.field.read_category_unknown': 'This kind of read cannot be logged.',
  'errors.field.read_only': 'This field cannot be changed here.',
  'errors.field.read_only_in_stage': 'This field cannot be changed in the current stage.',
  'errors.field.reason_required': 'Give a reason.',
  'errors.field.reassign_group_required':
    'This person is in several groups: choose the one the record moves to.',
  'errors.field.receipt_no_lines': 'Add at least one line to receive.',
  'errors.field.receipt_not_asset_product':
    'This line’s product is no longer an asset product, so no asset can be made from it.',
  'errors.field.receipt_not_consumable':
    'This line’s consumable no longer exists, so its stock cannot be received.',
  'errors.field.receipt_serial_repeated': 'This serial number is already in this delivery.',
  'errors.field.receipt_serials_more_than_units': 'More serial numbers than units received.',
  'errors.field.receipt_site_required':
    'Choose the site where the goods were taken in: stock is kept per site.',
  'errors.field.receipt_too_many_assets':
    'Receive at most {{max}} assets at a time; take the rest in another receipt.',
  'errors.field.receive_more_than_open': 'Only {{open}} still to come on this line.',
  'errors.field.recipient_shape': 'Choose the person or group for this recipient.',
  'errors.field.recipients_required': 'Choose at least one person or group.',
  'errors.field.record_closed': 'Closed incidents cannot be linked as parent or child.',
  'errors.field.record_not_found': 'No record you can see has this ID.',
  'errors.field.replies_are_public':
    'Replies go to people outside the team, so they are always public.',
  'errors.field.report_footer_one_line': 'Keep the footer on one line.',
  'errors.field.report_footer_too_long': 'The footer can be at most {{max}} characters.',
  'errors.field.report_not_found': 'This report does not exist or is not shared with you.',
  'errors.field.requester_always_needed':
    'Subject and requester are always seen and filled in by requesters.',
  'errors.field.requester_audience_empty':
    'Choose at least one requester group, site or department.',
  'errors.field.requester_only': "Only the requester's confirmation sets this code.",
  'errors.field.required': 'This field is required.',
  'errors.field.required_for_known_error':
    'Write a workaround or a root cause before marking a known error.',
  'errors.field.required_for_move': 'Fill this in before the move.',
  'errors.field.required_to_close': 'Needed before closing.',
  'errors.field.required_to_confirm_cause': 'Write the root cause before confirming it.',
  'errors.field.required_to_leave_stage': 'Fill this in before leaving this stage.',
  'errors.field.required_to_resolve': 'Needed before resolving.',
  'errors.field.review_date_past': 'Choose today or a later date.',
  'errors.field.review_required_to_close': "Complete the release's review before closing it.",
  'errors.field.role_disabled': 'This role is retired: it cannot be given to anyone new.',
  'errors.field.role_held_by_record':
    "This role follows the record's own field. Change it in the details panel.",
  'errors.field.row_conflict':
    'This row clashes with an existing configuration item, so it was not added.',
  'errors.field.rule_too_deep': 'Conditions nest at most three levels.',
  'errors.field.same_as_resolution_update_only':
    'Only an update target can use the resolution target’s calendar.',
  'errors.field.same_folder': 'Choose a different folder for its reports.',
  'errors.field.schedule_never_runs': 'With these dates the schedule would never run.',
  'errors.field.scope_not_allowed': 'This scope is not available for this permission.',
  'errors.field.sealed_filter_needs_post':
    'This field is protected, so it can only be filtered on in the list itself, not in a link.',
  'errors.field.service_account_owner_invalid': 'Choose an active technician as the owner.',
  'errors.field.session_absolute_out_of_range':
    'Use at least the idle timeout and at most {{max}} hours.',
  'errors.field.session_idle_out_of_range': 'Use between {{min}} and {{max}} minutes.',
  'errors.field.share_duplicate': 'This is already shared with them.',
  'errors.field.share_everyone_view_only': 'Everyone can only view a dashboard, never edit it.',
  'errors.field.share_principal_mismatch': 'Choose who to share with.',
  'errors.field.share_principal_unknown':
    'This role, group or person no longer exists, or cannot open the console.',
  'errors.field.siem_cert_and_key_together': 'Give the client certificate and its key together.',
  'errors.field.siem_kind_fixed':
    "How entries are sent can't change; add a new destination instead.",
  'errors.field.siem_pem_invalid': "This isn't a usable certificate or key (PEM).",
  'errors.field.siem_port_not_allowed': 'Use a syslog-over-TLS port: 6514, 1514 or 10514.',
  'errors.field.siem_secret_webhook_only': 'Only a webhook has a signing secret.',
  'errors.field.siem_webhook_https_only': 'A webhook is always sent over HTTPS.',
  'errors.field.siem_webhook_json_only': 'A webhook sends JSON only.',
  'errors.field.site_inactive': 'This site is inactive. Choose an active site.',
  'errors.field.site_network_invalid':
    'Enter a range such as 10.1.0.0/16 (with the host part zero), or one address.',
  'errors.field.site_network_too_many': 'At most {{max}} ranges can be mapped.',
  'errors.field.site_not_found': 'This site does not exist.',
  'errors.field.sla_test_field_unknown': 'This is not a field SLA conditions can use.',
  'errors.field.sla_test_value_invalid': 'This value is not valid for the field.',
  'errors.field.software_allocation_one_target':
    'Choose either an installation or a person, not both.',
  'errors.field.software_installation_uninstalled':
    'This software was uninstalled, so no licence can be allocated to it.',
  'errors.field.software_licence_expired': 'This licence has expired, so it cannot be allocated.',
  'errors.field.software_licence_line_no_title':
    "This purchase order line doesn't name a software title.",
  'errors.field.software_licence_line_not_software':
    'This purchase order line is not for software.',
  'errors.field.software_licence_line_other_title':
    'This purchase order line is for a different software title.',
  'errors.field.software_licence_other_title': 'This licence is for different software.',
  'errors.field.software_licence_renew_date_required':
    'This licence has no renewal period: choose the new expiry date.',
  'errors.field.software_licence_renew_not_later': 'Choose a date after the current expiry date.',
  'errors.field.software_licence_title_gone':
    'This software title was removed, so the licence cannot be received against it.',
  'errors.field.software_licence_wrong_target':
    'This licence type counts the other way: computers or people.',
  'errors.field.software_suite_in_suite': 'A suite cannot contain another suite.',
  'errors.field.sso_certificate_expired':
    'The certificate has expired. Ask the identity provider for a current one.',
  'errors.field.sso_certificate_missing': 'The metadata has no signing certificate.',
  'errors.field.sso_certificate_required': "Paste the identity provider's signing certificate.",
  'errors.field.sso_certificate_unreadable':
    'The certificate cannot be read: paste it in PEM format.',
  'errors.field.sso_client_id_required': 'Enter the client ID.',
  'errors.field.sso_client_rejected': 'The identity provider refused this client ID and secret.',
  'errors.field.sso_client_secret_masked':
    'That is the hidden form of the stored secret, not a new one. Leave the field empty to keep the stored secret, or enter the new secret.',
  'errors.field.sso_client_secret_required': 'Enter the client secret.',
  'errors.field.sso_discovery_invalid':
    'This address does not answer like an OpenID Connect issuer.',
  'errors.field.sso_discovery_unreachable': 'SupportX cannot reach this issuer. Check the address.',
  // WP-039 identity: Admin > Sign-in and security
  'errors.field.sso_domain_in_use':
    '{{domain}} is already used by another single sign-on set-up of yours.',
  'errors.field.sso_domain_invalid': '{{domain}} is not a domain name, such as example.com.',
  'errors.field.sso_domain_public':
    '{{domain}} is a public mail service and cannot be used for single sign-on.',
  'errors.field.sso_domain_required': 'Add at least one email domain.',
  'errors.field.sso_domain_taken': 'One of these domains is already used by another organisation.',
  'errors.field.sso_domain_unverified':
    'Prove that your organisation owns {{domain}} before single sign-on can use it.',
  'errors.field.sso_domains_too_many': 'Use at most {{max}} domains.',
  'errors.field.sso_issuer_mismatch':
    'The issuer this address names is a different one. Use the exact issuer address.',
  'errors.field.sso_issuer_required': 'Enter the issuer address.',
  'errors.field.sso_metadata_required':
    'Upload the metadata, give its address, or fill in the sign-in address.',
  'errors.field.sso_metadata_unreachable': 'SupportX cannot fetch the metadata from this address.',
  'errors.field.sso_metadata_unreadable': 'This file is not readable SAML metadata.',
  'errors.field.sso_name_length': 'Use 1 to {{max}} characters.',
  'errors.field.sso_protocol_fixed': 'A set-up keeps its protocol. Add a new one instead.',
  'errors.field.sso_sign_in_url_missing': 'The metadata has no sign-in address.',
  'errors.field.sso_url_invalid': 'Enter a full address that starts with https://.',
  'errors.field.stage_not_open': 'Approvers can only be added to a stage that is waiting now.',
  'errors.field.support_email_domain_not_allowed':
    'Support engineers must use an address at an allowed Extravis domain.',
  'errors.field.support_email_invalid': 'Enter one e-mail address.',
  'errors.field.support_grant_length':
    'Access lasts from 1 hour up to 72 hours in total, extensions included.',
  'errors.field.support_grants_limit':
    'At most three support accesses can be open at once. End one first.',
  'errors.field.support_ip_list_too_long': 'List at most 20 addresses or ranges.',
  'errors.field.support_text_too_long': 'This is too long.',
  'errors.field.survey_dates_whole_weeks':
    'Anonymous survey results count only finished weeks: filter dates by last week, this month or last month, and group dates by week, month, quarter or year. This week shows once it is over.',
  'errors.field.survey_definition_conflict':
    'Another enabled survey already serves this record type.',
  'errors.field.survey_filter_limited':
    'Reports on anonymous survey results filter on one survey and by date only.',
  'errors.field.survey_one_grouping':
    'Reports on anonymous survey results have one grouping, so no two reports can be compared to reveal a hidden group.',
  'errors.field.survey_one_required':
    'Choose one survey: reports on anonymous survey results cover one survey at a time.',
  'errors.field.system_calendar_fixed':
    'Around the clock always counts every hour. Only its name can change.',
  'errors.field.system_only': 'Only an approval rejection sets this code.',
  'errors.field.target_amount_invalid': 'Enter a whole number from 1 to 100,000.',
  'errors.field.target_duplicate': 'This target is already set for this priority.',
  'errors.field.task_field_required': 'Fill this in before completing the task.',
  'errors.field.technician_audience_empty': 'Choose all technicians or at least one group.',
  'errors.field.technician_not_allowed': 'This person cannot work on these records.',
  'errors.field.technician_not_in_group': 'This technician is not a member of the chosen group.',
  'errors.field.template_arithmetic_not_allowed':
    'Templates cannot calculate. Use the values from the list as they are.',
  'errors.field.template_call_not_allowed':
    'Templates cannot run functions. Use the values from the list as they are.',
  'errors.field.template_disabled': 'This template was turned off. Choose another template.',
  'errors.field.template_dynamic_key':
    'Use a value from the list, not one picked while the message is written.',
  'errors.field.template_filter_not_allowed': 'The {{filter}} filter is not allowed in templates.',
  'errors.field.template_format_not_allowed':
    'Templates cannot format text with %. Write the text around the value instead.',
  'errors.field.template_loop_too_deep': 'Lists inside lists can go {{max}} levels deep at most.',
  'errors.field.template_not_found': 'That template no longer exists. Choose another one.',
  'errors.field.template_not_offered':
    'This template is not offered to you. Choose another template.',
  'errors.field.template_private_name':
    '{{name}} cannot be used in a template. Choose a value from the list.',
  'errors.field.template_syntax':
    'The template has a mistake on line {{line}}. Check the braces and tags there.',
  'errors.field.template_tag_not_allowed': 'The {{tag}} block is not allowed in templates.',
  'errors.field.template_variable_unknown':
    '{{variable}} is not a value this notification has. Choose one from the list.',
  'errors.field.time_format_unknown': 'Choose 24-hour or 12-hour time.',
  'errors.field.time_zone_unknown': 'Choose a time zone from the list.',
  'errors.field.timezone_required': 'Include a time zone.',
  'errors.field.title_required': 'Enter a title.',
  'errors.field.too_deep': 'Categories have at most three levels.',
  'errors.field.too_long': 'This is too long.',
  'errors.field.too_many': 'Too many recipients.',
  'errors.field.too_many_actions': 'A rule can have at most {{max}} actions.',
  'errors.field.too_many_addresses': 'Keep at most 20 addresses informed.',
  'errors.field.too_many_approvers': 'A stage can have at most 10 approvers.',
  'errors.field.too_many_assets': 'A record can have at most {{max}} assets.',
  'errors.field.too_many_categories': 'An item can also appear in at most five other categories.',
  'errors.field.too_many_cis': 'A record can have at most {{max}} configuration items.',
  'errors.field.too_many_conditions': 'The filter has too many conditions.',
  'errors.field.too_many_copies': 'Make 1 to {{max}} copies at a time.',
  'errors.field.too_many_decimals': 'Use at most {{max}} decimal places.',
  'errors.field.too_many_items': 'There are too many entries.',
  'errors.field.too_many_keys': 'A licence holds at most 20 keys.',
  'errors.field.too_many_keywords': 'Use at most 20 keywords per language.',
  'errors.field.too_many_levels': 'At most {{max}} escalation levels per target.',
  'errors.field.too_many_options': 'A question can have at most 50 choices.',
  'errors.field.too_many_questions': 'A form can have at most 30 questions.',
  'errors.field.too_many_recipients': 'Up to 50 people and 20 groups.',
  'errors.field.too_many_records': 'Choose at most {{max}} records.',
  'errors.field.too_many_rows': 'There are more rows than this question allows.',
  'errors.field.too_many_rules': 'A stage can have at most 5 automatic approval rules.',
  'errors.field.too_many_shares':
    'A dashboard can be shared with at most {{max}} roles, groups and people.',
  'errors.field.too_many_stages': 'An approval can have at most 10 stages.',
  'errors.field.too_many_tasks': 'A plan can have at most 20 tasks.',
  'errors.field.too_many_values': 'Choose at most {{max}}.',
  'errors.field.topic_too_deep': 'Topics can be at most {{max}} levels deep.',
  'errors.field.topic_under_itself': 'A topic cannot go under itself or one of its subtopics.',
  'errors.field.trigger_event_not_offered': 'This kind of record does not offer that event.',
  'errors.field.trusted_certificate_already_trusted':
    'Certificate {{position}} is already trusted.',
  'errors.field.trusted_certificate_empty': 'The file is empty.',
  'errors.field.trusted_certificate_expired': 'Certificate {{position}} has expired.',
  'errors.field.trusted_certificate_not_ca':
    "Certificate {{position}} isn't a certificate authority. Upload your organisation's CA certificate, not a server's.",
  'errors.field.trusted_certificate_not_yet_valid': "Certificate {{position}} isn't valid yet.",
  'errors.field.trusted_certificate_private_key':
    'This file contains a private key. Upload only the CA certificate, and keep the key safe.',
  'errors.field.trusted_certificate_too_large': 'The file is larger than 64 KB.',
  'errors.field.trusted_certificate_too_many':
    'The list holds 20 certificates at most. Remove one first.',
  'errors.field.trusted_certificate_unreadable':
    "This file isn't a certificate SupportX can read. Use a PEM or DER file.",
  'errors.field.trusted_certificate_weak_key':
    'Certificate {{position}} has a weak key. Use RSA 2048 bits or more, or EC P-256 or stronger.',
  'errors.field.trusted_certificate_weak_signature':
    "Certificate {{position}} is signed with SHA-1 or MD5, which aren't safe.",
  'errors.field.trusted_servers_too_many': 'Name 5 servers at most.',
  'errors.field.type_cannot_change':
    "A field's type cannot change. Add a new field and retire this one.",
  'errors.field.unknown_article_type': 'This article type does not exist or is retired.',
  'errors.field.unknown_builtin_report': 'This built-in report does not exist.',
  'errors.field.unknown_category': 'One of these categories does not exist here.',
  'errors.field.unknown_column': 'This column does not exist for these records.',
  'errors.field.unknown_dimension': 'Reports cannot be grouped by this field.',
  'errors.field.unknown_entity': 'There is nothing of this kind to report on.',
  'errors.field.unknown_field': 'You cannot filter on this field.',
  'errors.field.unknown_folder': 'This folder does not exist any more.',
  'errors.field.unknown_group': 'One of these groups does not exist here.',
  'errors.field.unknown_key': 'This filter setting is not recognised.',
  'errors.field.unknown_language': 'Only English, Arabic and Urdu names are supported.',
  'errors.field.unknown_measure': 'This measure is not available for these records.',
  'errors.field.unknown_operator': 'This comparison is not recognised.',
  'errors.field.unknown_option': "This choice is not one of the question's options.",
  'errors.field.unknown_parameter': 'This list option is not recognised.',
  'errors.field.unknown_permission': 'This permission does not exist.',
  'errors.field.unknown_placeholder': "Use only the form's question keys, or {person}, in braces.",
  'errors.field.unknown_priority': 'Choose a priority from the list.',
  'errors.field.unknown_question': 'This form has no such question.',
  'errors.field.unknown_recipient':
    'Someone chosen is no longer active, or a group no longer exists.',
  'errors.field.unknown_record_type': 'Choose what the rule applies to.',
  'errors.field.unknown_reference': 'A person or group named here no longer exists.',
  'errors.field.unknown_role': 'This role does not exist here. Choose one from the list.',
  'errors.field.unknown_section': 'This form has no such section.',
  'errors.field.unknown_site': 'Choose a site that exists and is in use.',
  'errors.field.unknown_sort_field': 'The list cannot be sorted by this field.',
  'errors.field.unknown_stage': 'This type has no such stage.',
  'errors.field.unknown_time_zone': 'Choose a time zone from the list.',
  'errors.field.unknown_value': 'This value does not exist (any more).',
  'errors.field.unknown_variable':
    'This uses a variable that does not exist. Pick one from the list.',
  'errors.field.url_not_valid': 'Enter a web address starting with https:// or http://.',
  'errors.field.user_not_found': 'This person does not exist in your organisation.',
  'errors.field.value_no_longer_valid': 'This value is no longer available.',
  'errors.field.value_not_allowed': 'This comparison does not take a value.',
  'errors.field.value_required_by_system':
    '"Other" cannot be retired: it is the way out when no reason fits.',
  'errors.field.value_too_long': 'This value is too long.',
  'errors.field.value_too_long_max': 'Use at most {{max_length}} characters.',
  'errors.field.value_too_short': 'Use at least {{min}} characters.',
  'errors.field.vendor_inactive': "This vendor is inactive and can't be picked.",
  'errors.field.vendor_name_taken': 'Another vendor has this name.',
  'errors.field.vendor_not_found': 'This vendor no longer exists.',
  'errors.field.vendor_support_disabled': 'Vendor support is turned off for this organisation.',
  'errors.field.view_filter_not_shareable':
    "This view filters on a field some people can't see, so it can only stay private. Remove that condition to share it.",
  'errors.field.view_filter_sealed_value':
    "This filter holds a protected value that can't be sent here. Type the value again.",
  'errors.field.view_filter_withheld_unknown':
    'A hidden condition in this view no longer matches what was saved. Remove it and add it again.',
  'errors.field.week_empty': 'Add at least one working period.',
  'errors.field.week_start_unknown': 'Choose the day the week starts.',
  'errors.field.week_too_many_periods': 'A week can have at most 28 working periods.',
  'errors.field.whole_number_required': 'Enter a whole number.',
  'errors.field.wider_than_topic':
    "An article can only narrow its topic's audience, never widen it.",
  'errors.field.window_end_before_start': 'Must be after the start.',
  'errors.field.workflow_disabled': 'This workflow is switched off. Switch it on first.',
  'errors.field.workflow_not_found': 'Choose a workflow that exists.',
  'errors.field.workflow_not_published': 'Publish this workflow first.',
  'errors.field.workflow_wrong_record_type': 'This workflow is for another kind of record.',
  'errors.field.would_loop': 'A release cannot be part of itself, directly or through others.',
  'errors.field_access_limit_reached':
    'Your organisation already has {{limit}} field rules, the most allowed. Remove one first.',
  'errors.field_access_rule_exists':
    'This role already has a rule for this field. Change that rule instead.',
  'errors.field_access_rule_not_found': 'This field rule no longer exists.',
  'errors.field_keys_unavailable':
    'Protected information cannot be read or saved right now: the installation key is not available. Ask your administrator to check it.',
  'errors.field_not_permitted': 'This report uses a field that is not available to you.',
  'errors.field_not_ruleable': 'This field cannot be restricted.',
  'errors.field_read_only': "You may only read this field, so it can't be changed.",
  'errors.file_link_expired': 'The link expired. Open the file again.',
  'errors.file_not_an_image': 'This file is not an image.',
  'errors.file_not_found': 'This file does not exist or you cannot see it.',
  'errors.file_not_ready': 'This file is not ready to open.',
  'errors.file_not_rescannable': 'This file cannot be checked again.',
  'errors.file_owner_not_allowed': 'Files cannot be attached there.',
  'errors.file_owner_not_found': 'What you are attaching to does not exist or you cannot see it.',
  'errors.file_staff_only':
    "Only the service desk can remove files or add them to someone else's message.",
  'errors.file_thumbnail_not_found': 'This file has no preview.',
  'errors.file_too_large': 'The file is larger than the limit of {{limit_mb}} MB.',
  'errors.file_type_blocked': 'Files of this type are not allowed (.{{extension}}).',
  'errors.files_not_configured': 'Files cannot be stored: file encryption keys are not configured.',
  'errors.follower_not_found': 'This person is not following it.',
  'errors.group_not_found': 'The support group was not found.',
  'errors.group_not_led': 'You can only manage the groups you lead.',
  'errors.handoff_invalid': 'This sign-in has expired or was already used. Please sign in again.',
  'errors.holiday_list_not_found': 'This holiday list does not exist or was deleted.',
  'errors.holiday_not_found': 'This holiday does not exist or was deleted.',
  'errors.ical_too_large': 'The file is larger than 1 MB.',
  'errors.idempotency_key_reused':
    'This request was already used for different data. Start a new request.',
  'errors.idempotency_request_in_progress':
    'The same request is still being processed. Please wait a moment.',
  'errors.identity_admin_not_configured':
    'Sign-in settings are not set up on this installation yet. Ask your administrator to run the identity set-up step.',
  'errors.identity_admin_unavailable':
    'The sign-in service cannot be reached right now. Try again in a moment.',
  'errors.identity_organization_missing':
    'Your organisation is not set up for sign-in yet. Ask your administrator.',
  'errors.identity_provider_unavailable':
    'Sign-in is temporarily unavailable. Please try again shortly.',
  'errors.idp_groups_unavailable':
    'Your sign-in groups could not be read just now. Try signing in again in a moment.',
  'errors.import_cell_too_long': 'A cell in the file is too long.',
  'errors.import_connector_unavailable':
    "This source's connection can't read yet. Ask an administrator.",
  'errors.import_file_drop_blocked':
    "This address isn't allowed from here. Ask the installation's administrator to allow its host.",
  'errors.import_file_drop_credential_type':
    'A scheduled file can only use an API token. Set the credential again as an API token.',
  'errors.import_file_drop_credential_unreadable':
    "The saved credential couldn't be read here, so the file was not fetched. Set the credential again.",
  'errors.import_file_drop_empty': 'The file had no rows below its header row.',
  'errors.import_file_drop_encoded':
    'The server sent the file compressed. Ask for it to be served uncompressed.',
  'errors.import_file_drop_encoding': "The file isn't in the text encoding chosen for this source.",
  'errors.import_file_drop_fetch_failed': 'The file could not be fetched.',
  'errors.import_file_drop_format_mismatch':
    "The file isn't the kind chosen for this source (CSV or Excel).",
  'errors.import_file_drop_http_status': 'The server refused to send the file.',
  'errors.import_file_drop_infected': 'The file looks unsafe and was not read.',
  'errors.import_file_drop_insecure': 'The file must come over a secure (https) connection.',
  'errors.import_file_drop_invalid': "The file's address can't be used.",
  'errors.import_file_drop_redirect':
    "The server sent the file somewhere else. Use the file's final address.",
  'errors.import_file_drop_scanner_unavailable':
    "The virus scanner couldn't check the file, so it was not read. It will be tried on the next run.",
  'errors.import_file_drop_timeout': 'The server took too long to send the file.',
  'errors.import_file_drop_tls': "The server's certificate couldn't be trusted.",
  'errors.import_file_drop_too_large': 'The file is larger than an import allows.',
  'errors.import_file_drop_unreachable': "The server couldn't be reached.",
  'errors.import_file_empty': 'The file has no rows.',
  'errors.import_file_not_readable':
    "The file can't be read. Save it as CSV or Excel (.xlsx) and try again.",
  'errors.import_file_not_utf8': 'Save the CSV file as UTF-8 and try again.',
  'errors.import_file_too_large': 'The file is larger than {{max_mb}} MB.',
  'errors.import_file_unsafe': 'The file looks unsafe and was not read.',
  'errors.import_identity_inactive':
    "This source's run-as identity is switched off, so nothing was imported.",
  'errors.import_pickup_changed':
    'The file changed after it was picked up. The next run reads it again.',
  'errors.import_pickup_folder_invalid':
    "The folder can't be opened. Ask your administrator to check it.",
  'errors.import_pickup_folder_not_offered':
    "This folder isn't available. Pick one of the listed folders.",
  'errors.import_pickup_no_file': 'There is no new file in the folder.',
  'errors.import_pickup_not_regular': 'The entry is not a plain file and was not read.',
  'errors.import_pickup_too_large': 'The file is larger than an import allows and was not read.',
  'errors.import_pickup_unavailable': "Folder pickup isn't set up on this installation.",
  'errors.import_pickup_unreadable': "The folder or file couldn't be read.",
  'errors.import_reader_missing': "This import's source can't be read here. Ask an administrator.",
  'errors.import_rest_blocked': "The API's address is on a network imports may not reach.",
  'errors.import_rest_credential_missing': "Set the source's secret before it runs.",
  'errors.import_rest_credential_type':
    'The saved secret is the wrong kind for this sign-in method.',
  'errors.import_rest_credential_unreadable':
    "The saved secret can't be read here, so nothing was asked. Set it again.",
  'errors.import_rest_deadline': 'The run took longer than 10 minutes and stopped.',
  'errors.import_rest_encoded': 'The API sent its answer compressed. Ask for it uncompressed.',
  'errors.import_rest_fetch_failed': "The API couldn't be read.",
  'errors.import_rest_http_status': 'The API refused the request.',
  'errors.import_rest_insecure': 'The API must be reached over a secure (https) connection.',
  'errors.import_rest_invalid': "The API's address can't be used.",
  'errors.import_rest_items_missing':
    'No list of records was found where the source says they are.',
  'errors.import_rest_next_link_invalid': "The API's next page address can't be used.",
  'errors.import_rest_next_link_loop':
    'The API sent a page address it had already sent, so the run stopped.',
  'errors.import_rest_next_link_origin':
    'The API pointed the next page at another server, so the run stopped without sending the credential there.',
  'errors.import_rest_not_json': "The API's answer wasn't JSON.",
  'errors.import_rest_rate_limited':
    'The API kept asking to slow down, so the run stopped. It runs again at its next time.',
  'errors.import_rest_redirect': 'The API tried to send the run elsewhere. Use the final address.',
  'errors.import_rest_timeout': 'The API took too long to answer.',
  'errors.import_rest_tls': "The API's certificate couldn't be trusted.",
  'errors.import_rest_token_invalid': "The sign-in server's answer couldn't be used.",
  'errors.import_rest_token_refused': 'The sign-in server refused the client ID or secret.',
  'errors.import_rest_too_deep': "The API's answer is nested too deeply to read.",
  'errors.import_rest_too_large': 'The API sent more data than one run allows.',
  'errors.import_rest_too_many_columns': 'The records have more fields than an import allows.',
  'errors.import_rest_too_many_pages': 'The API sent more pages than one run allows.',
  'errors.import_rest_unauthorized': 'The API refused the credential.',
  'errors.import_rest_unreachable': "The API couldn't be reached.",
  'errors.import_restart_needs_match_key':
    "This import can't start again safely without a match key. Choose a match key and run it again.",
  'errors.import_row_decided': 'Someone has already decided this row.',
  'errors.import_row_not_found': 'This row does not exist.',
  'errors.import_run_finished': 'This import has already finished.',
  'errors.import_run_not_checked': 'Run a check of this file first.',
  'errors.import_run_not_found': 'This import does not exist or is not yours to see.',
  'errors.import_run_not_yours': 'Only the person who started this import can run it for real.',
  'errors.import_run_stalled': 'This import stopped making progress and was ended.',
  'errors.import_source_busy':
    "This source's last import is still running, so this one was skipped.",
  'errors.import_source_gone': 'This import source was removed, so its run stopped.',
  'errors.import_source_name_taken': 'Another import source already has this name.',
  'errors.import_source_no_credential': 'No credential is set for this source yet.',
  'errors.import_source_not_found': 'This import source no longer exists.',
  'errors.import_source_paused': 'This source is switched off. Switch it on to run it.',
  'errors.import_source_setting_invalid':
    "This source's file settings are no longer valid. Edit the source and save it again.",
  'errors.import_target_not_found': "You can't import into this here.",
  'errors.import_target_unavailable': 'This kind of import is no longer available.',
  'errors.import_too_many_columns': 'The file has too many columns.',
  'errors.import_too_many_rows': 'The file has too many rows.',
  'errors.incident_has_problem':
    'This incident is already linked to {{display_id}}. Move it to confirm.',
  'errors.insert_too_large':
    "The article's images are too large to insert together: at most {{limit_mb}} MB.",
  'errors.instance_not_failed': 'Only a failed workflow can be retried.',
  'errors.instance_not_running': 'This workflow is not running, so it cannot be stopped.',
  'errors.instance_running': 'Stop this workflow before running it again.',
  'errors.instances_not_in_workflow':
    'Some of the chosen runs are not runs of this workflow ({{count}}).',
  'errors.interactive_session_required':
    'Do this in the web console while signed in. API keys and the mobile app cannot.',
  'errors.internal_error': 'Something went wrong on our side. Please try again.',
  'errors.invalid_choice': 'This value is not one of the choices.',
  'errors.invalid_cursor': 'This page link is no longer valid. Please reload the list.',
  'errors.invalid_date': 'Enter a date such as 2026-11-30.',
  'errors.invalid_display_id': 'This is not an article ID such as KB-12.',
  'errors.invalid_email': 'This is not an e-mail address.',
  'errors.invalid_etag':
    'The item version sent with this change is not valid. Reload and try again.',
  'errors.invalid_filter': 'The filter could not be applied. Check the highlighted condition.',
  'errors.invalid_idempotency_key': 'The request identifier is not valid.',
  'errors.invalid_login_state': 'This sign-in link has expired. Please start again.',
  'errors.invalid_mobile_challenge':
    'The app could not start signing in. Please update the app and try again.',
  'errors.invalid_number': 'Enter a number.',
  'errors.invalid_page_size': 'Too many rows were requested for one page.',
  'errors.invalid_report': 'This report cannot run as it is. Check the highlighted parts.',
  'errors.invalid_sort': 'The list cannot be sorted this way.',
  'errors.invalid_tenant_id': 'The organisation identifier is not valid.',
  'errors.invalid_transition':
    'This is not possible in the current status. Reload to see the latest.',
  'errors.invalid_value': 'This value is not valid.',
  'errors.investigator_not_found': 'This person is not an investigator of this problem.',
  'errors.invitation_already_signed_in':
    'This person has signed in already, so there is nothing to invite them to.',
  'errors.invitation_needs_email': 'Add an email address to this person first.',
  'errors.invitation_not_found': 'This invitation was not found.',
  'errors.invitation_not_pending':
    'This invitation is no longer waiting: it was accepted or withdrawn.',
  'errors.invitation_pending': 'This person has an invitation waiting. Send it again instead.',
  'errors.invitation_person_cannot_sign_in':
    'This person is deactivated or not allowed to sign in.',
  'errors.invite_link_has_account':
    'This person already has a password: they sign in as usual, so there is no link to copy.',
  'errors.invite_link_invalid':
    'This invitation link does not work. It may have been used, replaced by a newer one, or run out. Ask whoever invited you for a new link.',
  'errors.invite_link_mail_configured':
    'Outgoing mail is set up, so the invitation goes by e-mail. Send it again instead of copying a link.',
  'errors.invoice_not_flagged': 'Only a flagged invoice can be accepted or disputed.',
  'errors.invoice_self_accept':
    'You entered or last changed this invoice, so someone else must accept it.',
  'errors.ip_not_allowed':
    'Your organisation does not allow sign-in from this network. Connect from an allowed network, or ask your administrator.',
  'errors.job_kind_not_available': 'This kind of job is not available yet.',
  'errors.job_size': 'Choose between 1 and {{max}} runs.',
  'errors.kb_article_not_editable':
    'You cannot edit this article. Its owner or a knowledge manager can.',
  'errors.kb_article_not_found': 'This article does not exist or is not shared with you.',
  'errors.kb_article_not_published': 'This article has no published version to insert yet.',
  'errors.kb_article_withdrawn': 'This article is no longer available.',
  'errors.kb_cannot_approve':
    "You cannot approve this article. The topic's owner or an approver can.",
  'errors.kb_cannot_delete': 'You cannot move this article to the trash.',
  'errors.kb_cannot_withdraw': 'You cannot withdraw this article.',
  'errors.kb_draft_exists': 'A draft in this language is already open. Continue that one.',
  'errors.kb_draft_in_review': 'This version is in review and cannot be changed now.',
  'errors.kb_draft_not_found': 'There is no draft of this article in that language.',
  'errors.kb_import_file_not_readable': 'Use a {{csv}} or {{xlsx}} file.',
  'errors.kb_import_file_purged':
    'The file of this import was removed after 90 days. Upload it again.',
  'errors.kb_import_file_too_large': 'The file is larger than {{max_mb}} MB.',
  'errors.kb_import_no_match': 'No article has this ID.',
  'errors.kb_import_not_checked': 'Only a finished dry run can be run.',
  'errors.kb_import_not_found': 'This import does not exist.',
  'errors.kb_import_not_yours': 'Only the person who checked this file can run it.',
  'errors.kb_import_update_not_allowed':
    'Updating is off for this import: leave the article ID empty.',
  'errors.kb_link_not_found': 'This link no longer exists.',
  'errors.kb_not_a_draft': 'Only a draft can be sent for review.',
  'errors.kb_not_in_review': 'This version is not waiting for review.',
  'errors.kb_not_published': 'This article is not published yet.',
  'errors.kb_record_has_no_resolution': 'This record has no resolution to save as knowledge yet.',
  'errors.kb_record_not_found': 'This record does not exist or is not shared with you.',
  'errors.kb_requesters_off': 'Knowledge articles are not available here.',
  'errors.kb_self_approval_off':
    'Authors cannot approve their own articles here. Ask another approver.',
  'errors.kb_topic_in_trash':
    'Its topic is in the trash. Restore the topic first, or choose another topic.',
  'errors.kb_topic_not_found': 'This topic does not exist or is not shared with you.',
  'errors.kb_type_not_found': 'This article type does not exist.',
  'errors.kb_version_not_published':
    'That version is no longer the one readers see. Reload the article and try again.',
  'errors.kb_vote_comment_too_long': 'Keep the comment to 1,000 characters.',
  'errors.kb_vote_reason_for_no_only': 'A reason goes with "No" only.',
  'errors.kb_vote_reason_unknown': 'Choose one of the reasons offered.',
  'errors.last_break_glass_admin':
    'This is the last emergency administrator while single sign-on is required. Name another first, or stop requiring single sign-on.',
  'errors.last_tenant_admin': 'The organisation must keep at least one tenant administrator.',
  'errors.ldap_attribute_invalid': 'Enter a directory attribute name: letters, digits and hyphens.',
  'errors.ldap_bind_password_missing': 'No bind password is stored. Enter it again.',
  'errors.ldap_dn_invalid': 'Enter a distinguished name such as OU=People,DC=example,DC=com.',
  'errors.ldap_federation_keycloak_unavailable':
    'The identity service did not answer. The directory will be connected when it is back.',
  'errors.ldap_federation_not_applied':
    "The identity service didn't keep the directory settings. Your saved settings are unchanged; save them again.",
  'errors.ldap_federation_not_installed':
    'AD/LDAP is not turned on for this installation. Ask your administrator to enable it.',
  'errors.ldap_federation_refused':
    'The identity service refused the directory settings. Check the server, bind account and paths.',
  'errors.ldap_filter_invalid': 'Enter an LDAP filter in brackets, such as (objectClass=person).',
  // WP-040 AD/LDAP (D-130)
  'errors.ldap_host_invalid':
    "Enter the directory server's host name or IP address, without ldap:// or a path.",
  'errors.ldap_single_tenant_only':
    'AD/LDAP directories can only be connected on an installation that serves one organisation.',
  'errors.legal_hold_not_set': 'This person is not on legal hold.',
  'errors.lifecycle_draft_exists':
    'This life cycle already has a draft. Open it, or throw it away first.',
  'errors.lifecycle_draft_not_found': 'This life cycle has no draft. Start one to make changes.',
  'errors.lifecycle_version_has_problems_one':
    'The draft has {{count}} problem to fix before it can be published.',
  'errors.lifecycle_version_has_problems_other':
    'The draft has {{count}} problems to fix before it can be published.',
  'errors.lifecycle_version_last_published':
    'Version {{number}} is the one new records start on, so it cannot be retired.',
  'errors.lifecycle_version_not_found': 'This life cycle version was not found.',
  'errors.lifecycle_version_not_published': 'Only a published version can be retired.',
  'errors.limit_reached':
    'Your plan’s limit for this has been reached. Ask your administrator to extend the plan.',
  'errors.link_has_own_route':
    'This link is removed in its own place: unlink the incident, or undo the merge.',
  'errors.link_not_found': 'This link does not exist, or it was removed.',
  'errors.linked_records_not_available': 'Linked records are not available yet.',
  'errors.list_body_too_large':
    'This list request is too large. Make the filter shorter and try again.',
  'errors.list_not_found': 'This list does not keep settings.',
  'errors.live_call_needs_record':
    'A live call needs a test run on a record, not on sample values.',
  'errors.live_call_not_allowed': 'Only a webhook or notify step can make a live call from a test.',
  'errors.live_call_used': 'This test run has already made its one live call.',
  'errors.login_failed': 'Sign-in did not complete. Please try again.',
  'errors.login_not_this_browser':
    'This sign-in was started in another browser or has expired. Please sign in again here.',
  'errors.mail_address_invalid': 'An email address is not valid.',
  'errors.mail_attachment_name': 'An attachment name is not valid.',
  'errors.mail_attachment_type': 'This type of file cannot be sent by email.',
  'errors.mail_attachments_too_large': 'The attachments are larger than 10 MB together.',
  'errors.mail_block_rule_exists': 'A rule for this already exists.',
  'errors.mail_block_rule_not_found': 'This block rule does not exist.',
  'errors.mail_block_rules_full': 'There can be {{max}} block rules at most. Remove one first.',
  'errors.mail_content_gone': "This e-mail's text is no longer kept. Write the reply again.",
  'errors.mail_kind_invalid': 'This kind of email is not known.',
  'errors.mail_language_invalid': 'This language is not available for email.',
  'errors.mail_not_configured':
    'Outgoing mail is not set up on this installation. Ask your operator to configure it.',
  'errors.mail_not_waiting': 'This message is no longer waiting: someone handled it already.',
  'errors.mail_recipient_undeliverable': 'This message has no address it can be delivered to.',
  'errors.mail_recipients': 'Send to between 1 and 50 recipients.',
  'errors.mail_sender_invalid': 'The sender name or reply-to address is not valid.',
  'errors.mail_status_staff_only': 'Only people who reply on records can see this.',
  'errors.mail_subject_invalid': 'The subject must be one line of at most 300 characters.',
  'errors.mailbox_address_taken': 'Another mailbox already reads this address.',
  'errors.mailbox_credential_unreadable':
    "The app's secret or certificate is missing or cannot be read. Enter it again.",
  'errors.mailbox_key_ring_missing':
    "Mailbox passwords cannot be stored safely yet: the installation's key ring is not set up.",
  'errors.mailbox_not_found': 'This mailbox does not exist.',
  'errors.mailbox_sign_in_not_needed': 'This mailbox does not need anyone to sign in.',
  // WP-040 session 2: directory sync.
  'errors.managed_by_directory': 'Your directory keeps this field. Change it there.',
  'errors.mapping_exists': 'That group is already mapped to this role or support group.',
  'errors.mapping_grants_privileged_access':
    'This would give administrator-level access from outside SupportX. Allow it in the group mapping settings first.',
  'errors.mapping_in_use_choice_required':
    'People hold access through this group mapping. Choose whether they keep it or lose it now.',
  'errors.mapping_not_found': 'That group mapping no longer exists.',
  'errors.mapping_source_not_found': 'That directory or single sign-on set-up no longer exists.',
  'errors.measure_not_permitted':
    'You may not see this figure: it needs access to its data (for asset money, the right to see financials).',
  'errors.merge_undo_not_exact':
    'This merge cannot be undone exactly any more, because the incidents have changed since.',
  'errors.merge_widens_audience':
    'Merging lets more people see these incidents: {{staff}} staff, {{requesters}} requesters of the incident you keep and {{followers}} requesters of the duplicate. Confirm to go ahead.',
  'errors.message_refused': 'The mail server refused the message.',
  'errors.method_not_allowed': 'This action is not supported here.',
  'errors.mfa_enrolment_due':
    'This organisation requires two-step sign-in and your time to set it up has ended. Sign out and sign in again to set it up.',
  'errors.mfa_enrolment_unavailable':
    'Two-step sign-in has to be set up first, but the sign-in service cannot be reached. Try again in a moment.',
  'errors.mfa_not_used':
    'This organisation requires two-step sign-in. Sign in again and use your authenticator app or security key when asked.',
  'errors.mfa_reset_not_signed_in':
    'This person has not signed in yet, so there is nothing to reset.',
  'errors.mfa_reset_own': 'You cannot reset your own two-step sign-in. Ask another administrator.',
  'errors.mobile_mfa_enrolment_required':
    'Your organisation requires two-step sign-in on the mobile app. Set it up in your account, then switch again.',
  'errors.mobile_not_allowed':
    'Your organisation does not allow the mobile app. Use SupportX in a web browser.',
  'errors.mobile_session_required': 'Only the SupportX mobile app can read this.',
  'errors.monitoring_connection_name_taken': 'Another MonetX connection already has this name.',
  'errors.monitoring_connection_not_found': 'The MonetX connection was not found.',
  'errors.monitoring_incidents_not_available': "Incidents can't be made from MonetX problems yet.",
  'errors.monitoring_policy_exists': 'This connection already has a policy: change it instead.',
  'errors.monitoring_policy_not_found': 'This connection has no problem policy.',
  'errors.monitoring_webhook_body_invalid': "The delivery isn't a list of problems.",
  'errors.monitoring_webhook_refused': "This delivery isn't accepted.",
  'errors.name_invalid': 'Give it a name of up to 200 characters.',
  'errors.name_taken': 'This name is already used.',
  'errors.network_error':
    'SupportX cannot be reached right now. Check your connection; we will keep trying.',
  'errors.no_organization':
    'Your account is not linked to any organisation yet. Please contact your administrator.',
  'errors.node_not_found': 'That step is not in this version of the workflow.',
  'errors.node_not_mapped': 'A step this run is at has no place in the new version: map it to one.',
  'errors.not_a_member': 'You are not a member of that organisation.',
  'errors.not_a_person': 'This is a service identity, not a person: it has no cost per hour.',
  'errors.not_a_service_identity':
    'Only a workflow’s or connector’s own identity can be changed here.',
  'errors.not_acceptable': 'The requested format is not supported.',
  'errors.not_an_approver': 'You are not one of the approvers here, so you can’t decide this.',
  'errors.not_cancelable_from_here': 'It cannot be cancelled from where it is now.',
  'errors.not_closable_from_here': 'It cannot be closed from where it is now. Move it on first.',
  'errors.not_convertible': 'This kind of record cannot be converted.',
  'errors.not_found': 'The item was not found.',
  'errors.not_known_error': '{{display_id}} is not a known error.',
  'errors.not_major': '{{display_id}} is not a major incident.',
  'errors.not_merged': '{{display_id}} is not merged, so there is nothing to undo.',
  'errors.not_resolved': 'This is no longer waiting for your answer: it is not resolved now.',
  'errors.not_the_decider':
    'Only the person assigned (or, when nobody is, someone who may edit it) can decide this.',
  'errors.not_visible': 'You cannot see this change, so it was left as it is.',
  'errors.nothing_to_override':
    'This change is not waiting for approval again, so there is nothing to override.',
  'errors.nothing_to_retry': 'There is no failed step to run again.',
  'errors.notification_event_not_found': 'This notification event does not exist.',
  'errors.notification_group_not_found': 'This group does not exist or was removed.',
  'errors.notification_language_not_found': 'Templates are kept in English, Arabic and Urdu only.',
  'errors.notification_not_found': 'This notification does not exist or is not yours.',
  'errors.notification_preview_unavailable': 'This kind of record cannot be previewed yet.',
  'errors.notification_record_not_found': 'This record does not exist or is not available to you.',
  'errors.notification_rule_locked':
    'This is a security notice: no one can switch it off, change who gets it or reset it.',
  'errors.notification_template_locked':
    'This is a security notice: its wording cannot be changed.',
  'errors.notification_template_version_not_found': 'That version of the template does not exist.',
  'errors.notification_test_no_address':
    'Your account has no e-mail address, so the test cannot be sent.',
  'errors.notification_test_refused':
    'The mail server refused this test e-mail. Check the template and outgoing mail settings.',
  'errors.notify_count_changed':
    'The number of people changed to {{people}}: check and send again.',
  'errors.notify_link_not_found':
    'This link no longer works. It may have been used already, or it has expired.',
  'errors.notify_too_many':
    'A notification can reach at most {{max}} people (this would be {{people}}).',
  'errors.on_behalf_out_of_scope':
    "You can't raise a request for this person. Ask your service desk.",
  'errors.one_target_required': 'Choose either a role or a support group.',
  'errors.open_work_blocked': 'This cannot be done while this work is open: {{items}}.',
  'errors.open_work_unconfirmed': 'Work is still open: {{items}}. Confirm to go ahead anyway.',
  'errors.order_out_of_date': 'The list changed meanwhile. Reload it and order again.',
  'errors.out_of_range': 'This value is outside the allowed range.',
  'errors.own_profile_only': 'You can only change your own preferences.',
  'errors.parallel_in_progress':
    'This run is inside parallel branches and cannot move until they join.',
  'errors.password_policy_not_saved': 'Save the password policy first.',
  'errors.password_policy_platform': 'The platform sets the password policy on this installation.',
  'errors.password_reset_not_signed_in':
    'This person has not signed in yet. Send them an invitation instead.',
  'errors.payload_too_large': 'What was sent is too large to accept. Send less, or a smaller file.',
  'errors.pdf_not_available': 'PDF export is not available on this server.',
  'errors.people_import_file_not_readable': 'Use a CSV file or an Excel workbook ({{xlsx}}).',
  'errors.people_import_file_too_large': 'The file is larger than 5 MB.',
  'errors.people_import_file_unsafe':
    'The workbook was not opened: it unpacks to far more than its size.',
  'errors.people_measures_not_permitted':
    'This report shows figures about individual people, which are not available to you.',
  'errors.permission_denied': 'You do not have permission to do this.',
  'errors.person_already_erased': 'This person has been erased.',
  'errors.person_erasure_in_progress':
    'This person is being erased; they cannot be reactivated or changed.',
  'errors.person_on_legal_hold': 'This person is on legal hold and cannot be erased.',
  'errors.person_search_masked':
    "People's names and e-mail addresses are hidden for this account, so it can't search by them.",
  'errors.pick_list_not_found': 'That list does not exist.',
  'errors.pick_list_value_not_found': 'That value no longer exists.',
  'errors.plain_connection_refused':
    'A connection without encryption is refused unless you allow it.',
  'errors.plan_section_not_found': 'This plan section does not exist.',
  // WP-008: API conventions (concurrency, idempotency, filters, sorting, paging).
  'errors.precondition_required':
    'This change needs the version you are editing. Reload the item and try again.',
  'errors.preview_ended': 'The preview has ended. Start a new one from the console.',
  'errors.preview_handoff_invalid':
    'This preview link has expired or was already used. Start a new preview from the console.',
  'errors.preview_not_allowed': 'You cannot preview the portal as this person.',
  'errors.preview_read_only': 'This is a preview: nothing can be changed while previewing.',
  'errors.private_key_unreadable':
    'The private key cannot be read: paste it unencrypted in PEM format.',
  'errors.privilege_escalation': 'You cannot give access you do not have yourself.',
  'errors.problem_closed': '{{display_id}} is closed, so it cannot be merged.',
  'errors.purchase_order_action_not_allowed':
    "That can't be done to a purchase order in this status.",
  'errors.purchase_order_action_refused': "This purchase order isn't ready for that yet.",
  'errors.purchase_order_invoice_not_found': "This invoice isn't there any more.",
  'errors.purchase_order_line_not_found': "This line doesn't exist or was removed.",
  'errors.purchase_order_not_deletable':
    'Only a draft or cancelled purchase order can go to the trash.',
  'errors.purchase_order_not_editable': 'Only a draft purchase order can be changed.',
  'errors.purchase_order_not_found': "This purchase order doesn't exist or was deleted.",
  'errors.purchase_order_not_invoiceable':
    'Invoices can be entered only once goods have been received.',
  'errors.purchase_order_not_receivable':
    'Goods can be received only against an ordered purchase order.',
  'errors.quick_sign_in_not_configured':
    'Quick sign-in isn’t set up on this stack: run make dev-quick-sign-in.',
  'errors.quick_sign_in_refused': 'Keycloak refused this quick sign-in.',
  'errors.quick_sign_in_wait':
    'This persona signed in twice in the last 30 seconds. Try again in {{seconds}} seconds.',
  'errors.range_not_satisfiable': 'That part of the file does not exist.',
  'errors.rate_limited': 'Too many requests. Please wait a moment and try again.',
  // Entitlements (WP-009)
  'errors.read_only_mode':
    'Your organisation is in read-only mode. You can view and export data, but changes are paused until the licence is renewed.',
  'errors.realtime_channel_denied':
    'You can no longer follow this live. Reload the page to see the latest data.',
  'errors.realtime_not_configured':
    'Live updates are not set up on this server. Reload the page to see the latest data.',
  'errors.reauth_failed': 'That did not confirm it was you. Nothing was changed.',
  'errors.reauth_required': 'Confirm it is you to continue: sign in again, then try once more.',
  'errors.reauth_unavailable':
    'Your organisation signs you in through a provider that cannot confirm it again on request. Ask an administrator.',
  'errors.receive_by_approver':
    'You approved this purchase order, so someone else must receive it.',
  'errors.receiving_unavailable':
    "Software can't be received into licences right now. Try again later or ask an administrator.",
  'errors.recipient_deferred': "The recipient's mail server asked to try later.",
  'errors.recipient_refused': 'The mail server refused the recipient.',
  'errors.record_closed': 'Closed and cancelled records cannot be changed.',
  'errors.record_not_editable': 'You need to be able to edit the record to do this.',
  'errors.record_not_found': 'That record was not found, or you cannot see it.',
  'errors.reference_copied': 'Reference copied',
  'errors.reference_is': 'Reference: {{reference}}',
  'errors.release_not_failed':
    "Follow-ups are offered once the release's deployment has failed or been rolled back.",
  'errors.reminded_recently':
    'The approvers were reminded less than {{minutes}} minutes ago. Try again later.',
  'errors.reminder_not_found': 'This reminder is no longer there.',
  'errors.repeat_hit_not_found': 'This set of repeated incidents no longer exists.',
  'errors.repeat_rule_not_found': 'This repeat incident rule no longer exists.',
  'errors.reply_template_not_found': 'This reply template no longer exists.',
  'errors.report_deleted': 'This report has been deleted.',
  'errors.report_entity_not_found': 'There is nothing of this kind to report on.',
  'errors.report_export_not_found': 'This export does not exist or is not yours.',
  'errors.report_export_not_ready':
    'This file is not ready, or its link has expired. Export the report again.',
  'errors.report_not_allowed': 'You do not have permission to run reports on these records.',
  'errors.report_not_editable':
    'Only the owner, or someone who manages shared folders, can change this report. Copy it to make your own.',
  'errors.report_not_found': 'This report does not exist or is not shared with you.',
  'errors.report_queue_full':
    'Your organisation is running many reports right now. Please try again in a few seconds.',
  // Reports (WP-035)
  'errors.report_schedule_not_found': 'This schedule does not exist or is not yours.',
  'errors.report_timeout':
    'The report took longer than {{seconds}} seconds and was stopped. Narrow the date range or the filters and try again.',
  'errors.request_in_fulfilment':
    "This request is already being fulfilled, so this change can't be made. Fulfilment follows the approved request.",
  'errors.request_not_awaiting_answers': 'This request is no longer waiting for answers.',
  'errors.request_too_slow':
    'This took too long to finish, so it was stopped. Try a narrower search or filter, or try again later.',
  'errors.requester_action_closed':
    "You can no longer change this: it's already resolved, closed or cancelled.",
  'errors.requester_cancel_not_possible':
    "This can't be cancelled at this stage. Reply to tell the team.",
  'errors.requester_cancel_off':
    "Your organisation doesn't let requesters cancel here. Reply to ask the team instead.",
  'errors.required': 'This field is required.',
  'errors.resource_access_limit_reached':
    'Your organisation already has {{limit}} record access rules, the most allowed. Remove one first.',
  'errors.resource_access_rule_not_found': 'This record access rule no longer exists.',
  'errors.restart_at_end': 'Choose a step to run from, not an end.',
  'errors.role_in_use':
    'This role is still assigned to users. Choose a role to move them to first.',
  'errors.role_not_found': 'This role was not found.',
  'errors.rule_not_found': 'This rule no longer exists.',
  'errors.rule_refused': '{{message}}',
  'errors.sample_too_large': 'Use at most {{max}} sample values.',
  'errors.saved_search_limit': 'You have reached the limit of saved searches. Delete one first.',
  'errors.saved_search_not_found': 'This saved search does not exist.',
  'errors.saved_view_not_found': 'This saved view no longer exists, or it is not yours.',
  'errors.scale_value_not_found': 'That value does not exist.',
  'errors.server_busy': 'The mail server was busy.',
  'errors.service_account_owner_invalid': 'Choose an active technician as the owner.',
  'errors.service_category_in_use':
    'This category still holds items or categories. Move or delete them first.',
  'errors.service_category_not_found': 'This category does not exist.',
  'errors.service_identity_managed':
    'This is a connector’s own identity. Change it from Admin › Integrations.',
  'errors.service_identity_role_not_allowed':
    'A workflow or connector cannot hold this role: it would let it change who may do what.',
  'errors.service_identity_roles_elsewhere':
    'A workflow’s or connector’s own identity gets its roles from its own settings, not here.',
  'errors.service_unavailable': 'The service is temporarily unavailable. Please try again shortly.',
  'errors.session_expired': 'Your session has ended. Please sign in again.',
  'errors.session_key_still_in_use':
    'This server cannot start: a sign-in key it no longer lists is still needed. List the key again.',
  'errors.session_not_found': 'That session has already ended or isn’t one of yours.',
  'errors.siem_destination_name_taken': 'Another destination already has this name.',
  'errors.siem_destination_not_found': 'This destination no longer exists.',
  'errors.siem_destinations_limit': 'At most {{max}} destinations.',
  'errors.siem_rotation_open': 'A rotation is already under way: retire the old secret first.',
  'errors.sign_in_blocked':
    'An administrator has blocked your account here. Ask them if you think this is wrong.',
  'errors.sign_in_not_allowed': 'Sign-in is turned off for your account. Ask your administrator.',
  'errors.sign_in_unavailable':
    'Sign-in is temporarily unavailable. If you’re already signed in, you can keep working.',
  'errors.sign_in_unknown_person':
    'Your organisation has not added you to SupportX yet. Contact your service desk to get access.',
  'errors.site_not_found': 'The site was not found.',
  'errors.skip_without_next':
    'This step has no single next step to move on to, so it cannot be skipped; retry it or run the workflow again from a chosen step.',
  'errors.sla_fallback_required':
    'The default policy cannot be deleted: it applies when no other policy does.',
  'errors.sla_policy_not_found': 'This SLA policy does not exist or was deleted.',
  'errors.sla_reapply_job_not_found': 'That re-apply job does not exist or has been removed.',
  'errors.sla_record_type_not_found': 'Service targets are not available for this kind of record.',
  'errors.sla_target_done':
    'This SLA target is already met or stopped, so its due date can no longer change.',
  'errors.sla_target_not_found': 'This incident has no such SLA target.',
  'errors.sla_test_record_not_found': 'This record does not exist or is not available to you.',
  'errors.software_allocation_exists': 'This licence is already allocated here.',
  'errors.software_allocation_not_found': 'This allocation was not found.',
  'errors.software_category_exists': 'Another category already has this name.',
  'errors.software_category_in_use_one': '1 software title uses this category. Move it first.',
  'errors.software_category_in_use_other':
    '{{count}} software titles use this category. Move them first.',
  'errors.software_category_not_found': 'This category was not found.',
  'errors.software_installation_exists': 'This software is already installed on this asset.',
  'errors.software_installation_not_found': 'This installation was not found.',
  'errors.software_licence_allocated_one': '1 seat of this licence is allocated. Release it first.',
  'errors.software_licence_allocated_other':
    '{{count}} seats of this licence are allocated. Release them first.',
  'errors.software_licence_full':
    'All {{allowed}} seats of this licence are in use. Release one or buy more.',
  'errors.software_licence_keys_unreadable':
    'These licence keys cannot be read right now. Try again later or contact your administrator.',
  'errors.software_licence_not_found': 'This licence was not found.',
  'errors.software_licence_right_in_use':
    'This right is still used by an allocated seat. Release that seat first.',
  'errors.software_licence_type_built_in':
    'A built-in licence type can only change its options, and cannot be removed.',
  'errors.software_licence_type_exists': 'Another licence type already has this name.',
  'errors.software_licence_type_in_use_one': '1 licence uses this type. Change it first.',
  'errors.software_licence_type_in_use_other':
    '{{count}} licences use this type. Change them first.',
  'errors.software_licence_type_not_found': 'This licence type was not found.',
  'errors.software_licence_upgraded_one': '1 upgrade licence names this licence. Remove it first.',
  'errors.software_licence_upgraded_other':
    '{{count}} upgrade licences name this licence. Remove them first.',
  'errors.software_manufacturer_exists': 'Another manufacturer already has this name.',
  'errors.software_manufacturer_not_found': 'This manufacturer was not found.',
  'errors.software_merge_same': 'A manufacturer cannot be merged into itself.',
  'errors.software_merge_title_clash':
    'Both manufacturers have a title with the same name and version. Rename one first.',
  'errors.software_title_exists':
    'A software title with this name and version already exists for this manufacturer.',
  'errors.software_title_not_a_suite': 'This title is not a suite.',
  'errors.software_title_not_found': 'This software title was not found.',
  'errors.software_type_built_in': 'A built-in type cannot be removed.',
  'errors.software_type_exists': 'Another type already has this name.',
  'errors.software_type_in_use_one': '1 software title has this type. Change it first.',
  'errors.software_type_in_use_other':
    '{{count}} software titles have this type. Change them first.',
  'errors.software_type_not_found': 'This software type was not found.',
  'errors.special_hours_not_found': 'These special hours do not exist or were removed.',
  'errors.sso_not_tested': 'Test the set-up with a sign-in before switching it on.',
  'errors.sso_provider_limit': 'You can have at most {{max}} single sign-on set-ups.',
  'errors.sso_provider_missing':
    'This set-up is missing in the sign-in service. Remove it and add it again.',
  'errors.sso_provider_not_found': 'This single sign-on set-up was not found.',
  'errors.sso_provider_not_this_tenant':
    "You signed in through a provider that belongs to another organisation. Sign in through your own organisation's sign-in page.",
  'errors.sso_provider_refused':
    'The sign-in service refused these settings. Check them and try again.',
  'errors.sso_required':
    "Your organisation requires single sign-on. Sign in with your organisation's account instead of a password.",
  'errors.sso_required_needs_break_glass':
    'Name at least one emergency (break-glass) administrator with two-step sign-in before requiring single sign-on.',
  'errors.sso_secret_not_kept':
    "The sign-in service lost this set-up's client secret. Nothing was saved; enter the client secret again and save.",
  'errors.sso_switch_off_first':
    'Switch the set-up off before changing how it connects, so nobody is locked out.',
  'errors.sso_switched_off': 'Switch the set-up on, or change it, before testing it.',
  'errors.sso_test_not_found': 'This test has ended. Start a new one.',
  'errors.stage_move_not_allowed':
    'This move is not allowed from the current status. Reload to see the latest.',
  'errors.stage_move_refused':
    'Something must be done before this move. See the reasons on the record.',
  'errors.stage_not_found': 'This stage does not exist.',
  'errors.stage_path_disabled': 'That path is switched off for new records.',
  'errors.stage_status_system_only': 'Only an approval decision sets this status.',
  'errors.standard_change_locked':
    'A standard change keeps its plan as approved. Changing it makes this a normal change, which needs normal approval.',
  'errors.status_not_found': 'That status no longer exists.',
  'errors.storage_not_configured': 'File storage is not set up for this installation.',
  'errors.storage_quota_exceeded':
    "Your organisation's file storage is full ({{used_gb}} of {{limit_gb}} GB).",
  'errors.storage_unavailable':
    'File storage cannot be reached. Try again later or contact your administrator.',
  'errors.support_grant_inactive':
    "This support access has ended or hasn't started. Ask the organisation's administrator.",
  'errors.support_grant_not_found': 'That support access was not found.',
  'errors.support_grant_not_open': "This support access has already ended, so it can't be changed.",
  'errors.support_link_invalid':
    "This link can't be used. It may have been used already, have expired, or the access may have ended. Ask the organisation's administrator to send a new one.",
  'errors.support_link_not_resendable':
    "A new link can only be sent before the engineer's first sign-in, for access confirmed by e-mail.",
  'errors.support_sign_in_brokered':
    "An Extravis support account signs in with its own password and second step, never through your organisation's sign-in provider.",
  'errors.survey_already_answered': 'This survey has already been answered. Thank you.',
  'errors.survey_anonymity_locked':
    'This survey promised its respondents anonymity, so it stays anonymous.',
  'errors.survey_definition_conflict':
    'Another enabled survey already serves this record type. Disable it first.',
  'errors.survey_definition_not_found': 'This survey does not exist or you cannot see it.',
  'errors.survey_draft_exists':
    'This survey already has a draft open. Continue editing that draft.',
  'errors.survey_expired': 'This survey has closed.',
  'errors.survey_invite_not_found':
    'This survey link does not work. It may have been answered already.',
  'errors.survey_no_draft': 'This survey has no open draft. Open one to make changes.',
  'errors.survey_not_published': 'Publish this survey before enabling it.',
  'errors.survey_retired': 'This survey is retired and can no longer change.',
  'errors.survey_test_mail_off': 'Outgoing mail is not set up, so a test cannot be sent.',
  'errors.survey_test_no_address': 'Your account has no email address to send the test to.',
  'errors.survey_test_not_published': 'Publish this survey before sending a test.',
  'errors.survey_version_not_found': 'This version of the survey does not exist.',
  'errors.survivor_is_a_child':
    '{{display_id}} is a child of another incident, so it cannot take children.',
  'errors.system_calendar_required':
    'Every organisation keeps this calendar, so it cannot be deleted.',
  'errors.system_role_immutable': 'Built-in roles cannot be changed or deleted.',
  'errors.system_role_not_deletable':
    "Built-in roles can't be deleted. Copy the role to make your own version.",
  'errors.task_blocked': 'This task waits for {{task}} to be done first.',
  'errors.task_template_not_found':
    'This task template is no longer there or is no longer offered.',
  'errors.technician_limit_reached':
    'All technician seats in your organisation’s plan are in use. Ask your administrator to free a seat or add more.',
  'errors.technicians_only': 'Only technicians can see other users.',
  'errors.template_not_found': 'That template no longer exists.',
  'errors.templates_not_found':
    'Some of the templates are not templates of this record type here ({{count}}).',
  'errors.tenant_admin_is_technician':
    'A tenant administrator stays a technician. Remove the administrator role first.',
  'errors.tenant_has_an_admin': 'This organisation already has an administrator.',
  'errors.tenant_not_found': 'Your organisation could not be found.',
  'errors.tenant_not_provisioned':
    'Your organisation is not set up in SupportX yet. Please contact your administrator.',
  'errors.tenant_suspended': 'Your organisation’s access is suspended.',
  'errors.test_answer_one_of': 'Answer one thing at a time: a step, a change or the clock.',
  'errors.timer_not_running': 'You have no timer running on this record.',
  'errors.timer_record_done':
    'This record is resolved or closed. Log the time as a worklog instead.',
  'errors.timer_running': 'Your timer is already running on this record.',
  'errors.too_many_favourites': 'You can star up to {{max}} reports.',
  'errors.too_many_files': 'Too many files at once: at most {{max}}.',
  'errors.too_many_keywords': 'Use at most 30 keywords.',
  'errors.too_many_moves': 'A life cycle can have at most {{max}} moves.',
  'errors.too_many_reminders':
    'The approvers of this request have already been reminded {{max}} times.',
  'errors.too_many_rules': 'At most {{max}} rules per record type.',
  'errors.topic_name_too_long': 'A topic name is longer than 120 characters.',
  'errors.topic_path_empty_part': 'The topic path has an empty part between slashes.',
  'errors.topic_too_deep': 'Topics can be at most 6 levels deep.',
  'errors.transition_condition_not_met':
    'This status change is not available to you on this record now.',
  'errors.transition_not_allowed': 'This status change is not available to you on this record.',
  'errors.transition_not_found': 'That status change is not part of the life cycle.',
  'errors.trusted_certificate_not_found': 'That certificate is no longer in the list.',
  'errors.trusted_certificates_installation_admin_only':
    "Only this installation's admins can manage its trusted certificates.",
  'errors.trusted_certificates_operator_only':
    "This installation's trusted certificates are managed by its operator on the server.",
  'errors.unauthenticated': 'Please sign in to continue.',
  'errors.unknown_article_type': 'This article type does not exist or is retired.',
  'errors.unknown_record_type': 'Automation is not available for this kind of record.',
  'errors.unsupported_media_type': 'This file or content type is not supported.',
  'errors.user_disabled': 'Your account has been disabled. Please contact your administrator.',
  'errors.user_email_conflict':
    'Another account in your organisation already uses this email address.',
  'errors.user_not_found': 'The user was not found.',
  'errors.validation_failed': 'Some fields need your attention.',
  'errors.value_too_long': 'This value is too long.',
  'errors.vendor_in_use': 'Records still name this vendor ({{used}}). Make it inactive instead.',
  'errors.vendor_not_found': 'This vendor no longer exists.',
  'errors.vendor_support_drafts_only':
    'An Extravis support account saves workflow drafts only. A tenant admin publishes, switches on, deletes and runs them.',
  'errors.vendor_support_grants_open':
    'End the open support access first, then turn vendor support off.',
  'errors.vendor_support_no_ai': "An Extravis support account can't use AI features.",
  'errors.vendor_support_roles_from_grant':
    'An Extravis support account gets its access from its grant only, never from a role or a group.',
  'errors.vendor_support_tenant_admin_only':
    "Only the organisation's administrators can manage vendor support access.",
  'errors.vendor_support_type_fixed': "An Extravis support account's type can't be changed.",
  'errors.version_conflict':
    'Someone else saved this item after you opened it. Reload to see their changes.',
  'errors.view_share_not_allowed': "You can't share this view with that audience.",
  'errors.window_not_found': 'This window does not exist, or it was removed.',
  'errors.withdraw_not_allowed': 'Only the requester can withdraw this request.',
  'errors.withdraw_not_pending': 'Only a request awaiting approval can be withdrawn.',
  'errors.work_item_asset_not_found': 'This asset is no longer linked to the record.',
  'errors.work_item_ci_not_found': 'This configuration item is no longer linked to the record.',
  'errors.work_item_link_not_found': 'This link no longer exists.',
  'errors.work_item_not_found': 'This record does not exist or you cannot see it.',
  'errors.work_item_task_not_found': 'This task no longer exists.',
  'errors.work_item_type_not_found': 'There is no such kind of record.',
  'errors.work_item_view_not_found':
    'This saved view no longer exists, or it is not shared with you.',
  'errors.work_item_worklog_not_found': 'This worklog no longer exists.',
  'errors.workflow_already_running': 'This workflow is already running on this record.',
  'errors.workflow_disabled': 'This workflow is switched off, so it cannot start.',
  'errors.workflow_file_other_tenant':
    'This file comes from another organisation, so the people, groups and templates it names are not yours. Import it where it was exported.',
  'errors.workflow_file_too_large': 'This file is too large (the limit is {{max}} bytes).',
  'errors.workflow_has_problems': 'Fix the workflow’s problems before publishing it.',
  'errors.workflow_has_running_instances':
    'This workflow still has live runs ({{count}}). Disable it instead, or stop them first.',
  'errors.workflow_instance_changed':
    'This workflow changed since you opened it. Reload and try again.',
  'errors.workflow_instance_not_found': 'This workflow run was not found.',
  'errors.workflow_job_not_found': 'This job was not found.',
  'errors.workflow_move_without_action':
    'This workflow step moves the record but names no status move. Choose one in the workflow.',
  'errors.workflow_name_taken': 'A workflow with this name already exists for this record type.',
  'errors.workflow_not_found': 'The workflow was not found.',
  'errors.workflow_not_published': 'Publish the workflow first.',
  'errors.workflow_test_run_changed':
    'This test run moved on since you opened it. Reload and try again.',
  'errors.workflow_test_run_not_found': 'This test run was not found.',
  'errors.workflow_unreadable':
    'This draft cannot be read as a workflow yet. Fix its problems first.',
  'errors.workflow_version_not_found': 'That version of the workflow was not found.',
  'errors.workflow_wrong_record_type': 'This workflow is for another kind of record.',
  'errors.worklog_record_closed': "Time can't be logged or changed on a closed record here.",
  'errors.would_lose_access':
    'After this change you will no longer see {{display_id}}. Confirm to hand it over.',
} as const;

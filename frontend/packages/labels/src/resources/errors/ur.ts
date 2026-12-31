import type { LabelResource } from '../en';

// errors labels (see ../README.md).
export const ur: LabelResource = {
  'checklist_import_failure.not_text': 'فائل UTF-8 متن (CSV) فائل نہیں ہے۔',
  'checklist_import_failure.too_large': 'فائل 5 MB سے بڑی ہے۔',
  'checklist_import_failure.too_many_columns': 'ایک قطار میں 40 سے زیادہ کالم ہیں۔',
  'checklist_import_failure.too_many_rows': 'فائل میں 5,000 سے زیادہ قطاریں ہیں۔',
  'checklist_import_reason.empty': 'خالی قطار',
  'checklist_import_reason.too_many_items': 'چیک لسٹ کی آئٹم حد سے زیادہ',
  'checklist_import_reason.value_too_long': '500 حروف سے لمبی',
  'errors.action_link_expired':
    'اس لنک کی میعاد ختم ہو گئی ہے۔ اس کے بجائے درخواست ایپ میں کھولیں۔',
  'errors.action_link_not_found': 'یہ لنک درست نہیں۔',
  'errors.action_link_revoked': 'اب اس کی ضرورت نہیں: درخواست کا فیصلہ ہو چکا یا واپس لے لی گئی۔',
  'errors.action_link_sign_in_required': 'اس درخواست کو منظور یا مسترد کرنے کے لیے سائن ان کریں۔',
  'errors.action_link_stale': 'یہ لنک بھیجے جانے کے بعد درخواست بدل گئی۔ اسے ایپ میں کھولیں۔',
  'errors.action_link_used': 'یہ لنک پہلے ہی استعمال ہو چکا ہے۔',
  'errors.admin_email_in_use': 'یہ ای میل پتہ پہلے سے کسی دوسرے اکاؤنٹ کا ہے۔',
  'errors.admin_inactive': 'یہ شخص غیر فعال ہے۔ پہلے اسے دوبارہ فعال کریں۔',
  'errors.admin_not_a_technician': 'منتظم کا ٹیکنیشن ہونا ضروری ہے۔',
  'errors.ai_call_not_found': 'یہ AI جواب موجود نہیں یا آپ کا نہیں۔',
  'errors.ai_feature_off': 'یہ AI خصوصیت آپ کے ادارے کے لیے بند ہے۔',
  'errors.ai_mask_pattern_name_taken': 'اس نام کا ایک اور پیٹرن پہلے سے موجود ہے۔',
  'errors.ai_mask_patterns_too_many': 'آپ زیادہ سے زیادہ {{max}} چھپانے کے پیٹرن رکھ سکتے ہیں۔',
  'errors.ai_not_configured':
    'اس سرور پر اے آئی ترتیب نہیں دیا گیا۔ اپنے منتظم سے کوئی ماڈل جوڑنے کو کہیں۔',
  'errors.ai_output_unsafe':
    'AI کا جواب روک دیا گیا: یہ نقصان دہ مواد کی جانچ میں کامیاب نہیں ہوا۔ دوبارہ کوشش کریں یا خود لکھیں۔',
  'errors.ai_record_not_visible': 'آپ یہ ریکارڈ نہیں دیکھ سکتے، اس لیے AI اس پر کام نہیں کر سکتا۔',
  'errors.ai_summary_nothing': 'ابھی خلاصہ کرنے کو کچھ نہیں: نہ تفصیل، نہ جوابات، نہ نوٹس۔',
  'errors.ai_unavailable': 'AI ماڈل جواب نہیں دے رہا۔ تھوڑی دیر بعد دوبارہ کوشش کریں۔',
  'errors.ai_writing_instruction_required': 'بتائیں کہ متن میں کیا کہنا ہے۔',
  'errors.ai_writing_language_required': 'وہ زبان منتخب کریں جس میں ترجمہ کرنا ہے۔',
  'errors.ai_writing_text_required': 'پہلے کچھ متن لکھیں، پھر اس میں مدد مانگیں۔',
  'errors.alias_not_found': 'اس نمبر کا کوئی ریکارڈ نہیں جو آپ کھول سکیں۔',
  'errors.already_known_error': '{{display_id}} پہلے ہی معلوم خرابی ہے۔',
  'errors.already_major': '{{display_id}} پہلے ہی بڑا واقعہ ہے۔',
  'errors.already_on_version': 'یہ رن پہلے ہی اسی ورژن پر ہے۔',
  'errors.already_taken': '{{taken_by}} نے ابھی اسے لے لیا ہے۔ دیکھنے کے لیے دوبارہ لوڈ کریں۔',
  'errors.already_yours': 'یہ پہلے ہی آپ کو تفویض ہے۔',
  'errors.announcement_not_found': 'یہ اعلان موجود نہیں یا آپ کے لیے دستیاب نہیں۔',
  'errors.api_key_allowlist_invalid':
    'زیادہ سے زیادہ 20 درست پتے یا نیٹ ورک درج کریں، جیسے 10.0.0.0/8۔',
  'errors.api_key_expired': 'اس API کلید کی میعاد ختم ہو گئی ہے۔',
  'errors.api_key_expiry_past': 'میعاد ختم ہونے کی تاریخ مستقبل میں ہونی چاہیے۔',
  'errors.api_key_expiry_required':
    'میعاد ختم ہونے کی تاریخ منتخب کریں: آپ کا ادارہ کبھی ختم نہ ہونے والی کلیدوں کی اجازت نہیں دیتا۔',
  'errors.api_key_expiry_too_far': 'کلید زیادہ سے زیادہ ایک سال چل سکتی ہے۔',
  'errors.api_key_invalid': 'یہ API کلید درست نہیں ہے۔',
  'errors.api_key_ip_refused': 'یہ API کلید اس پتے سے استعمال نہیں ہو سکتی۔',
  'errors.api_key_name_invalid': 'زیادہ سے زیادہ 100 حروف کا نام درج کریں۔',
  'errors.api_key_not_allowed': 'یہاں API کلیدیں استعمال نہیں ہو سکتیں: براؤزر سے سائن اِن کریں۔',
  'errors.api_key_not_found': 'یہ API کلید موجود نہیں یا آپ کی نہیں ہے۔',
  'errors.api_key_owner_inactive': 'اس API کلید کا مالک اب فعال نہیں ہے۔',
  'errors.api_key_owner_managed':
    'یہ کلید کسی کنیکٹر، ورک فلو یا امپورٹ سورس کی شناخت کی ہے، جو API کلیدیں نہیں رکھ سکتی۔ اس کی بجائے سروس اکاؤنٹ کے لیے کلید بنائیں۔',
  'errors.api_key_owner_not_service': 'کسی اور کی کلید صرف سروس شناخت کی ہو سکتی ہے۔',
  'errors.api_key_revoked': 'یہ API کلید منسوخ کر دی گئی ہے۔',
  'errors.api_key_scope_unknown': 'پیش کردہ دائروں میں سے کم از کم ایک منتخب کریں۔',
  'errors.api_key_vendor_support': 'Extravis سپورٹ اکاؤنٹ API کیز نہیں رکھ سکتا۔',
  'errors.api_keys_people_off': 'آپ کا ادارہ لوگوں کو اپنی API کلیدیں بنانے کی اجازت نہیں دیتا۔',
  'errors.api_keys_unavailable': 'اس تنصیب پر API کلیدیں ترتیب نہیں دی گئیں۔',
  'errors.api_scope_missing': 'اس API کلید کے پاس دائرہ {{scope}} نہیں ہے۔',
  'errors.approval_changed': 'یہ منظوری اس دوران بدل گئی۔ اسے دوبارہ کھولیں۔',
  'errors.approval_closed': 'اس منظوری کا فیصلہ ہو چکا ہے یا اب ضرورت نہیں۔',
  'errors.approval_delegation_not_found': 'یہ تفویض اب موجود نہیں۔',
  'errors.approval_expired': 'اس منظوری کی میعاد فیصلے سے پہلے ختم ہو گئی۔',
  'errors.approval_limit_not_found': 'منظوری کی یہ حد اب موجود نہیں۔',
  'errors.approval_limit_overlap': 'یہ {{currency}} کی ایک اور منظوری کی حد سے ٹکراتی ہے۔',
  'errors.approval_limits_no_band':
    'اس آرڈر کا کل {{currency}} کی منظوری کی حدوں سے باہر ہے۔ منتظم سے شامل کرنے کو کہیں۔',
  'errors.approval_limits_no_currency':
    '{{currency}} آرڈرز کے لیے منظوری کی حدیں مقرر نہیں۔ منتظم سے شامل کرنے کو کہیں۔',
  'errors.approval_limits_stage_empty':
    'منظوری کے مرحلے {{stage}} میں کوئی منظور کرنے والا نہیں۔ منتظم سے حدیں درست کرنے کو کہیں۔',
  'errors.approval_not_found': 'یہ منظوری نہیں ملی۔',
  'errors.approval_not_running':
    '{{display_id}} پر کوئی منظوری زیرِ انتظار نہیں، اس لیے منظور کنندگان اب نہیں بدلے جا سکتے۔',
  'errors.approval_one_by_one':
    'اس کا فیصلہ الگ سے، اس کی رقم دیکھ کر ہوتا ہے: منظور کرنے کے لیے اسے کھولیں۔',
  'errors.approval_own_request': 'آپ اپنی درخواست اپنے گروپ کے ذریعے منظور نہیں کر سکتے۔',
  'errors.approval_own_side':
    'یہ آپ نے درج کیا ہے یا آپ درج کرنے والے کی جانب سے فیصلہ کر رہے ہیں، اس لیے آپ اسے منظور نہیں کر سکتے۔',
  'errors.approval_pending': '{{display_id}} پہلے ہی منظوری کا منتظر ہے۔',
  'errors.approval_segregation': 'آپ اپنی درخواست خود منظور نہیں کر سکتے۔',
  'errors.approvals_unavailable': 'ابھی منظوری کی درخواست نہیں کی جا سکتی۔ بعد میں کوشش کریں۔',
  'errors.archive_busy': 'آپ کے دو ڈاؤن لوڈ پہلے سے چل رہے ہیں۔ ایک منٹ بعد دوبارہ کوشش کریں۔',
  'errors.archive_too_large': 'ان فائلوں کا حجم {{max_mb}} MB سے زیادہ ہے۔ کم فائلیں منتخب کریں۔',
  'errors.archive_too_many_files':
    'آپ ایک وقت میں زیادہ سے زیادہ {{max}} فائلیں ڈاؤن لوڈ کر سکتے ہیں۔',
  'errors.asset_acknowledgement_answered': 'آپ اس کا جواب پہلے ہی دے چکے ہیں۔',
  'errors.asset_acknowledgement_not_found': 'یہ تصدیق آپ کی نہیں، یا اب موجود نہیں۔',
  'errors.asset_already_disposed': 'اس اثاثے کا تلفی ریکارڈ پہلے سے موجود ہے۔',
  'errors.asset_assigned_elsewhere':
    'یہ اثاثہ کسی اور کو دیا گیا ہے۔ حوالے کرنے سے پہلے اسے فارغ کریں۔',
  'errors.asset_audit_closed': 'یہ آڈٹ بند ہے اور اب بدلا نہیں جا سکتا۔',
  'errors.asset_audit_item_not_found': 'یہ آئٹم اس آڈٹ کا حصہ نہیں۔',
  'errors.asset_audit_not_auditor': 'صرف اس آڈٹ کے نامزد آڈیٹر اس کے آئٹم نشان زد کر سکتے ہیں۔',
  'errors.asset_audit_not_draft': 'یہ آڈٹ پہلے ہی شروع ہو چکا ہے۔',
  'errors.asset_audit_not_found': 'یہ آڈٹ موجود نہیں، یا آپ اسے نہیں دیکھ سکتے۔',
  'errors.asset_audit_not_running': 'یہ آڈٹ جاری نہیں: پہلے اسے شروع کریں۔',
  'errors.asset_audit_scope_frozen':
    'آڈٹ شروع ہونے کے بعد دائرہ مقرر ہو جاتا ہے: صرف نام، تفصیل، اختتامی تاریخ اور آڈیٹر بدلے جا سکتے ہیں۔',
  'errors.asset_audit_too_large': 'اس دائرے میں {{max}} سے زیادہ اثاثے ہیں: اسے محدود کریں۔',
  'errors.asset_batch_not_found': 'یہ بیچ اس سائٹ پر نہیں ہے۔',
  'errors.asset_book_for_yourself': 'پورٹل میں آپ صرف اپنے لیے بُک کر سکتے ہیں۔',
  'errors.asset_booked': '{{asset}} اس وقت کے کچھ حصے کے لیے بُک ہے۔',
  'errors.asset_booking_not_found': 'یہ بکنگ اب موجود نہیں۔',
  'errors.asset_booking_not_open': 'یہ بکنگ پہلے ہی حوالے یا منسوخ ہو چکی ہے۔',
  'errors.asset_booking_taken':
    'یہ وقت پہلے سے لیا جا چکا ہے۔ اگلا خالی دن {{next_free}} سے شروع ہوتا ہے۔',
  'errors.asset_bulk_empty': 'کم از کم ایک اثاثہ منتخب کریں۔',
  'errors.asset_bulk_job_not_found': 'یہ اجتماعی تبدیلی نہیں ملی۔',
  'errors.asset_bulk_too_many': 'ایک بار میں زیادہ سے زیادہ {{max}} اثاثے منتخب کریں۔',
  'errors.asset_consumable_batch_tracking_fixed':
    'بیچ ٹریکنگ قابلِ صرف شے شامل کرتے وقت طے ہوتی ہے اور بعد میں نہیں بدلتی۔ اس کے بجائے پروڈکٹ کو نئی شے کے طور پر شامل کریں۔',
  'errors.asset_consumable_exists': 'یہ پروڈکٹ پہلے سے قابلِ صرف شے کے طور پر رکھی ہے۔',
  'errors.asset_consumable_has_stock':
    'اسٹاک میں ابھی {{quantity}} باقی ہیں۔ پہلے انہیں جاری یا صفر تک درست کریں۔',
  'errors.asset_consumable_not_found': 'یہ قابلِ صرف شے اب موجود نہیں۔',
  'errors.asset_copy_limit': 'ایک بار میں 1 سے {{max}} تک نقول بنائیں۔',
  'errors.asset_cost_not_found': 'لاگت کی یہ سطر اب موجود نہیں۔',
  'errors.asset_disposal_approval_not_required':
    'یہ اثاثہ براہ راست تلف کیا جا سکتا ہے: اس کی تلفی کے لیے منظوری درکار نہیں۔',
  'errors.asset_disposal_component_wipe_required':
    'اس کا پرزہ {{asset}} ڈیٹا محفوظ کرتا ہے: دونوں کو ساتھ تلف کرنے سے پہلے درج کریں کہ اس کا ڈیٹا کیسے مٹایا گیا۔',
  'errors.asset_disposal_needs_approval':
    'اس اثاثے کو تلف کرنے سے پہلے تلفی کی منظور شدہ درخواست درکار ہے۔',
  'errors.asset_disposal_no_stages':
    'تلفی کی منظوری کے مراحل موجود نہیں۔ منتظم سے انہیں ترتیب دینے کو کہیں۔',
  'errors.asset_disposal_not_found': 'اس اثاثے کا کوئی تلفی ریکارڈ نہیں۔',
  'errors.asset_disposal_request_closed': 'تلفی کی یہ درخواست پہلے ہی بند ہو چکی ہے۔',
  'errors.asset_disposal_request_not_approved':
    'تلفی کی یہ درخواست منظور نہیں ہوئی، اس لیے اثاثہ ابھی تلف نہیں کیا جا سکتا۔',
  'errors.asset_disposal_request_not_found': 'اس اثاثے کی تلفی کی کوئی درخواست نہیں۔',
  'errors.asset_disposal_request_open': 'اس اثاثے کی تلفی کی ایک درخواست پہلے سے کھلی ہے۔',
  'errors.asset_disposal_too_many_approvers':
    'منظوری کا مرحلہ {{stage}} {{max}} سے زیادہ لوگوں پر مشتمل ہے۔ منتظم سے اسے محدود کرنے کو کہیں۔',
  'errors.asset_disposal_wipe_exists':
    'اس اثاثے کا ڈیٹا مٹانے کا ریکارڈ پہلے سے موجود ہے: نیا بنانے کے بجائے اسی میں تبدیلی کریں۔',
  'errors.asset_disposal_wipe_not_found': 'اس اثاثے کا ڈیٹا مٹانے کا کوئی ریکارڈ (اب) موجود نہیں۔',
  'errors.asset_disposal_wipe_required':
    'یہ آلہ ڈیٹا محفوظ کرتا ہے: اسے تلف کرنے سے پہلے درج کریں کہ اس کا ڈیٹا کیسے مٹایا گیا۔',
  'errors.asset_disposed_read_only':
    'یہ اثاثہ تلف ہو چکا ہے، اس لیے صرف پڑھا جا سکتا ہے۔ اسے بدلنے کے لیے تلف شدہ اثاثے بدلنے کی اجازت درکار ہے۔',
  'errors.asset_field_not_allowed':
    'اپنے ٹکٹ کے ذریعے آپ اس اثاثے کی صرف حالت، مقام، نوٹس اور لگے ہوئے پرزے بدل سکتے ہیں۔ باقی کسی چیز کے لیے اثاثہ مینیجر سے کہیں۔',
  'errors.asset_group_dynamic':
    'متحرک گروپ کے اراکین اس کے فلٹر سے آتے ہیں؛ اس کی بجائے فلٹر بدلیں۔',
  'errors.asset_group_name_taken': 'کسی اور گروپ کا یہی نام ہے۔',
  'errors.asset_group_not_found': 'یہ گروپ اب موجود نہیں۔',
  'errors.asset_handover_end_of_life':
    'یہ اثاثہ ریٹائر یا تلف ہو چکا ہے، اس لیے حوالے نہیں کیا جا سکتا۔',
  'errors.asset_has_components':
    'اس پر پرزے لگے ہیں ({{count}}): انہیں الگ کریں یا انہیں بھی تلف کریں۔',
  'errors.asset_import_cell_too_long': 'قطار {{detail}} کا ایک خانہ 5,000 حروف سے لمبا ہے۔',
  'errors.asset_import_exists': 'اس کلید والا ریکارڈ پہلے سے موجود ہے، اور درآمد صرف شامل کرتی ہے۔',
  'errors.asset_import_file_empty': 'فائل میں درآمد کے لیے کوئی قطار نہیں ہے۔',
  'errors.asset_import_file_not_readable': 'CSV فائل یا Excel ورک بُک ({{xlsx}}) استعمال کریں۔',
  'errors.asset_import_file_not_utf8': 'CSV فائل کو UTF-8 میں محفوظ کر کے دوبارہ کوشش کریں۔',
  'errors.asset_import_file_too_large': 'فائل {{max_mb}} MB سے بڑی ہے۔',
  'errors.asset_import_file_unsafe':
    'ورک بُک کھلنے پر اپنے سائز سے کہیں بڑی ہو جاتی ہے، اس لیے نہیں کھولی گئی۔',
  'errors.asset_import_mapping_columns':
    'فائل میں {{expected}} کالم ہیں، لیکن {{found}} ملائے گئے۔ فائل دوبارہ منتخب کریں۔',
  'errors.asset_import_mapping_duplicate':
    'کالم {{column}} ایسے فیلڈ سے ملایا گیا ہے جسے دوسرا کالم پہلے ہی بھرتا ہے۔',
  'errors.asset_import_mapping_invalid': 'کالموں کا ملان پڑھا نہیں جا سکا۔ کالم دوبارہ ملائیں۔',
  'errors.asset_import_mapping_required': 'ہر لازمی فیلڈ سے ایک کالم ملائیں۔',
  'errors.asset_import_mapping_unknown_field':
    'کالم {{column}} ایسے فیلڈ سے ملایا گیا ہے جسے یہ درآمد نہیں بھر سکتی۔',
  'errors.asset_import_match_invalid': 'اس قسم کی فائل کو اس طرح نہیں ملایا جا سکتا۔',
  'errors.asset_import_no_header': 'پہلی قطار میں کالموں کے نام ہونے چاہئیں۔',
  'errors.asset_import_no_match': 'کوئی ریکارڈ اس قطار سے نہیں ملتا، اور درآمد صرف اپ ڈیٹ کرتی ہے۔',
  'errors.asset_import_not_checked': 'صرف جانچی ہوئی فائل درآمد ہو سکتی ہے۔ اسے دوبارہ جانچیں۔',
  'errors.asset_import_not_found': 'یہ درآمد نہیں ملی۔',
  'errors.asset_import_too_many_columns': 'فائل میں 40 سے زیادہ کالم ہیں۔',
  'errors.asset_import_too_many_rows': '{{max_rows}} سے زیادہ قطاریں۔ فائل تقسیم کریں۔',
  'errors.asset_label_job_not_found': 'یہ لیبل موجود نہیں، یا کسی اور نے مانگے تھے۔',
  'errors.asset_label_job_not_ready': 'لیبل ڈاؤن لوڈ کے لیے تیار نہیں۔',
  'errors.asset_label_print_not_found': 'یہ پرنٹ اب لیبل کی تاریخ میں نہیں۔',
  'errors.asset_labels_failed': 'لیبل نہیں بن سکے۔ دوبارہ کوشش کریں۔',
  'errors.asset_labels_too_large': 'لیبلوں سے بہت بڑی فائل بنے گی: ایک بار میں کم پرنٹ کریں۔',
  'errors.asset_life_cycle_in_use':
    'پروڈکٹ اقسام ابھی یہ لائف سائیکل استعمال کرتی ہیں ({{used}})۔ پہلے انہیں کسی اور پر منتقل کریں۔',
  'errors.asset_life_cycle_not_found': 'یہ لائف سائیکل موجود نہیں۔',
  'errors.asset_life_cycle_protected':
    'طے شدہ لائف سائیکل حذف نہیں ہو سکتا۔ پہلے کسی اور کو طے شدہ بنائیں۔',
  'errors.asset_limit_reached':
    'آپ کی تنظیم کے پلان میں آئی ٹی اثاثوں کی تمام جگہیں استعمال میں ہیں۔ کوئی اثاثہ تلف کریں یا اپنے منتظم سے مزید شامل کرنے کو کہیں۔',
  'errors.asset_link_exists': 'یہ دونوں اثاثے پہلے ہی اس طرح جڑے ہوئے ہیں۔',
  'errors.asset_link_not_found': 'یہ ربط اب موجود نہیں۔',
  'errors.asset_loan_not_found': 'یہ ادھار بند ہو چکا ہے یا اب موجود نہیں۔',
  'errors.asset_merge_booking_clash':
    '{{asset}} پہلے ہی {{starts_at}} سے {{ends_at}} تک بک ہے، اسی وقت جب ایک ادھار یا بکنگ اس پر منتقل ہوگی۔ ضم کرنے سے پہلے وہ بکنگ بدلیں۔',
  'errors.asset_merge_both_on_loan':
    '{{asset}} اور {{merged}} دونوں ادھار پر ہیں۔ ضم کرنے سے پہلے ان میں سے ایک واپس لیں۔',
  'errors.asset_merge_loan_clash':
    '{{asset}} ادھار {{loan}} پر {{ends_at}} تک ہے، اسی وقت جب ایک بکنگ اس پر منتقل ہوگی۔ ضم کرنے سے پہلے وہ بکنگ بدلیں یا اثاثہ واپس لیں۔',
  'errors.asset_merge_nested': 'ان میں سے ایک اثاثہ دوسرے میں لگا ہے۔ پہلے اسے نکالیں۔',
  'errors.asset_merge_same': 'دو مختلف اثاثے منتخب کریں۔',
  'errors.asset_merge_site_not_managed':
    'آپ دونوں سائٹس کے اثاثوں کا انتظام نہیں کرتے، اس لیے یہ ضم نہیں ہو سکتے۔',
  'errors.asset_merge_survivor_held':
    '{{asset}} پہلے ہی کسی اور کے پاس ہے۔ پہلے اسے ان سے واپس لیں، یا دوسرا اثاثہ رکھیں۔',
  'errors.asset_merged': 'یہ اثاثہ کسی دوسرے میں ضم ہو چکا ہے۔',
  'errors.asset_move_not_allowed': 'یہ اثاثہ اپنی موجودہ حالت سے اس حالت میں نہیں جا سکتا۔',
  'errors.asset_move_not_allowed_through_ticket':
    'اثاثے کو ریٹائر یا تلف کرنا ٹکٹ کے ذریعے نہیں ہوتا۔ اثاثہ مینیجر سے کہیں۔',
  'errors.asset_no_default_state':
    'اثاثے کو منتقل کرنے کے لیے کوئی طے شدہ حالت نہیں۔ کسی ایڈمن سے اثاثوں کی حالتیں دیکھنے کو کہیں۔',
  'errors.asset_no_disposed_state':
    'اثاثے کو منتقل کرنے کے لیے کوئی تلف شدہ حالت نہیں۔ کسی ایڈمن سے اثاثوں کی حالتیں دیکھنے کو کہیں۔',
  'errors.asset_not_a_component':
    'اپنے ٹکٹ کے ذریعے صرف وہ پرزہ لگایا جا سکتا ہے جو کسی کے پاس نہ ہو۔ پورا اثاثہ دینے کے لیے اثاثہ مینیجر سے کہیں۔',
  'errors.asset_not_bookable':
    '{{asset}} بُک نہیں ہو سکتا: صرف ادھار کے قابل اثاثے جو ریٹائر یا تلف نہ ہوں۔',
  'errors.asset_not_found': 'یہ اثاثہ اب موجود نہیں، یا آپ اسے نہیں دیکھ سکتے۔',
  'errors.asset_not_loanable':
    '{{asset}} ادھار نہیں دیا جا سکتا: یہ ادھار کے قابل نہیں یا اسٹاک میں نہیں۔',
  'errors.asset_not_on_this_loan': 'یہ اثاثہ اس ادھار میں نہیں۔',
  'errors.asset_note_not_found': 'یہ نوٹ اب موجود نہیں۔',
  'errors.asset_on_loan': '{{asset}} پہلے ہی ادھار پر ہے۔',
  'errors.asset_portal_booking_off': 'آپ کا ادارہ پورٹل سے بکنگ نہیں لیتا۔',
  'errors.asset_product_ambiguous': 'اس نام کی ایک سے زیادہ پروڈکٹس ہیں۔',
  'errors.asset_product_not_found': 'یہ پروڈکٹ موجود نہیں۔',
  'errors.asset_product_type_has_children':
    'اس کے نیچے دوسری پروڈکٹ اقسام ہیں ({{used}})۔ پہلے انہیں منتقل یا حذف کریں۔',
  'errors.asset_product_type_in_use': 'پروڈکٹس ابھی یہ قسم استعمال کرتی ہیں ({{used}})۔',
  'errors.asset_product_type_not_found': 'پروڈکٹ کی یہ قسم موجود نہیں۔',
  'errors.asset_restore_merged': 'یہ اثاثہ {{asset}} میں ضم ہوا تھا۔ الگ بحال کرنے کی تصدیق کریں۔',
  'errors.asset_site_not_managed':
    'آپ صرف انہی سائٹس پر اثاثے شامل یا منتقل کر سکتے ہیں جن کا آپ انتظام کرتے ہیں۔',
  'errors.asset_state_in_use':
    'لائف سائیکلز کی منتقلیاں ابھی یہ حالت استعمال کرتی ہیں ({{used}})۔ پہلے انہیں ہٹائیں۔',
  'errors.asset_state_not_found': 'اثاثے کی یہ حالت موجود نہیں۔',
  'errors.asset_state_protected':
    'یہ حالت ادھار، تلفی یا اپنی کیٹیگری کی طے شدہ حالت کے طور پر استعمال ہوتی ہے، اس لیے حذف نہیں ہو سکتی۔',
  'errors.asset_stock_not_found': 'یہ اسٹاک اب موجود نہیں۔',
  'errors.asset_stock_ran_out': 'اسٹاک ختم ہو گیا: کسی اور نے آخری مقدار لے لی۔',
  'errors.asset_stock_rule_exists': 'اس کے اور اس سائٹ کے لیے پہلے سے کم از کم حد موجود ہے۔',
  'errors.asset_stock_rule_not_found': 'یہ کم از کم حد اب موجود نہیں۔',
  'errors.asset_stock_short': 'اسٹاک کافی نہیں: صرف {{available}} دستیاب ہیں۔',
  'errors.assignment_from_identity_provider':
    'یہ رسائی گروپ میپنگ سے آتی ہے۔ یہ تب بدلتی ہے جب فرد کا گروپ بدلے، یا کوئی منتظم میپنگ ہٹا دے۔',
  'errors.audit_archive_missing': 'آرکائیو فائل اب اسٹوریج میں موجود نہیں ہے۔',
  'errors.audit_archive_not_found': 'یہ آرکائیو موجود نہیں ہے۔',
  'errors.audit_archive_not_ready': 'صرف تصدیق شدہ آرکائیو بحال کیا جا سکتا ہے۔',
  'errors.audit_archive_not_restored': 'اس کے اندراجات پڑھنے کے لیے پہلے آرکائیو بحال کریں۔',
  'errors.audit_archive_out_of_order':
    'اس مہینے کے اندراجات غلط ترتیب میں مہر بند ہوئے؛ سپورٹ سے آڈٹ لاگ چیک کرنے کو کہیں۔',
  'errors.audit_archive_unsealed':
    'اس مہینے کے کچھ اندراجات ابھی مہر بند نہیں ہوئے، اس لیے اسے محفوظ نہیں کیا جا سکتا۔',
  'errors.audit_archive_unverified': 'اسٹوریج سے دوبارہ پڑھنے پر آرکائیو تصدیق میں ناکام رہا۔',
  'errors.audit_entry_not_found': 'یہ آڈٹ اندراج موجود نہیں ہے۔',
  'errors.audit_export_not_found': 'یہ برآمد موجود نہیں ہے۔',
  'errors.audit_export_not_ready':
    'یہ برآمد ڈاؤن لوڈ نہیں ہو سکتی (تیار نہیں، ناکام یا میعاد ختم)۔',
  'errors.audit_export_too_large': 'ایک برآمد کے لیے اندراجات بہت زیادہ ہیں۔ کم مدت منتخب کریں۔',
  'errors.auth_not_configured': 'اس انسٹالیشن کے لیے سائن اِن ترتیب نہیں دیا گیا۔',
  'errors.authentication_failed': 'میل سرور نے سائن اِن رد کر دیا۔',
  'errors.authorization_unavailable':
    'اجازتیں ابھی جانچی نہیں جا سکتیں۔ براہِ کرم تھوڑی دیر بعد دوبارہ کوشش کریں۔',
  'errors.bad_request': 'درخواست پر کارروائی نہیں ہو سکی۔',
  'errors.brand_colour_contrast':
    'یہ رنگ پڑھنے میں مشکل ہے: اس پر متن WCAG AA کنٹراسٹ سے کم ہے۔ تجویز کردہ رنگ استعمال کریں یا گہرا رنگ چنیں۔',
  'errors.branding_not_found': 'یہ برانڈ نہیں ملا۔',
  'errors.break_glass_admin_only': 'صرف ٹیننٹ منتظم ہنگامی منتظمین مقرر کر سکتا ہے۔',
  'errors.break_glass_ip_exempt_needs_break_glass':
    'صرف ہنگامی منتظم IP اجازت فہرستوں سے مستثنیٰ ہو سکتا ہے۔',
  'errors.break_glass_needs_admin': 'صرف ٹیننٹ منتظم ہی ہنگامی منتظم ہو سکتا ہے۔',
  'errors.break_glass_needs_mfa': 'اس ہنگامی اکاؤنٹ کو استعمال سے پہلے دو مرحلہ سائن اِن درکار ہے۔',
  'errors.break_glass_not_self': 'آپ کو کوئی اور منتظم ہنگامی منتظم مقرر کرے۔',
  'errors.bulk_job_not_found': 'یہ اجتماعی تبدیلی نہیں ملی۔',
  'errors.calendar_in_use':
    'سائٹس یا سپورٹ گروپس ابھی یہ کیلنڈر استعمال کرتے ہیں۔ پہلے انہیں دوسرا کیلنڈر دیں۔',
  'errors.calendar_not_found': 'یہ کیلنڈر موجود نہیں یا حذف ہو چکا ہے۔',
  'errors.cancellation_already_asked':
    'آپ پہلے ہی اسے منسوخ کرنے کی درخواست کر چکے ہیں۔ ٹیم فیصلہ کرے گی۔',
  'errors.cancellation_request_not_found':
    'اس ریکارڈ پر منسوخی کی کوئی درخواست فیصلے کی منتظر نہیں۔',
  'errors.cannot_block_own_sign_in': 'آپ اپنا سائن اِن خود نہیں روک سکتے۔',
  'errors.cannot_deactivate_self': 'آپ خود کو غیر فعال نہیں کر سکتے۔',
  'errors.cannot_publish': 'یہ اعلان ابھی شائع نہیں کیا جا سکتا۔',
  'errors.cannot_stop_own_sign_in': 'آپ اپنا سائن اِن خود بند نہیں کر سکتے۔',
  'errors.catalog_item_in_use':
    'اس آئٹم کی درخواستیں موجود ہیں، اس لیے اسے حذف نہیں کیا جا سکتا۔ اس کے بجائے اسے ختم کریں۔',
  'errors.catalog_item_incomplete': 'طے شدہ وقت پر آئٹم مکمل نہیں تھا، اس لیے یہ مسودہ ہی رہا۔',
  'errors.catalog_item_not_found': 'یہ کیٹلاگ آئٹم موجود نہیں یا آپ کے لیے دستیاب نہیں۔',
  'errors.catalog_item_not_published': 'یہ آئٹم ابھی شائع نہیں ہوا۔ پہلے اسے شائع کریں۔',
  'errors.catalog_item_nothing_to_discard': 'رد کرنے کے لیے کوئی غیر شائع شدہ تبدیلی نہیں۔',
  'errors.catalog_item_nothing_to_publish': 'شائع کرنے کے لیے کوئی غیر شائع شدہ تبدیلی نہیں۔',
  'errors.catalog_item_retired':
    'یہ آئٹم اب پیش نہیں کیا جاتا، اس لیے اسے دوبارہ درخواست نہیں کیا جا سکتا۔',
  'errors.catalog_item_unavailable': 'یہ آئٹم اس وقت آپ کے لیے دستیاب نہیں۔',
  'errors.catalog_item_version_not_found': 'آئٹم کا یہ ورژن نہیں ملا۔',
  'errors.category_not_found': 'یہ زمرہ موجود نہیں۔',
  'errors.certificate_invalid':
    'سرٹیفکیٹ پڑھا نہیں جا سکا۔ PEM کو اس کی پرائیویٹ کی کے ساتھ پیسٹ کریں۔',
  'errors.certificate_key_mismatch': 'نجی کلید اس سرٹیفکیٹ کی نہیں ہے۔',
  'errors.certificate_not_valid_now': 'سرٹیفکیٹ کی میعاد ختم ہو چکی ہے یا ابھی درست نہیں ہوا۔',
  'errors.certificate_unreadable': 'سرٹیفکیٹ پڑھا نہیں جا سکا: اسے PEM فارمیٹ میں چسپاں کریں۔',
  'errors.certificate_wrong_host': 'سرٹیفکیٹ میں یہ ڈومین شامل نہیں ہے۔',
  'errors.change_source_not_found': 'وہ ریکارڈ نہیں ملا جس کے لیے یہ تبدیلی بنائی گئی۔',
  'errors.change_window_blocked':
    'ایک فریز اس وقت کو روکتا ہے۔ کوئی اور وقت چنیں، یا اجازت رکھنے والا وجہ کے ساتھ اسے آگے بڑھنے دے سکتا ہے۔',
  'errors.checklist_item_not_found': 'چیک لسٹ کا یہ آئٹم اب موجود نہیں۔',
  'errors.checklist_library_not_found': 'لائبریری کی یہ چیک لسٹ اب موجود یا پیش نہیں۔',
  'errors.checklist_not_found': 'یہ چیک لسٹ اب موجود نہیں۔',
  'errors.clarification_open':
    'اس منظوری پر ایک سوال ابھی کھلا ہے۔ جواب کا انتظار کریں، یا فیصلہ کریں۔',
  'errors.client_id_invalid': 'سنک ایپ کی ایپلیکیشن (کلائنٹ) آئی ڈی درج کریں۔',
  'errors.closure_rules': 'یہ کرنے سے پہلے کچھ چیزیں درکار ہیں۔',
  'errors.cmdb_asset_has_ci': 'اس اثاثے کا پہلے سے ایک اور کنفیگریشن آئٹم ہے۔',
  'errors.cmdb_built_in_locked': 'بلٹ اِن اقسام اور حالتیں اپنا کوڈ، جگہ اور زمرہ برقرار رکھتی ہیں۔',
  'errors.cmdb_business_view_not_found': 'یہ کاروباری منظر موجود نہیں، یا آپ اسے نہیں دیکھ سکتے۔',
  'errors.cmdb_business_view_not_owner':
    'اس ویو کو صرف اس کا مالک یا CMDB منتظم تبدیل کر یا ہٹا سکتا ہے۔',
  'errors.cmdb_ci_baseline_not_found':
    'اس کنفیگریشن آئٹم کی ایسی کوئی بیس لائن نہیں، یا اسے حذف کر دیا گیا ہے۔',
  'errors.cmdb_ci_merged': 'یہ کنفیگریشن آئٹم کسی دوسرے میں ضم ہو گیا۔',
  'errors.cmdb_ci_not_found': 'یہ کنفیگریشن آئٹم موجود نہیں، یا آپ اسے نہیں دیکھ سکتے۔',
  'errors.cmdb_ci_restore_merged':
    'یہ کنفیگریشن آئٹم کسی دوسرے ({{display_id}}) میں ضم ہوا تھا۔ اسے بحال کرنے سے یہ اکیلا واپس آتا ہے؛ کچھ واپس منتقل نہیں ہوتا۔',
  'errors.cmdb_ci_state_in_use': 'کنفیگریشن آئٹم ابھی اس حالت میں ہیں ({{ci_count}})۔',
  'errors.cmdb_ci_state_not_found': 'CI کی یہ حالت موجود نہیں۔',
  'errors.cmdb_ci_type_change_drops_fields':
    'نئی قسم میں {{field_count}} ایسے خانے نہیں جن میں یہ آئٹم قدریں رکھتا ہے۔ دیکھیں کیا ہٹے گا، پھر تصدیق کریں۔',
  'errors.cmdb_ci_type_has_fields':
    'حسب ضرورت خانے اس قسم سے متعلق ہیں ({{field_count}})۔ پہلے انہیں منتقل کریں یا ہٹائیں۔',
  'errors.cmdb_ci_type_in_use':
    'یہ قسم ابھی {{ci_count}} کنفیگریشن آئٹمز اور اس کے نیچے {{type_count}} اقسام میں استعمال ہے۔',
  'errors.cmdb_ci_type_move_drops_fields':
    'اس قسم کو منتقل کرنے سے {{ci_count}} کنفیگریشن آئٹمز کی حسب ضرورت قدریں ہٹ جائیں گی۔ پہلے ان خانوں کو منتقل کریں یا ان کا دائرہ بڑھائیں۔',
  'errors.cmdb_ci_type_not_found': 'CI کی یہ قسم موجود نہیں۔',
  'errors.cmdb_ci_version_not_found': 'اس وقت کے لیے اس کنفیگریشن آئٹم کا کوئی ورژن نہیں۔',
  'errors.cmdb_downtime_not_found': 'یہ ڈاؤن ٹائم موجود نہیں، یا آپ اسے نہیں دیکھ سکتے۔',
  'errors.cmdb_downtime_synced': 'یہ ڈاؤن ٹائم کسی اور ریکارڈ سے آتا ہے۔ اسے وہیں تبدیل کریں۔',
  'errors.cmdb_import_ambiguous_state': 'ایک سے زیادہ حالتوں کا یہ نام ہے: اس کا کوڈ استعمال کریں۔',
  'errors.cmdb_import_cell_too_long': 'ایک خانے میں 5,000 سے زیادہ حروف ہیں۔',
  'errors.cmdb_import_duplicate_column': 'فائل میں ایک ہی کالم دو بار ہے۔',
  'errors.cmdb_import_file_empty': 'فائل میں کوئی قطار نہیں۔',
  'errors.cmdb_import_file_not_readable': 'CSV فائل یا Excel ورک بک (.xlsx) استعمال کریں۔',
  'errors.cmdb_import_file_not_utf8': 'CSV فائل کو UTF-8 میں محفوظ کریں اور دوبارہ کوشش کریں۔',
  'errors.cmdb_import_file_too_large': 'فائل {{max_megabytes}} MB سے بڑی ہے۔',
  'errors.cmdb_import_file_unsafe':
    'ورک بک اپنے سائز سے کہیں زیادہ کھلتی ہے، اس لیے نہیں کھولی گئی۔',
  'errors.cmdb_import_missing_column': 'فائل میں وہ کالم نہیں جو اس درآمد کو چاہیے۔',
  'errors.cmdb_import_not_checked': 'صرف جانچی گئی فائل درآمد ہو سکتی ہے۔ اسے دوبارہ جانچیں۔',
  'errors.cmdb_import_not_found': 'یہ درآمد نہیں ملی۔',
  'errors.cmdb_import_too_many_columns': 'ایک قطار میں 40 سے زیادہ کالم ہیں۔',
  'errors.cmdb_import_too_many_rows': 'فائل میں {{max_rows}} سے زیادہ قطاریں ہیں۔',
  'errors.cmdb_import_type_required': 'فائل میں موجود کنفیگریشن آئٹمز کی قسم منتخب کریں۔',
  'errors.cmdb_import_unexpected': 'درآمد غیر متوقع طور پر رک گئی۔ دوبارہ کوشش کریں۔',
  'errors.cmdb_import_unknown_column': 'فائل میں ایسا کالم ہے جسے یہ درآمد نہیں جانتی۔',
  'errors.cmdb_import_unknown_impact': 'کم، درمیانہ، زیادہ یا نازک استعمال کریں۔',
  'errors.cmdb_import_unknown_state': 'اس نام یا کوڈ کی کوئی حالت نہیں۔',
  'errors.cmdb_merge_both_assets':
    'دونوں کنفیگریشن آئٹمز ایک اثاثے سے جڑے ہیں۔ پہلے اثاثے ضم کریں۔',
  'errors.cmdb_merge_same': 'دو مختلف کنفیگریشن آئٹمز منتخب کریں۔',
  'errors.cmdb_merge_types_differ': 'صرف ایک ہی قسم کے کنفیگریشن آئٹمز ضم ہو سکتے ہیں۔',
  'errors.cmdb_relationship_exists': '{{display_id}} پہلے ہی اس تعلق کی قسم سے جڑا ہے۔',
  'errors.cmdb_relationship_not_found': 'یہ تعلق موجود نہیں، یا آپ اسے نہیں دیکھ سکتے۔',
  'errors.cmdb_relationship_self': 'کسی CI کو خود سے نہیں جوڑا جا سکتا۔',
  'errors.cmdb_relationship_target_denied':
    'آپ {{display_id}} تبدیل نہیں کر سکتے، اس لیے اسے یہاں جوڑا یا الگ نہیں کیا جا سکتا۔',
  'errors.cmdb_relationship_type_in_use':
    'یہ تعلق کی قسم ابھی {{relationship_count}} تعلقات میں استعمال ہے۔',
  'errors.cmdb_relationship_type_not_found': 'یہ تعلق کی قسم موجود نہیں۔',
  'errors.cmdb_sync_author_restricted':
    'مطابقت کے اصول صرف وہی بنا یا بدل سکتا ہے جو ہر اثاثہ اور ہر CI دیکھ سکے۔',
  'errors.cmdb_sync_rule_not_found': 'مطابقت کا یہ اصول موجود نہیں۔',
  'errors.cmdb_sync_run_not_found': 'مطابقت کا یہ عمل موجود نہیں۔',
  'errors.command_in_flight':
    'یہ رن ایک ایسے مرحلے کا انتظار کر رہا ہے جو دوسری قسم کے مرحلے پر جائے گا۔ پہلے اسے مکمل ہونے دیں۔',
  'errors.command_not_pending': 'یہ مرحلہ کسی جواب کا انتظار نہیں کر رہا۔',
  'errors.config_version_not_found': 'وہ نسخہ اب محفوظ نہیں ہے۔',
  'errors.config_version_redacted':
    'اس نسخے میں ایک خفیہ قدر تھی جو تاریخ کبھی محفوظ نہیں رکھتی، اس لیے اسے بحال نہیں کیا جا سکتا۔ اس کے بجائے موجودہ نسخہ بدلیں۔',
  'errors.conflict':
    'کسی اور نے یہ آئٹم تبدیل کر دیا۔ تازہ ترین ورژن دیکھنے کے لیے دوبارہ لوڈ کریں۔',
  'errors.console_requester_only': 'یہ اکاؤنٹ درخواست گزار پورٹل استعمال کرتا ہے، کنسول نہیں۔',
  'errors.contact_editing_off':
    'آپ کی تنظیم یہاں رابطے کی تفصیلات بدلنے کی اجازت نہیں دیتی۔ سروس ڈیسک سے پوچھیں۔',
  'errors.contract_action_not_allowed': 'اس حالت کے معاہدے پر یہ نہیں ہو سکتا۔',
  'errors.contract_cannot_activate':
    'یہ معاہدہ ابھی فعال نہیں ہو سکتا۔ اس کی تاریخیں اور وینڈر دیکھیں۔',
  'errors.contract_cannot_renew': 'صرف فعال یا ختم شدہ مقررہ مدت کا معاہدہ تجدید ہو سکتا ہے۔',
  'errors.contract_closed': 'یہ معاہدہ {{status}} ہے اور تبدیل نہیں ہو سکتا۔',
  'errors.contract_has_children':
    'دوسرے معاہدوں کا یہ معاہدہ والد ہے ({{children}})۔ پہلے انہیں تبدیل کریں۔',
  'errors.contract_line_not_found': 'یہ سطر اب موجود نہیں۔',
  'errors.contract_line_work_not_found': 'یہ کام اب اس سطر پر نہیں۔',
  'errors.contract_not_found': 'یہ معاہدہ موجود نہیں یا حذف ہو چکا ہے۔',
  'errors.contract_type_built_in': 'بلٹ اِن قسم ہٹائی نہیں جا سکتی؛ اسے ریٹائر کریں۔',
  'errors.contract_type_exists': 'اس کوڈ کی معاہدے کی قسم پہلے سے موجود ہے۔',
  'errors.contract_type_in_use_one':
    'ایک معاہدہ یہ قسم استعمال کرتا ہے، اس لیے یہ ہٹائی نہیں جا سکتی۔ نئے معاہدوں سے دور رکھنے کے لیے ریٹائر کریں۔',
  'errors.contract_type_in_use_other':
    '{{count}} معاہدے یہ قسم استعمال کرتے ہیں، اس لیے یہ ہٹائی نہیں جا سکتی۔ نئے معاہدوں سے دور رکھنے کے لیے ریٹائر کریں۔',
  'errors.contract_type_not_found': 'یہ معاہدے کی قسم موجود نہیں یا ہٹا دی گئی۔',
  'errors.contract_work_unavailable':
    'معاہدے کا استعمال ابھی شمار نہیں ہو سکتا۔ تھوڑی دیر بعد کوشش کریں۔',
  'errors.conversation_entry_not_found': 'یہ جواب یا نوٹ اب موجود نہیں ہے۔',
  'errors.copy_reference': 'حوالہ کاپی کریں',
  'errors.cost_centre_in_use_one':
    'ایک ریکارڈ یہ لاگت مرکز استعمال کرتا ہے، اس لیے اسے ہٹایا نہیں جا سکتا۔ اس کے بجائے اسے بند کریں۔',
  'errors.cost_centre_in_use_other':
    '{{count}} ریکارڈ یہ لاگت مرکز استعمال کرتے ہیں، اس لیے اسے ہٹایا نہیں جا سکتا۔ اس کے بجائے اسے بند کریں۔',
  'errors.cost_centre_not_found': 'یہ لاگت مرکز موجود نہیں یا ہٹا دیا گیا۔',
  'errors.cost_rate_date_taken': 'اس فرد کی اسی وقت سے ایک لاگت پہلے سے ہے۔ اسی کو بدلیں۔',
  'errors.cost_rate_not_found': 'لاگت نہیں ملی۔',
  'errors.cost_rate_superseded':
    'اس کے بعد کی لاگت نافذ ہو چکی ہے، اس لیے یہ اب نہیں بدل سکتی۔ نئی لاگت مقرر کریں۔',
  'errors.csrf_failed':
    'اس درخواست کی تصدیق نہیں ہو سکی۔ براہِ کرم صفحہ دوبارہ لوڈ کر کے پھر کوشش کریں۔',
  'errors.currency_change_needs_confirmation':
    'بنیادی کرنسی بدلنے کے لیے تصدیق درکار ہے: پہلے سے درج رقمیں پرانی کرنسی میں رہیں گی۔',
  'errors.custom_field_entity_not_found': 'اس قسم کے ریکارڈ کے لیے اپنی مرضی کے خانے دستیاب نہیں۔',
  'errors.custom_field_in_automation':
    'جب تک آٹومیشن اسے استعمال کر رہی ہے یہ فیلڈ حساس نہیں بنائی جا سکتی: {{names}} (کل {{total}})۔ پہلے اسے ان اصولوں سے ہٹائیں۔',
  'errors.custom_field_in_use':
    'ریکارڈز میں اس خانے کی قدریں موجود ہیں۔ پرانے ریکارڈز پر رکھنے کے لیے اسے ریٹائر کریں، یا ہٹا دیں: پرانی قدریں تاریخچے میں رہیں گی۔',
  'errors.custom_field_limit_reached':
    'اس قسم کے ریکارڈ میں پہلے ہی {{limit}} اپنی مرضی کے خانے ہیں، جو زیادہ سے زیادہ حد ہے۔ پہلے کوئی خانہ ہٹائیں یا دوبارہ استعمال کریں۔',
  'errors.custom_field_not_found': 'یہ اپنی مرضی کا خانہ موجود نہیں (اب نہیں رہا)۔',
  'errors.custom_field_scope_in_use':
    'ریکارڈز میں اس فیلڈ کی قدریں موجود ہیں، اس لیے اب یہ صرف زیادہ اقسام پر لاگو ہو سکتی ہے، کم پر نہیں۔',
  'errors.custom_field_sensitive_unsupported':
    'اس قسم کے ریکارڈ کی فیلڈز کو حساس نشان زد نہیں کیا جا سکتا۔',
  'errors.custom_field_used_by_rule':
    'آٹومیشن اصول یہ فیلڈ استعمال کرتے ہیں ({{rules}})۔ پہلے وہ اصول بدلیں یا ہٹائیں۔',
  'errors.dashboard_not_editable':
    'صرف اس کا مالک یہ ڈیش بورڈ بدل سکتا ہے۔ اپنی نقل بنانے کے لیے اسے کاپی کریں۔',
  'errors.dashboard_not_found': 'یہ ڈیش بورڈ موجود نہیں یا آپ کے ساتھ شیئر نہیں ہے۔',
  'errors.dashboard_not_shareable':
    'آپ اس ڈیش بورڈ کی ترتیب بدل سکتے ہیں، لیکن یہ نہیں کہ یہ کس کے ساتھ شیئر ہے۔',
  'errors.dashboard_shares_use_shares_endpoint':
    'یہ ڈیش بورڈ ایسے طریقوں سے شیئر ہے جو یہ ترتیبات نہیں دکھا سکتیں۔ کون دیکھے، یہ بدلنے کے لیے شیئر استعمال کریں۔',
  'errors.database_not_configured':
    'سروس ابھی مکمل طور پر ترتیب نہیں دی گئی۔ براہِ کرم اپنے منتظم سے رابطہ کریں۔',
  'errors.database_unavailable':
    'ڈیٹا بیس اس وقت جواب نہیں دے رہا۔ براہ کرم کچھ دیر بعد دوبارہ کوشش کریں۔',
  'errors.default_board_kept':
    'تبدیلیوں کا طے شدہ مشاورتی بورڈ ہٹایا نہیں جا سکتا۔ جن تبدیلیوں کا جائزہ کوئی اور بورڈ نہیں لیتا، وہ اسی کے پاس جاتی ہیں۔',
  'errors.default_desk_code_unavailable':
    'آئی ٹی ڈیسک قائم نہیں ہو سکا: ہر وہ کوڈ جو یہ لے سکتا ہے کسی اور ڈیسک کے پاس ہے۔ ان میں سے کسی ڈیسک کا نام بدلیں۔',
  'errors.default_site_required':
    'ڈیفالٹ سائٹ ہٹائی نہیں جا سکتی۔ پہلے کسی اور سائٹ کو ڈیفالٹ بنائیں۔',
  'errors.delivery_not_failed': 'یہ جواب ناکام نہیں ہوا، اس لیے دوبارہ بھیجنے کو کچھ نہیں۔',
  'errors.department_not_found': 'یہ شعبہ اب موجود نہیں۔',
  'errors.desk_limit_reached': 'آپ کا لائسنس مزید ڈیسک کی اجازت نہیں دیتا۔',
  'errors.directory_disabled': 'یہ ڈائریکٹری بند ہے۔ سنک کے لیے اسے آن کریں۔',
  'errors.directory_group_invalid':
    'ڈائریکٹری کا ایک گروپ درست نہیں۔ اسے فہرست سے دوبارہ منتخب کریں۔',
  'errors.directory_groups_required': 'سنک کرنے کے لیے کم از کم ایک گروپ منتخب کریں۔',
  'errors.directory_name_taken': 'اس نام کی ایک اور ڈائریکٹری پہلے سے موجود ہے۔',
  'errors.directory_not_found': 'ڈائریکٹری نہیں ملی۔',
  'errors.directory_secret_missing':
    'کوئی کارآمد کلائنٹ سیکرٹ یا سرٹیفکیٹ محفوظ نہیں۔ اسے دوبارہ درج کریں۔',
  'errors.directory_tenant_invalid': 'ڈائریکٹری کی ٹیننٹ آئی ڈی یا اس کا بنیادی ڈومین درج کریں۔',
  'errors.directory_unavailable':
    'ڈائریکٹری نے جواب نہیں دیا یا سنک ایپ کو مسترد کر دیا۔ تھوڑی دیر بعد دوبارہ کوشش کریں۔',
  'errors.domain_address_not_allowed':
    'ڈومین ایسے پتے کی طرف اشارہ کرتا ہے جس سے SupportX رابطہ نہیں کرتا۔',
  'errors.domain_already_added': 'یہ ڈومین پہلے سے آپ کی فہرست میں ہے۔',
  'errors.domain_check_failed': 'ڈومین نے جواب دیا، مگر اس SupportX کی طرح نہیں۔',
  'errors.domain_invalid': 'help.example.com جیسا ڈومین نام درج کریں۔',
  'errors.domain_limit': 'آپ زیادہ سے زیادہ {{max}} ڈومین شامل کر سکتے ہیں۔',
  'errors.domain_manual_verify_not_allowed':
    'اس انسٹالیشن پر ڈومین کی ہاتھ سے تصدیق کی اجازت نہیں: اس کے بجائے اس کا DNS ریکارڈ شائع کریں۔',
  'errors.domain_not_found': 'یہ ڈومین نہیں ملا۔',
  'errors.domain_not_reachable': 'ڈومین تک رسائی نہیں ہو سکی۔',
  'errors.domain_not_resolving': 'ڈومین کا ابھی کوئی DNS ریکارڈ نہیں ہے۔',
  'errors.domain_reserved': 'اس انسٹالیشن کے اپنے ڈومین کے پتے خودکار طور پر دیے جاتے ہیں۔',
  'errors.domain_taken': 'یہ ڈومین پہلے سے استعمال میں ہے۔',
  'errors.domain_verified_elsewhere': 'کسی اور ادارے نے یہ ڈومین پہلے ہی تصدیق کر لیا ہے۔',
  'errors.domain_wrong_answer':
    'ڈومین ابھی اس SupportX کی طرف اشارہ نہیں کرتا: اس کا DNS ریکارڈ دیکھیں۔',
  'errors.domains_not_configured': 'اس انسٹالیشن پر کسٹم ڈومین ترتیب نہیں دیے گئے۔',
  'errors.downtime_not_found': 'یہ بندش کا وقفہ موجود نہیں۔',
  'errors.draft_not_found': 'کوئی محفوظ مسودہ نہیں۔',
  'errors.duplicate_move': 'ایک ہی حالت سے ایک ہی منتقلی دو بار درج ہے۔ صرف ایک رکھیں۔',
  'errors.entitlement_required': 'آپ کے پلان میں یہ خصوصیت شامل نہیں۔',
  'errors.entitlement_required.detail': '{{feature}} آپ کے ادارے کے پلان کا حصہ نہیں۔',
  'errors.entitlements_unavailable':
    'لائسنس کی معلومات عارضی طور پر دستیاب نہیں۔ براہِ کرم تھوڑی دیر بعد دوبارہ کوشش کریں۔',
  'errors.erasure_already_open': 'اس فرد کا ڈیٹا مٹانے کی ایک درخواست پہلے سے کھلی ہے۔',
  'errors.erasure_approval_invalid': 'اس کی منظوری اب درست نہیں رہی۔',
  'errors.erasure_break_glass_account':
    'ہنگامی رسائی والا اکاؤنٹ مٹایا نہیں جا سکتا۔ پہلے اسے ہنگامی رسائی سے ہٹائیں۔',
  'errors.erasure_directory_sync_unsafe':
    'اس مٹانے کی ابھی منظوری نہیں دی جا سکتی: ڈائریکٹری سنک فرد کی تفصیلات دوبارہ لکھ سکتا ہے۔',
  'errors.erasure_identity_unavailable':
    'سائن اِن سروس تک رسائی نہیں ہو سکی۔ دوبارہ کوشش کی جائے گی۔',
  'errors.erasure_mention_not_found':
    'یہ ذکر اس مٹانے میں نہیں ملا، یا آپ وہ ریکارڈ نہیں دیکھ سکتے جس میں یہ ہے۔',
  'errors.erasure_mention_port_missing':
    'یہ ذکر بدلا نہیں جا سکتا: پروڈکٹ کا وہ حصہ دستیاب نہیں جس میں یہ ہے۔',
  'errors.erasure_needs_another_admin': 'اس کی منظوری کسی دوسرے منتظم کو دینی ہوگی۔',
  'errors.erasure_not_found': 'یہ درخواست موجود نہیں۔',
  'errors.erasure_not_pending': 'اس درخواست میں اب تبدیلی نہیں ہو سکتی۔',
  'errors.erasure_of_self': 'آپ اپنا ڈیٹا خود نہیں مٹا سکتے۔',
  'errors.erasure_port_kind_undeclared':
    'پروڈکٹ کے ایک حصے نے ایسی چیز بتائی جس کا اس نے اعلان نہیں کیا تھا۔ سپورٹ سے رابطہ کریں۔',
  'errors.erasure_port_missing':
    'پروڈکٹ کا ایک حصہ ابھی ذاتی ڈیٹا نہیں مٹا سکتا۔ سپورٹ سے رابطہ کریں۔',
  'errors.erasure_records_unavailable':
    'اس شخص کی درخواست کردہ ریکارڈز ابھی فہرست نہیں ہو سکے۔ مٹانے کا عمل دوبارہ کوشش کرے گا۔',
  'errors.erasure_redaction_too_long':
    'اس عبارت کی یہاں ترمیم نہیں ہو سکتی: نشان متن کو فیلڈ کی اجازت سے لمبا کر دے گا۔ پہلے متن مختصر کریں۔',
  'errors.erasure_report_not_reviewed':
    'اس مٹانے کی ابھی منظوری نہیں دی جا سکتی: پہلے کسی منتظم کو وہ رپورٹ دیکھنی ہوگی کہ فرد کا ذکر کہاں کہاں ہے۔',
  'errors.erasure_report_unavailable':
    'ابھی اس مٹانے کی منظوری نہیں دی جا سکتی: فرد کا ذکر کہاں کہاں ہے، اس کی رپورٹ مکمل نہیں۔',
  'errors.erasure_request_expired':
    'اس درخواست کی میعاد ختم ہو گئی ہے۔ اگر اب بھی ضرورت ہو تو دوبارہ درخواست کریں۔',
  'errors.erasure_sessions_unavailable': 'ابھی سیشن ختم نہیں ہو سکے۔ دوبارہ کوشش کی جائے گی۔',
  'errors.erasure_signed_history_kept':
    'اس مٹانے کی ابھی منظوری یا عمل نہیں ہو سکتا: ایک ترمیم شدہ عبارت اب بھی دستخط شدہ ریکارڈ کی تاریخ میں محفوظ ہے، جس کی ابھی ترمیم نہیں ہو سکتی۔',
  'errors.erasure_step_failed': 'مٹانے کا ایک مرحلہ کامیاب نہیں ہوا۔ دوبارہ کوشش کی جائے گی۔',
  'errors.erasure_storage_unavailable':
    'رپورٹ ایکسپورٹس حذف کرنے کے لیے فائل اسٹور تک رسائی نہیں ہو سکی۔ مٹانے کا عمل دوبارہ کوشش کرے گا۔',
  'errors.fast_forward_range': 'گھڑی کو 1 سیکنڈ سے {{max}} سیکنڈ تک آگے کریں۔',
  'errors.field.above_maximum': 'زیادہ سے زیادہ {{max}} ہے۔',
  'errors.field.action_not_offered': 'اس قسم کے ریکارڈ پر یہ کارروائی نہیں ہو سکتی۔',
  'errors.field.address_not_allowed':
    'یہ سرور ایڈریس استعمال نہیں ہو سکتا۔ میل سرور کا عوامی نام استعمال کریں۔',
  'errors.field.ai_feature_unknown': 'صرف فہرست میں سے خصوصیات چنیں۔',
  'errors.field.ai_mask_pattern_backreference': 'بیک ریفرنس جیسے \\1 کی اجازت نہیں۔',
  'errors.field.ai_mask_pattern_empty': 'پیٹرن درج کریں۔',
  'errors.field.ai_mask_pattern_invalid': 'یہ درست ریگولر ایکسپریشن نہیں۔',
  'errors.field.ai_mask_pattern_matches_empty': 'پیٹرن خالی متن سے میل نہیں کھانا چاہیے۔',
  'errors.field.ai_mask_pattern_nested_quantifier':
    'دہرایا جانے والا حصہ کوئی اور دہراؤ، انتخاب (|) یا گروپ نہیں رکھ سکتا، جیسے (a+)+ یا (a|b)+: یہ بہت سست ہو سکتا ہے۔',
  'errors.field.ai_mask_pattern_repeat_too_large':
    'گنا ہوا دہراؤ زیادہ سے زیادہ 64 ہو سکتا ہے، جیسے {1,64}۔',
  'errors.field.ai_mask_pattern_too_long': 'پیٹرن زیادہ سے زیادہ 200 حروف کا ہو سکتا ہے۔',
  'errors.field.ai_mask_pattern_too_many_repeats':
    'زیادہ سے زیادہ ایک کھلا دہراؤ (*، + یا {n,}) استعمال کریں؛ باقیوں کی حد مقرر کریں، جیسے {1,20}۔',
  'errors.field.ai_mask_pattern_unsupported':
    'لُک بی ہائنڈ اور اِن لائن فلیگ جیسے (?i) کی اجازت نہیں۔',
  'errors.field.ai_retention_out_of_range': 'متن 1 سے 365 دن کے درمیان رکھیں۔',
  'errors.field.ai_summary_source_unknown': 'تفصیل، جوابات، عوامی نوٹس اور نجی نوٹس میں سے چنیں۔',
  'errors.field.ai_summary_sources_empty': 'خلاصوں کے پڑھنے کے لیے کم از کم ایک حصہ چنیں۔',
  'errors.field.already_has_parent':
    'اس واقعے کا پہلے سے ایک مرکزی واقعہ ہے؛ پہلے اسے وہاں سے ہٹائیں۔',
  'errors.field.already_linked': 'یہ ریکارڈ پہلے سے منسلک ہیں۔',
  'errors.field.announcement_message_required': 'وہ پیغام لکھیں جو لوگ دیکھیں گے۔',
  'errors.field.api_key_allowlist_invalid':
    'زیادہ سے زیادہ 20 درست پتے یا نیٹ ورک درج کریں، جیسے 10.0.0.0/8۔',
  'errors.field.api_key_expiry_past': 'میعاد ختم ہونے کی تاریخ مستقبل میں ہونی چاہیے۔',
  'errors.field.api_key_expiry_required':
    'میعاد ختم ہونے کی تاریخ منتخب کریں: آپ کا ادارہ کبھی ختم نہ ہونے والی کلیدوں کی اجازت نہیں دیتا۔',
  'errors.field.api_key_expiry_too_far': 'یہاں کلید زیادہ سے زیادہ {{max_days}} دن چل سکتی ہے۔',
  'errors.field.api_key_ip_range_required':
    'یہ ادارہ ہر نئی کلید سے وہ پتے درج کرنے کو کہتا ہے جہاں سے اسے استعمال کیا جا سکے۔',
  'errors.field.api_key_name_invalid': 'زیادہ سے زیادہ 100 حروف کا نام درج کریں۔',
  'errors.field.api_key_owner_managed':
    'یہ شناخت کسی کنیکٹر، ورک فلو یا امپورٹ سورس کی ہے اور API کلید نہیں رکھ سکتی۔ سروس اکاؤنٹ استعمال کریں۔',
  'errors.field.api_key_owner_not_service': 'کسی اور کی کلید صرف سروس شناخت کی ہو سکتی ہے۔',
  'errors.field.api_key_scope_unknown': 'پیش کردہ دائروں میں سے کم از کم ایک منتخب کریں۔',
  'errors.field.approval_limit_no_approvers': 'ہر مرحلے میں 1 سے 20 منظور کنندگان ہونے چاہییں۔',
  'errors.field.approval_limit_no_stages': 'کم از کم ایک منظوری کا مرحلہ شامل کریں۔',
  'errors.field.approval_limit_range': 'زیادہ سے زیادہ کم از کم سے بڑی ہونی چاہیے۔',
  'errors.field.approver_already_named': 'یہ شخص اس مرحلے کا پہلے سے منظور کنندہ ہے۔',
  'errors.field.approver_is_requester': 'آپ اپنی درخواست منظور نہیں کر سکتے؛ کسی اور کا نام دیں۔',
  'errors.field.approver_is_you':
    'آپ اپنا نام نہیں دے سکتے: جو منظوری بدلتا ہے وہ اسے منظور نہیں کر سکتا۔',
  'errors.field.approver_not_active': 'کوئی فعال فرد چنیں۔',
  'errors.field.approver_not_eligible':
    'نامزد کردہ ایک شخص اسے منظور نہیں کر سکتا: وہ غیر فعال ہے یا اس کے پاس منظوری کا حق نہیں۔',
  'errors.field.asset_api_name_taken': 'پروڈکٹ کی کوئی اور قسم یہ API نام رکھتی ہے۔',
  'errors.field.asset_batch_expires_before_made': 'میعاد کی تاریخ تیاری کی تاریخ سے پہلے ہے۔',
  'errors.field.asset_batch_required': 'یہ شے بیچ کے ساتھ ٹریک ہوتی ہے: بیچ بتائیں۔',
  'errors.field.asset_booking_ends_before_start': 'اختتام آغاز کے بعد ہونا چاہیے۔',
  'errors.field.asset_booking_too_long': 'بکنگ زیادہ سے زیادہ {{days}} دن کی ہو سکتی ہے۔',
  'errors.field.asset_currency_not_base':
    '{{base}} استعمال کریں، جو آپ کی تنظیم کی بنیادی کرنسی ہے، تاکہ مجموعوں میں کرنسیاں نہ ملیں۔',
  'errors.field.asset_disposal_no_product_types': 'کم از کم ایک پروڈکٹ قسم منتخب کریں۔',
  'errors.field.asset_disposal_no_stages': 'کم از کم ایک منظوری کا مرحلہ شامل کریں۔',
  'errors.field.asset_disposal_stage_no_approvers':
    'اس مرحلے میں کم از کم ایک شخص، گروپ یا کردار شامل کریں۔',
  'errors.field.asset_group_static': 'صرف متحرک گروپ کا فلٹر ہوتا ہے۔',
  'errors.field.asset_holder_not_found':
    'کوئی فعال فرد، شعبہ یا ایسا اثاثہ چنیں جو آپ دیکھ سکتے ہیں۔',
  'errors.field.asset_identifier_invalid':
    'صرف حروف، ہندسے اور - . / : # استعمال کریں، خالی جگہ کے بغیر۔',
  'errors.field.asset_life_cycle_code_taken': 'کوئی اور لائف سائیکل یہ کوڈ رکھتا ہے۔',
  'errors.field.asset_life_cycle_default_needed':
    'ایک طے شدہ لائف سائیکل لازمی ہے۔ اس کے بجائے کسی اور کو طے شدہ بنائیں۔',
  'errors.field.asset_life_cycle_not_found': 'فہرست سے لائف سائیکل منتخب کریں۔',
  'errors.field.asset_link_to_itself': 'اثاثہ خود سے نہیں جوڑا جا سکتا۔',
  'errors.field.asset_move_duplicate': 'یہ منتقلی پہلے سے فہرست میں ہے، یا اسی حالت میں جاتی ہے۔',
  'errors.field.asset_nested_in_itself': 'اثاثہ خود پر یا اپنے کسی حصے پر نہیں لگایا جا سکتا۔',
  'errors.field.asset_not_batch_tracked': 'یہ شے بیچ کے ساتھ ٹریک نہیں ہوتی۔',
  'errors.field.asset_not_found': 'یہ اثاثہ موجود نہیں یا آپ اسے نہیں دیکھ سکتے۔',
  'errors.field.asset_not_held':
    'یہ اثاثہ کسی کے پاس نہیں، اس لیے واپس لینے کو کچھ نہیں۔ اس کے بجائے اس کی حالت بدلیں۔',
  'errors.field.asset_overdue_state_unreachable':
    'ان پروڈکٹ اقسام کا کوئی لائف سائیکل اثاثے کو اس حالت میں نہیں لاتا۔ ایسی حالت چنیں جہاں پہنچا جا سکے۔',
  'errors.field.asset_price_needed_in_base':
    'قیمت {{base}} میں درج کریں: دوسری کرنسی کی رقم تبدیل نہیں کی جاتی۔',
  'errors.field.asset_product_not_consumable': 'قابلِ صرف قسم کی پروڈکٹ منتخب کریں۔',
  'errors.field.asset_product_not_found': 'یہ پروڈکٹ اب موجود نہیں۔',
  'errors.field.asset_product_type_cycle':
    'پروڈکٹ کی قسم خود اپنے یا اپنی ذیلی قسم کے نیچے نہیں آ سکتی۔',
  'errors.field.asset_product_type_inherited': 'یہ والدین قسم سے آتا ہے۔ اسے وہاں تبدیل کریں۔',
  'errors.field.asset_product_type_not_found': 'فہرست سے پروڈکٹ کی قسم منتخب کریں۔',
  'errors.field.asset_product_type_too_deep': 'درخت زیادہ سے زیادہ {{max}} درجے گہرا ہو سکتا ہے۔',
  'errors.field.asset_quantity_positive': 'صفر سے زیادہ مقدار درج کریں۔',
  'errors.field.asset_salvage_above_cost': 'باقی قدر اثاثے کی لاگت سے زیادہ نہیں ہو سکتی۔',
  'errors.field.asset_serial_number_taken': 'اثاثہ {{asset}} کے پاس پہلے سے یہ سیریل نمبر ہے۔',
  'errors.field.asset_serial_taken': 'سیریل نمبر {{serial}} پہلے ہی کسی اور اثاثے کا ہے۔',
  'errors.field.asset_state_code_taken': 'کوئی اور حالت یہ کوڈ رکھتی ہے۔',
  'errors.field.asset_state_default_needed':
    'ہر کیٹیگری کو ایک طے شدہ حالت چاہیے۔ اس کے بجائے کسی اور حالت کو طے شدہ بنائیں۔',
  'errors.field.asset_state_not_found': 'فہرست سے حالتیں منتخب کریں۔',
  'errors.field.asset_state_system':
    'ادھار اور تلفی اس حالت پر انحصار کرتے ہیں، اس لیے اس کی کیٹیگری برقرار رہتی ہے۔',
  'errors.field.asset_stock_rule_target': 'یا تو پروڈکٹ کی قسم منتخب کریں یا پروڈکٹ۔',
  'errors.field.asset_tag_pattern_invalid':
    'کاؤنٹر {n} ایک بار، اس کے ساتھ کچھ متن کے ساتھ استعمال کریں، مثلاً AST-{n}۔',
  'errors.field.asset_tag_taken': 'اثاثہ {{asset}} کے پاس پہلے سے یہ ٹیگ ہے۔',
  'errors.field.asset_take_back_only': 'حالت صرف اثاثہ واپس لیتے وقت منتخب کی جا سکتی ہے۔',
  'errors.field.asset_take_back_state_not_allowed': 'اسٹاک میں یا مرمت میں والی حالت منتخب کریں۔',
  'errors.field.asset_type_not_consumable': 'قابلِ صرف پروڈکٹ کی قسم منتخب کریں۔',
  'errors.field.asset_wipe_certificate_not_clean':
    'اس فائل کی جانچ ابھی جاری ہے یا اسے روک دیا گیا ہے: جانچ مکمل ہونے کا انتظار کریں یا کوئی اور فائل اپ لوڈ کریں۔',
  'errors.field.asset_wipe_certificate_required':
    'سرٹیفکیٹ شامل کریں: اس طریقے کے لیے سرٹیفکیٹ ضروری ہے۔',
  'errors.field.asset_wipe_date_in_future': 'ڈیٹا مٹانے کی تاریخ آج کے بعد کی نہیں ہو سکتی۔',
  'errors.field.asset_wipe_note_required': 'بتائیں کہ کیا کیا گیا۔',
  'errors.field.asset_wipe_person_required': 'وہ شخص منتخب کریں جس نے ڈیٹا مٹایا۔',
  'errors.field.asset_wipe_vendor_required': 'وہ وینڈر منتخب کریں جس نے ڈیٹا مٹایا۔',
  'errors.field.assignment_from_identity_provider':
    'یہ رسائی گروپ میپنگ سے آتی ہے۔ یہ تب بدلتی ہے جب فرد کا گروپ بدلے، یا کوئی منتظم میپنگ ہٹا دے۔',
  'errors.field.assignment_test_field_unknown': 'یہ ایسی فیلڈ نہیں جو یہاں نئے ریکارڈ میں ہو۔',
  'errors.field.audience_principal_unknown': 'یہ سائٹ، شعبہ، گروپ، کردار یا شخص اب موجود نہیں۔',
  'errors.field.audience_rule_duplicate': 'یہ اصول پہلے ہی فہرست میں ہے۔',
  'errors.field.auto_close_needs_notifications':
    'خودکار بندش کے لیے درخواست گزاروں کو اطلاعات درکار ہیں: ابھی کوئی ذریعہ درخواست گزاروں کو حل کی اطلاع نہیں دے سکتا۔',
  'errors.field.automation_action_needs_manage':
    'یہ مرحلہ صرف وہ شامل کر سکتا ہے جو ساری آٹومیشن کا انتظام کرتا ہو، کیونکہ یہ اس قسم کے ریکارڈ سے باہر جا سکتا ہے۔',
  'errors.field.automation_field_sealed':
    'آٹومیشن یہ فیلڈ استعمال نہیں کر سکتی: اس کی قدریں مہر بند ہیں، اور اصول انہیں کھلا رکھے گا۔',
  'errors.field.before_acquired': 'میعاد ختم ہونے کی تاریخ حصول کی تاریخ سے پہلے ہے۔',
  'errors.field.before_publish': 'ختم کرنے کا وقت شائع کرنے کے بعد ہونا چاہیے۔',
  'errors.field.before_start': 'اختتام آغاز سے پہلے نہیں ہو سکتا۔',
  'errors.field.below_minimum': 'کم از کم {{min}} ہے۔',
  'errors.field.board_not_found': 'یہ مشاورتی بورڈ موجود نہیں۔',
  'errors.field.brand_image_svg':
    'SVG تصاویر قبول نہیں کی جاتیں کیونکہ ان میں اسکرپٹ ہو سکتے ہیں۔ PNG، JPEG، WebP یا ICO فائل استعمال کریں۔',
  'errors.field.brand_image_too_large': 'یہ تصویر بہت بڑی ہے: زیادہ سے زیادہ 5 MB اور 25 میگاپکسل۔',
  'errors.field.brand_image_too_small': 'یہ تصویر بہت چھوٹی ہے: ہر طرف کم از کم 16 پکسل۔',
  'errors.field.brand_image_unreadable':
    'یہ تصویر پڑھی نہیں جا سکی۔ PNG، JPEG، WebP یا ICO فائل استعمال کریں۔',
  'errors.field.breach_reason_required':
    'ایس ایل اے کی خلاف ورزی ہوئی: حل کرنے سے پہلے وجہ بتائیں۔',
  'errors.field.bucket_not_allowed':
    'صرف تاریخ والی فیلڈز کو دن، ہفتے یا مہینے کے مطابق گروپ کیا جا سکتا ہے۔',
  'errors.field.bucket_required':
    'تاریخوں کو گروپ کرنے کا طریقہ منتخب کریں: دن، ہفتہ، مہینہ، سہ ماہی، سال یا عمر۔',
  'errors.field.builtin_type_names': 'پہلے سے موجود قسم کے نام نہیں بدلتے۔',
  'errors.field.calendar_not_found': 'فہرست سے کیلنڈر منتخب کریں۔',
  'errors.field.cannot_link_itself': 'ریکارڈ کو خود سے منسلک نہیں کیا جا سکتا۔',
  'errors.field.cannot_merge_itself': 'کسی مسئلے کو خود میں ضم نہیں کیا جا سکتا۔',
  'errors.field.cannot_see_record':
    'یہ شخص یہ ریکارڈ نہیں دیکھ سکتا، اس لیے اسے فالو نہیں کر سکتا۔',
  'errors.field.catalog_item_limit_reached':
    'آپ اس کی حد کے اندر پہلے ہی درخواست کر چکے ہیں ({{days}} دنوں میں {{limit}}): {{earlier}} دیکھیں۔',
  'errors.field.catalog_item_limit_reached_unnamed':
    'یہ چیز اس وقت اس شخص کے لیے طلب نہیں کی جا سکتی۔',
  'errors.field.catalog_item_not_for_person':
    'یہ آئٹم اس شخص کے لیے دستیاب نہیں جس کے لیے آپ درخواست کر رہے ہیں۔',
  'errors.field.catalog_item_not_found': 'کیٹلاگ سے ایسا آئٹم منتخب کریں جو آپ کے لیے دستیاب ہو۔',
  'errors.field.catalog_item_not_requestable':
    'ایسی شائع شدہ سروس آئٹم منتخب کریں جس کی لوگ درخواست کر سکیں۔',
  'errors.field.catalog_too_deep': 'کیٹلاگ کیٹیگریز کے زیادہ سے زیادہ چار درجے ہو سکتے ہیں۔',
  'errors.field.category_disabled': 'یہ زمرہ اب استعمال میں نہیں۔',
  'errors.field.category_loop':
    'کوئی کیٹیگری خود اپنے اندر یا اپنی ذیلی کیٹیگری کے اندر نہیں رکھی جا سکتی۔',
  'errors.field.category_not_found': 'یہ زمرہ موجود نہیں۔',
  'errors.field.cell_does_not_match':
    'یہ خانہ رپورٹ کی گروپ بندیوں سے میل نہیں کھاتا۔ اسے رپورٹ سے دوبارہ کھولیں۔',
  'errors.field.certificate_key_mismatch': 'نجی کلید اس سرٹیفکیٹ کی نہیں ہے۔',
  'errors.field.certificate_not_valid_now':
    'سرٹیفکیٹ کی میعاد ختم ہو چکی ہے یا ابھی درست نہیں ہوا۔',
  'errors.field.certificate_unreadable':
    'سرٹیفکیٹ پڑھا نہیں جا سکا: اسے PEM فارمیٹ میں چسپاں کریں۔',
  'errors.field.certificate_wrong_host': 'سرٹیفکیٹ میں یہ ڈومین شامل نہیں ہے۔',
  'errors.field.chair_inactive': 'صدر کے طور پر کوئی فعال شخص چنیں۔',
  'errors.field.change_in_other_release': 'یہ تبدیلی پہلے ہی کھلی ریلیز {{release}} میں ہے۔',
  'errors.field.change_in_other_release_unseen':
    'یہ تبدیلی پہلے ہی ایک اور کھلی ریلیز میں ہے جسے آپ نہیں کھول سکتے۔',
  'errors.field.change_would_loop':
    'کوئی تبدیلی براہ راست یا دوسروں کے ذریعے اپنا ہی حصہ نہیں ہو سکتی۔',
  'errors.field.channel_reserved':
    'صرف فون یا بالمشافہ چنا جا سکتا ہے؛ دوسرے ذرائع خود بخود طے ہوتے ہیں۔',
  'errors.field.child_has_children':
    'اس واقعے کے اپنے ذیلی واقعات ہیں، اس لیے یہ ذیلی نہیں بن سکتا۔',
  'errors.field.choices_required': 'کم از کم ایک انتخاب شامل کریں۔',
  'errors.field.ci_not_linkable': 'آپ یہ کنفیگریشن آئٹم منسلک نہیں کر سکتے، یا یہ موجود نہیں۔',
  'errors.field.cmdb_ci_type_loop': 'کوئی قسم اپنے ہی نیچے نہیں ہو سکتی۔',
  'errors.field.cmdb_ci_type_too_deep': 'اقسام کا درخت یہاں مزید گہرا نہیں ہو سکتا۔',
  'errors.field.cmdb_import_ambiguous':
    'آپ کو نظر آنے والے ایک سے زیادہ کنفیگریشن آئٹمز کا یہ نام ہے۔ اس کا CI ID استعمال کریں۔',
  'errors.field.cmdb_import_ambiguous_state':
    'ایک سے زیادہ حالتوں کا یہ نام ہے: اس کا کوڈ استعمال کریں۔',
  'errors.field.cmdb_import_not_permitted': 'آپ یہ کنفیگریشن آئٹم نہیں بدل سکتے۔',
  'errors.field.cmdb_import_relationship_type_unknown': 'اس کوڈ کی کوئی تعلق کی قسم نہیں۔',
  'errors.field.cmdb_import_unknown_impact': 'کم، درمیانہ، زیادہ یا نازک استعمال کریں۔',
  'errors.field.cmdb_import_unknown_state': 'اس نام یا کوڈ کی کوئی حالت نہیں۔',
  'errors.field.cmdb_not_business_service': 'صرف بزنس سروس کے سبسکرائبر ہوتے ہیں۔',
  'errors.field.cmdb_relationship_not_allowed':
    'یہ تعلق کی قسم ان دو اقسام کے آئٹمز کو نہیں جوڑ سکتی۔',
  'errors.field.cmdb_relationship_self': 'کسی آئٹم کو خود سے نہیں جوڑا جا سکتا۔',
  'errors.field.cmdb_source_hand_first': 'یہاں ہاتھ سے کی گئی تبدیلیاں پہلے آنی چاہئیں۔',
  'errors.field.cmdb_source_order_incomplete': 'ہر ذریعہ ایک بار درج کریں۔',
  'errors.field.cmdb_source_too_many_overrides': 'بہت زیادہ خانوں کی اپنی ترتیب ہے۔',
  'errors.field.cmdb_source_unknown_attribute': 'CI کا ایسا کوئی خانہ نہیں۔',
  'errors.field.cmdb_sync_field_map_too_long': 'ایک اصول زیادہ سے زیادہ 50 خانے جوڑ سکتا ہے۔',
  'errors.field.cmdb_sync_field_not_syncable': 'اثاثے کے اس خانے کی مطابقت نہیں ہو سکتی۔',
  'errors.field.cmdb_sync_item_refused': 'اس اثاثے کے لیے CI محفوظ نہ ہو سکا۔',
  'errors.field.cmdb_sync_kind_mismatch': 'ان دونوں خانوں میں مختلف قسم کی قدریں ہیں۔',
  'errors.field.cmdb_sync_name_required': 'اثاثے کا وہ خانہ چنیں جو CI کو نام دے۔',
  'errors.field.cmdb_sync_target_unknown': 'مطابقت کا اصول CI کا یہ خانہ نہیں بھر سکتا۔',
  'errors.field.code_taken': 'یہ کوڈ پہلے سے استعمال میں ہے۔',
  'errors.field.column_not_sortable':
    'ریکارڈز کو اس کالم کے مطابق ترتیب نہیں دیا جا سکتا، کیونکہ اس میں کئی قدریں ہو سکتی ہیں۔',
  'errors.field.comment_required': 'تبصرہ شامل کریں: اس آئٹم کے لیے تبصرہ لازمی ہے۔',
  'errors.field.condition_not_supported': 'اس اجازت کے لیے ابھی قواعد دستیاب نہیں۔',
  'errors.field.confirm_name_mismatch': 'فیلڈ کا نام بالکل ویسا ہی لکھیں جیسا دکھایا گیا ہے۔',
  'errors.field.conflict_blocks':
    'روکنے والا ٹکراؤ تسلیم نہیں کیا جا سکتا۔ کوئی اور وقت چنیں، یا اجازت رکھنے والا وجہ کے ساتھ اسے آگے بڑھنے دے سکتا ہے۔',
  'errors.field.conflict_not_found': 'یہ ٹکراؤ اب موجود نہیں۔ فہرست موجودہ ٹکراؤ دکھاتی ہے۔',
  'errors.field.contract_auto_renew_fixed_only': 'صرف مقررہ مدت کا معاہدہ خود بخود تجدید ہوتا ہے۔',
  'errors.field.contract_end_before_start': 'اختتامی تاریخ آغاز کی تاریخ کے بعد ہونی چاہیے۔',
  'errors.field.contract_end_required': 'مقررہ مدت کے معاہدے کو اختتامی تاریخ درکار ہے۔',
  'errors.field.contract_line_call_outs_whole': 'کال آؤٹس پورے اعداد ہوتے ہیں۔',
  'errors.field.contract_line_entitlement_without_unit':
    'منتخب کریں کہ استحقاق کیا شمار کرتا ہے، یا مقدار خالی چھوڑیں۔',
  'errors.field.contract_line_work_full':
    'اس سطر پر پہلے ہی {{max}} واقعات ہیں، جو ایک سطر کی زیادہ سے زیادہ گنتی ہے۔ مزید کے لیے ایک اور سطر شامل کریں۔',
  'errors.field.contract_line_work_linked': 'یہ واقعہ پہلے سے اس سطر پر ہے۔',
  'errors.field.contract_line_work_not_found': 'ایسا واقعہ منتخب کریں جسے آپ کھول سکیں۔',
  'errors.field.contract_open_term_has_end':
    'غیر معینہ مدت کے معاہدے کی کوئی اختتامی تاریخ نہیں ہوتی۔',
  'errors.field.contract_parent_loop':
    'معاہدہ براہِ راست یا دوسروں کے ذریعے اپنا والد نہیں ہو سکتا۔',
  'errors.field.contract_reminder_days_range': 'ہر یاددہانی دنوں کی پوری تعداد ہے، 1 سے 3650 تک۔',
  'errors.field.contract_reminder_days_repeat': 'ہر پیشگی مدت صرف ایک بار۔',
  'errors.field.contract_reminders_count': '1 سے {{max}} تک یاددہانیاں مقرر کریں۔',
  'errors.field.contract_renewal_starts_early': 'نئی مدت موجودہ مدت کے آغاز کے بعد شروع ہوتی ہے۔',
  'errors.field.contract_type_built_in': 'بلٹ اِن قسم کا نام بدلا نہیں جا سکتا۔',
  'errors.field.contract_type_inactive': 'معاہدے کی یہ قسم غیر فعال ہے اور منتخب نہیں ہو سکتی۔',
  'errors.field.contract_type_name_too_long':
    'قسم کا نام زیادہ سے زیادہ {{max}} حروف کا ہو سکتا ہے۔',
  'errors.field.cost_centre_code_taken': 'کسی اور لاگت مرکز کا یہی کوڈ ہے۔',
  'errors.field.cost_centre_inactive': 'یہ لاگت مرکز بند ہے اور منتخب نہیں ہو سکتا۔',
  'errors.field.cost_centre_unknown': 'اس کوڈ یا نام کا کوئی لاگت مرکز نہیں۔ فہرست سے منتخب کریں۔',
  'errors.field.country_invalid': 'فہرست میں سے ملک چنیں۔',
  'errors.field.criteria_required': 'کم از کم ایک چیز بتائیں جسے اصول گزرنے دے۔',
  'errors.field.criteria_too_large': 'یہ اصول بہت کچھ بتاتا ہے۔ اسے چھوٹے اصولوں میں بانٹیں۔',
  'errors.field.criterion_invalid': 'یہ معیار درست نہیں۔',
  'errors.field.criterion_unknown': 'یہ اصول یہ معیار استعمال نہیں کر سکتا۔',
  'errors.field.currency_unknown': 'فہرست میں سے کرنسی چنیں۔',
  'errors.field.custom_field_scope_unknown': 'یہ قسم موجود نہیں (اب نہیں)۔',
  'errors.field.custom_field_scope_unsupported':
    'اس قسم کے ریکارڈ کی کوئی اقسام نہیں جن تک فیلڈ محدود کی جا سکے۔',
  'errors.field.custom_field_sensitive_unsupported':
    'اس قسم کے ریکارڈ کی فیلڈز کو حساس نشان زد نہیں کیا جا سکتا۔',
  'errors.field.dashboard_full':
    'یہ ڈیش بورڈ بھر چکا ہے ({{max}} ویجٹ)۔ ایک ہٹائیں یا دوسرا ڈیش بورڈ منتخب کریں۔',
  'errors.field.dashboard_not_shared':
    'کسی کردار کا ہوم صرف بلٹ اِن یا شیئر شدہ ڈیش بورڈ ہو سکتا ہے۔',
  'errors.field.date_format_unknown': 'فہرست میں سے تاریخ کی شکل چنیں۔',
  'errors.field.date_in_future': 'آج یا اس سے پہلے کی تاریخ چنیں۔',
  'errors.field.date_in_past': 'ابھی کے بعد کا وقت چنیں۔',
  'errors.field.days_out_of_range': '{{min}} سے {{max}} تک دنوں کی تعداد درج کریں۔',
  'errors.field.default_cannot_be_disabled':
    'ڈیفالٹ سانچہ بند نہیں ہو سکتا۔ پہلے کسی اور سانچے کو ڈیفالٹ بنائیں۔',
  'errors.field.default_cannot_be_inactive': 'ڈیفالٹ کو غیر فعال نہیں کیا جا سکتا۔',
  'errors.field.default_cannot_be_removed':
    'طے شدہ اصول ہٹایا نہیں جا سکتا۔ اس کے بجائے اسے بند کریں۔',
  'errors.field.default_language_not_offered':
    'پہلے سے طے شدہ زبان دستیاب زبانوں میں سے ہونی چاہیے۔',
  'errors.field.default_required':
    'ہمیشہ ایک ڈیفالٹ سانچہ ہوتا ہے۔ اس کے بجائے کسی اور سانچے کو ڈیفالٹ بنائیں۔',
  'errors.field.delegate_is_delegator': 'آپ منظوریاں خود کو تفویض نہیں کر سکتے۔',
  'errors.field.delegate_not_eligible':
    'یہ شخص منظوریاں نہیں لے سکتا: اسے فعال اور سائن ان کے قابل ہونا چاہیے۔',
  'errors.field.delegation_ended': 'یہ تفویض ختم ہو چکی ہے اور تبدیل نہیں ہو سکتی۔',
  'errors.field.delegation_overlaps': 'ایک اور تفویض پہلے ہی ان تاریخوں کا احاطہ کرتی ہے۔',
  'errors.field.delegation_reason_too_long': 'وجہ زیادہ سے زیادہ 500 حروف کی ہو سکتی ہے۔',
  'errors.field.delegation_too_long': 'تفویض زیادہ سے زیادہ 90 دن رہ سکتی ہے۔',
  'errors.field.department_not_found': 'کوئی فعال شعبہ منتخب کریں۔',
  'errors.field.dependency_loop':
    'کوئی کام خود اپنا انتظار نہیں کر سکتا، براہ راست یا دوسرے کاموں کے ذریعے۔',
  'errors.field.desk_not_found': 'کوئی فعال ڈیسک منتخب کریں۔',
  'errors.field.dimension_not_groupable':
    'متعدد انتخاب والی فیلڈز ابھی گروپ بندی کے لیے استعمال نہیں ہو سکتیں۔',
  'errors.field.disabled_cannot_be_default': 'ڈیفالٹ بنانے سے پہلے یہ سانچہ آن کریں۔',
  'errors.field.domain_invalid': 'help.example.com جیسا ڈومین نام درج کریں۔',
  'errors.field.domain_public_mail': 'عوامی ای میل ڈومین کسی ایک ادارے کا نہیں ہو سکتا۔',
  'errors.field.domain_public_suffix': 'یہ رجسٹری کا لاحقہ ہے، کسی ادارے کا ڈومین نہیں۔',
  'errors.field.domain_reserved': 'اس انسٹالیشن کے اپنے ڈومین کے پتے خودکار طور پر دیے جاتے ہیں۔',
  'errors.field.domain_single_label': 'پورا ڈومین درج کریں، جیسے example.com۔',
  'errors.field.domains_too_many': 'آپ ڈومینز کی حد تک پہنچ گئے ہیں۔',
  'errors.field.downtime_too_long': 'ڈاؤن ٹائم زیادہ سے زیادہ ایک سال کا ہو سکتا ہے۔',
  'errors.field.draft_not_values': 'مسودہ صرف فارم کی قدریں رکھتا ہے۔',
  'errors.field.draft_too_large': 'یہ مسودہ رکھنے کے لیے بہت بڑا ہے۔',
  'errors.field.due_in_past': 'مستقبل کا کوئی وقت منتخب کریں۔',
  'errors.field.duplicate': 'یہ پہلے سے استعمال میں ہے۔',
  'errors.field.duplicate_column': 'ہر کالم ایک بار درج کیا جا سکتا ہے۔',
  'errors.field.duplicate_dimension': 'یہ گروپ بندی پہلے سے استعمال میں ہے۔',
  'errors.field.duplicate_measure': 'ہر پیمانہ ایک ہی بار استعمال ہو سکتا ہے۔',
  'errors.field.duplicate_name': 'یہ نام پہلے سے استعمال میں ہے۔',
  'errors.field.duplicate_permission': 'یہ اجازت دو بار درج ہے۔',
  'errors.field.duplicate_sort_field': 'ترتیب میں ہر فیلڈ صرف ایک بار استعمال ہو سکتی ہے۔',
  'errors.field.duplicate_value': 'یہ ایک سے زیادہ بار درج ہے۔',
  'errors.field.duration_mismatch': 'دورانیہ آغاز اور اختتام کے اوقات سے میل نہیں کھاتا۔',
  'errors.field.email_invalid': 'name@example.com جیسا ای میل پتہ درج کریں۔',
  'errors.field.email_not_valid': 'ای میل پتہ درج کریں، جیسے name@example.com۔',
  'errors.field.email_required_for_sign_in':
    'سائن اِن کے لیے ای میل ضروری ہے۔ ای میل شامل کریں یا اس فرد کو رابطہ بنائیں۔',
  'errors.field.email_taken': 'یہ ای میل کوئی اور فرد استعمال کر رہا ہے۔',
  'errors.field.employee_id_taken': 'یہ ملازم آئی ڈی کسی اور فرد کی ہے۔',
  'errors.field.end_before_start': 'اختتامی تاریخ آغاز کی تاریخ سے پہلے ہے۔',
  'errors.field.end_or_duration_required': 'اختتامی وقت یا دورانیہ درج کریں۔',
  'errors.field.english_label_required': 'انگریزی نام ضروری ہے۔',
  'errors.field.english_required': 'کم از کم انگریزی نام دیں۔',
  'errors.field.english_text_required':
    'انگریزی متن شامل کریں: جہاں ترجمہ نہ ہو وہاں یہی دکھایا جاتا ہے۔',
  'errors.field.erasure_confirm_name_mismatch':
    'فرد کا نام بالکل ویسا ہی لکھیں جیسا دکھایا گیا ہے۔',
  'errors.field.erasure_keep_file_unknown': 'یہ فائل اس فرد نے اپ لوڈ نہیں کی۔',
  'errors.field.erasure_keep_files_too_many': 'زیادہ سے زیادہ {{max}} فائلیں رکھیں۔',
  'errors.field.erasure_keep_reason_required': 'یہ فائل رکھنے کی وجہ بتائیں۔',
  'errors.field.erasure_successor_is_person':
    'جس فرد کا ڈیٹا مٹایا جا رہا ہے اس کے علاوہ کسی اور کو منتخب کریں۔',
  'errors.field.erasure_successor_not_active': 'ذمہ داری سنبھالنے کے لیے کوئی فعال فرد منتخب کریں۔',
  'errors.field.exception_range_order': 'آخری دن پہلے دن کے برابر یا اس کے بعد ہونا چاہیے۔',
  'errors.field.exception_range_too_long':
    'مخصوص اوقات زیادہ سے زیادہ ایک سال پر محیط ہو سکتے ہیں۔',
  'errors.field.exception_ranges_overlap':
    'یہ تاریخیں اس کیلنڈر کے دوسرے مخصوص اوقات سے ٹکراتی ہیں۔ تاریخیں بدلیں یا دوسری مدت میں ترمیم کریں۔',
  'errors.field.expiry_before_review': 'ختم ہونے کی تاریخ جائزے کی تاریخ کے بعد ہونی چاہیے۔',
  'errors.field.fallback_fixed': 'ڈیفالٹ پالیسی ہمیشہ لاگو ہوتی ہے اور اس کی کوئی شرائط نہیں۔',
  'errors.field.field_always_required':
    'موضوع اور درخواست گزار ہمیشہ دکھائے جاتے ہیں اور لازمی ہیں۔',
  'errors.field.field_locked':
    'فارم کا ایک اصول اس فیلڈ کو مقفل کرتا ہے، اس لیے اسے یہاں نہیں بدلا جا سکتا۔',
  'errors.field.field_not_editable_by_requester': 'آپ یہاں یہ فیلڈ تبدیل نہیں کر سکتے۔',
  'errors.field.field_not_filterable_sealed':
    'یہ فیلڈ محفوظ شدہ حالت میں سیل ہے: اسے صرف عین قدر سے فلٹر کیا جا سکتا ہے (برابر ہے، ان میں سے ایک)، اور سیل یا کھولے جانے کے دوران نہیں۔',
  'errors.field.field_not_permitted':
    'آپ یہ فیلڈ استعمال نہیں کر سکتے: آپ کے کردار آپ کو اسے دیکھنے نہیں دیتے۔',
  'errors.field.field_not_ruleable': 'اس فیلڈ پر پابندی نہیں لگائی جا سکتی۔',
  'errors.field.field_not_settable': 'قاعدہ یہ فیلڈ مقرر نہیں کر سکتا۔',
  'errors.field.field_retired': 'یہ خانہ ریٹائر ہو چکا ہے اور نئی قدریں نہیں لیتا۔',
  'errors.field.field_set_twice': 'یہ فیلڈ قاعدے کے کسی اور عمل سے پہلے ہی مقرر ہے۔',
  'errors.field.fill_needs_see': 'درخواست گزار صرف وہی فیلڈ بھر سکتے ہیں جو وہ دیکھ سکیں۔',
  'errors.field.filter_too_deep': 'فلٹر میں بہت زیادہ اندرونی گروپ ہیں۔',
  'errors.field.filter_too_large': 'فلٹر بہت بڑا ہے۔',
  'errors.field.fixed_calendar_required': 'استعمال ہونے والا کیلنڈر منتخب کریں۔',
  'errors.field.fixed_calendar_unused': 'کیلنڈر صرف تب منتخب ہوتا ہے جب ماخذ مقررہ کیلنڈر ہو۔',
  'errors.field.flow_not_available': 'اس قسم کے ریکارڈ کی درج بمقابلہ حل شدہ رپورٹ دستیاب نہیں۔',
  'errors.field.flow_without_groupings': 'درج بمقابلہ حل شدہ رپورٹ میں گروپ بندی نہیں ہوتی۔',
  'errors.field.fulfiller_required': 'پہلے یہ درخواست کسی کو تفویض کریں تاکہ وہ اسے مکمل کرے۔',
  'errors.field.full_sla_off':
    'مسائل کے لیے صرف ہدف کی تاریخیں ہیں۔ جواب کے اہداف شامل کرنے کے لیے مسائل پر مکمل SLA آن کریں۔',
  'errors.field.group_dashboard_shared':
    'گروپ کا ڈیش بورڈ سب کے ساتھ شیئر نہیں ہو سکتا۔ پہلے اسے گروپ سے نکالیں۔',
  'errors.field.group_not_found': 'یہ گروپ موجود نہیں۔',
  'errors.field.group_not_yours': 'آپ اس گروپ کے رکن نہیں۔',
  'errors.field.group_required': 'چنیں کہ آپ کا کون سا گروپ اسے لے گا۔',
  'errors.field.half_day_single_date': 'صبح یا دوپہر کی چھٹی صرف ایک دن کی ہوتی ہے۔',
  'errors.field.handover_person_not_active': 'اثاثہ حوالے کرنے کے لیے کوئی فعال شخص منتخب کریں۔',
  'errors.field.hidden_cannot_be_required':
    'چھپی ہوئی فیلڈ لازمی نہیں ہو سکتی: اسے کوئی بھر نہیں سکے گا۔',
  'errors.field.hidden_required_needs_default':
    'چھپے لازمی فیلڈ کو ابتدائی قدر درکار ہے، ورنہ کوئی اسے بھر نہیں سکے گا۔',
  'errors.field.holiday_list_not_found': 'فہرست سے تعطیلات کی فہرستیں منتخب کریں۔',
  'errors.field.holiday_range_order': 'آخری دن پہلے دن کے برابر یا اس کے بعد ہونا چاہیے۔',
  'errors.field.holiday_range_too_long': 'ایک تعطیل زیادہ سے زیادہ ایک سال لمبی ہو سکتی ہے۔',
  'errors.field.host_name_invalid': 'صرف سرور کے نام لکھیں، جیسے mx.google.com۔',
  'errors.field.https_required': 'https:// والا پتہ استعمال کریں۔',
  'errors.field.ical_invalid': 'یہ iCalendar (.ics) فائل نہیں ہے۔',
  'errors.field.ical_not_utf8': 'یہ فائل ٹیکسٹ کیلنڈر فائل (UTF-8) نہیں ہے۔',
  'errors.field.ical_too_large': 'فائل 1 MB سے بڑی ہے۔',
  'errors.field.ical_too_many_lines': 'فائل میں 20,000 سے زیادہ سطریں ہیں۔',
  'errors.field.idp_groups_claim_invalid':
    'صرف حروف، ہندسے اور . _ : / - استعمال کریں، 128 حروف تک، sx_ سے شروع نہ ہو۔',
  'errors.field.idp_groups_claim_reserved':
    'یہ کلیم شخص کو ظاہر کرتا ہے، اس کے گروپ نہیں۔ وہ کلیم استعمال کریں جو گروپوں کی فہرست دیتا ہے، جیسے groups۔',
  'errors.field.idp_groups_saml_unsupported':
    'گروپس کی پیروی فی الحال صرف OpenID Connect سیٹ اپ کے ساتھ کام کرتی ہے۔',
  'errors.field.import_duplicate_in_file': 'یہی قدر پچھلی قطار میں ہے (قطار {{row}})۔',
  'errors.field.import_merge_target_needed': 'وہ ریکارڈ منتخب کریں جس پر یہ قطار لاگو ہو۔',
  'errors.field.import_not_mapped': 'اس فیلڈ کے لیے ایک کالم منتخب کریں۔',
  'errors.field.import_person_needed': 'یہ درآمد صرف کوئی شخص چلا سکتا ہے۔',
  'errors.field.import_pickup_folder_not_offered':
    'اپنے ایڈمنسٹریٹر کے سیٹ اپ کیے گئے فولڈرز میں سے ایک چنیں۔',
  'errors.field.import_pickup_no_credential': 'فولڈر سورس کوئی کریڈینشل استعمال نہیں کرتا۔',
  'errors.field.import_rest_match_key_required':
    'موجودہ ریکارڈز سے ملانے کا طریقہ منتخب کریں: REST سورس کو اس کی ضرورت ہے تاکہ دہرایا گیا رن کوئی ریکارڈ دو بار نہ بنائے۔',
  'errors.field.import_rest_query_not_allowed':
    'پتے میں صرف $select، $filter، $top (1 سے 1000)، $orderby اور $count ہو سکتے ہیں۔ باقی کچھ بھی، جیسے کلید یا دستخط، اسناد میں جاتا ہے۔',
  'errors.field.import_rest_setting_not_for_auth':
    'یہ ترتیب منتخب سائن ان طریقے پر لاگو نہیں ہوتی۔',
  'errors.field.import_review_no_serial': 'کوئی سیریل نمبر نہیں بتایا گیا',
  'errors.field.import_review_serial_name_conflict':
    'سیریل نمبر ایک اثاثے سے ملتا ہے لیکن نام کسی دوسرے اثاثے سے',
  'errors.field.import_source_credential_invalid': 'راز میں نئی سطر نہیں ہو سکتی۔',
  'errors.field.import_source_name_required': 'سورس کا نام درج کریں۔',
  'errors.field.import_source_schedule_range':
    'ایسا شیڈول چنیں جو گھنٹے میں ایک بار سے ہفتے میں ایک بار کے درمیان ہو۔',
  'errors.field.import_source_scope_too_large': 'اسکوپ بہت بڑا ہے۔ اسے مختصر اور سادہ رکھیں۔',
  'errors.field.import_source_setting_invalid': 'یہ قدر اجازت شدہ انتخاب میں سے نہیں ہے۔',
  'errors.field.import_source_setting_required': 'یہ بھریں۔',
  'errors.field.import_source_settings_not_allowed':
    'یہ سورس ابھی کوئی سیٹنگز نہیں لیتا۔ کوئی بھی خفیہ معلومات سورس کی اسناد میں رکھیں۔',
  'errors.field.import_source_url_invalid':
    'https:// سے شروع ہونے والا پتہ درج کریں، بغیر صارف نام، پاس ورڈ یا # والے حصے کے۔',
  'errors.field.import_source_url_query_not_allowed':
    '? کے بعد والا حصہ ہٹائیں۔ کسی بھی ٹوکن کے لیے اسناد استعمال کریں۔',
  'errors.field.import_target_unknown': 'اس قسم کے ریکارڈ یہاں امپورٹ نہیں کیے جا سکتے۔',
  'errors.field.incident_actual_only':
    'انسیڈنٹ اپنی وجہ سے ہونے والا ڈاؤن ٹائم درج کرتا ہے: صرف اصل اوقات۔',
  'errors.field.invalid_cell_key': 'یہ خانہ نہیں کھولا جا سکتا۔ اسے رپورٹ سے دوبارہ کھولیں۔',
  'errors.field.invalid_choice': 'یہ اجازت یافتہ قدروں میں سے نہیں ہے۔',
  'errors.field.invalid_code': 'حروف، اعداد، نقطے یا ڈیش استعمال کریں (زیادہ سے زیادہ 50)۔',
  'errors.field.invalid_colour': '#1677ff جیسا رنگ منتخب کریں۔',
  'errors.field.invalid_count': 'یہ تعداد بہت کم یا بہت زیادہ ہے۔',
  'errors.field.invalid_currency': 'تین حرفی کرنسی کوڈ استعمال کریں، جیسے USD یا PKR۔',
  'errors.field.invalid_date': 'تاریخ درج کریں۔',
  'errors.field.invalid_email': 'یہ پتے درست نہیں ہیں: {{addresses}}',
  'errors.field.invalid_group': 'گروپ میں کم از کم ایک شرط ہونی چاہیے۔',
  'errors.field.invalid_json': 'فلٹر درست نہیں ہے۔',
  'errors.field.invalid_key': 'خانے کو ایسا نام دیں جس میں کم از کم دو حروف یا ہندسے ہوں۔',
  'errors.field.invalid_language':
    'نام انگریزی، عربی اور اردو میں دیے جا سکتے ہیں، ہر ایک 200 حروف تک۔',
  'errors.field.invalid_network': '{{value}} کوئی IP پتہ یا رینج نہیں ہے۔',
  'errors.field.invalid_node': 'فلٹر کا یہ حصہ نہ شرط ہے نہ گروپ۔',
  'errors.field.invalid_number': 'عدد درج کریں۔',
  'errors.field.invalid_pattern': 'یہ پیٹرن درست ریگولر ایکسپریشن نہیں ہے۔',
  'errors.field.invalid_phone': 'فون نمبر درج کریں: ہندسے، خالی جگہیں، +، - اور قوسین۔',
  'errors.field.invalid_prefix': '2 سے 6 بڑے انگریزی حروف استعمال کریں۔',
  'errors.field.invalid_range': 'حد کا آغاز اس کے اختتام کے بعد ہے۔',
  'errors.field.invalid_sort': 'ترتیب کے لیے ایک سے تین فیلڈز منتخب کریں۔',
  'errors.field.invalid_tag': 'ٹیگ میں حروف، ہندسے، خالی جگہ، نقطے اور ڈیش ہو سکتے ہیں (40 تک)۔',
  'errors.field.invalid_text': 'متن درج کریں۔',
  'errors.field.invalid_type': 'یہ قدر غلط شکل میں ہے۔',
  'errors.field.invalid_value': 'یہ قدر درست نہیں۔',
  'errors.field.invalid_website': 'http:// یا https:// سے شروع ہونے والا ویب پتہ درج کریں۔',
  'errors.field.invitation_days_out_of_range': '{{min}} اور {{max}} دن کے درمیان رکھیں۔',
  'errors.field.invoice_due_before_received':
    'ادائیگی کی تاریخ وصولی کی تاریخ سے پہلے نہیں ہو سکتی۔',
  'errors.field.invoice_line_not_on_order': 'اس پرچیز آرڈر کی کوئی سطر منتخب کریں۔',
  'errors.field.invoice_line_twice': 'ہر سطر کا بل ایک انوائس میں ایک بار ہو سکتا ہے۔',
  'errors.field.invoice_no_lines': 'کم از کم ایک سطر کا بل بنائیں۔',
  'errors.field.invoice_number_taken': 'اس آرڈر پر اس نمبر کی انوائس پہلے سے موجود ہے۔',
  'errors.field.invoice_reminder_needs_due_date': 'یاد دہانی کے لیے ادائیگی کی تاریخ مقرر کریں۔',
  'errors.field.ip_allow_everything':
    '“{{entry}}” ہر پتے کی اجازت دے دے گا۔ سب کو اجازت دینے کے لیے فہرست خالی چھوڑیں۔',
  'errors.field.ip_allow_invalid':
    '“{{entry}}” کوئی پتہ یا رینج نہیں۔ 192.0.2.0/24 یا 2001:db8::/32 جیسی شکل استعمال کریں۔',
  'errors.field.ip_allow_locks_you_out':
    'یہ فہرست آپ کو باہر کر دے گی: آپ کا پتہ {{address}} اس میں نہیں۔ اسے، یا اسے شامل کرنے والی رینج، شامل کریں۔',
  'errors.field.ip_allow_too_many': 'زیادہ سے زیادہ {{max}} اندراجات استعمال کریں۔',
  'errors.field.is_you': 'آپ خود سے سوال نہیں پوچھ سکتے۔',
  'errors.field.kb_vote_comment_too_long': 'تبصرہ 1,000 حروف تک رکھیں۔',
  'errors.field.kb_vote_reason_for_no_only': 'وجہ صرف «نہیں» کے ساتھ دی جاتی ہے۔',
  'errors.field.kb_vote_reason_unknown': 'پیش کردہ وجوہات میں سے ایک منتخب کریں۔',
  'errors.field.key_cannot_change': 'خانے کا API نام تبدیل نہیں ہو سکتا۔',
  'errors.field.kind_changed':
    'اس سوال کی قسم بدل گئی ہے۔ پرانے جوابات پرانی قسم کے لیے دیے گئے تھے۔',
  'errors.field.languages_invalid': 'انگریزی ہمیشہ دستیاب ہے؛ عربی اور اردو میں سے بھی چنیں۔',
  'errors.field.last_breach_reason':
    'وجوہات پوچھے جانے کے دوران یہ آخری پیش کی جانے والی وجہ ہے: پہلے پوچھنا بند کریں، یا ایک اور شامل کریں۔',
  'errors.field.last_value': 'کم از کم ایک قدر استعمال میں رہنی چاہیے۔',
  'errors.field.level_does_nothing':
    'یہ درجہ نہ کسی کو بتاتا ہے نہ کچھ کرتا ہے۔ وصول کنندگان یا کوئی کارروائی شامل کریں۔',
  'errors.field.level_dropped':
    'یہ درجہ ہٹایا جا رہا ہے۔ پرانے جوابات میں یہ رہے گا، مگر نئے سروے اسے نہیں دیں گے۔',
  'errors.field.level_too_many_actions': 'ہر درجے کے لیے زیادہ سے زیادہ {{max}} کارروائیاں۔',
  'errors.field.level_too_many_recipients': 'ہر درجے کے لیے زیادہ سے زیادہ {{max}} وصول کنندگان۔',
  'errors.field.levels_same_moment': 'دو درجے ایک ہی وقت پر چلتے ہیں۔ ہر ایک کو اپنا وقت دیں۔',
  'errors.field.limited_template_for_requesters':
    'درخواست گزاروں کا سانچہ سب کے لیے ہے: اسے گروپوں تک محدود نہیں کیا جا سکتا۔',
  'errors.field.link_only_approvers':
    'صرف لنک سے منظوری کے لیے ہر منظور کنندہ ایک نامزد شخص ہونا چاہیے، یا درخواست گزار کا مینیجر، ان کا مینیجر یا شعبے کا سربراہ۔ منظور کنندگان بدلیں یا صرف لنک سے منظوری بند کریں۔',
  'errors.field.link_only_fulfilment_steps':
    'صرف لنک سے منظوری بند ہے کیونکہ اس آئٹم میں تکمیل کے کام ہیں۔ کوئی کام رسائی دے سکتا ہے یا اثاثہ حوالے کر سکتا ہے۔ کام ہٹائیں یا صرف لنک سے منظوری بند کریں۔',
  'errors.field.link_only_has_cost':
    'صرف لنک سے منظوری بند ہے کیونکہ اس آئٹم کی قیمت، اندرونی لاگت یا قیمت والا آپشن ہے۔ انہیں ہٹائیں یا صرف لنک سے منظوری بند کریں۔',
  'errors.field.link_only_not_service':
    'صرف لنک سے منظوری صرف سروس ریکویسٹ آئٹمز کے لیے ہے۔ اسے بند کریں۔',
  'errors.field.link_only_workflow':
    'صرف لنک سے منظوری بند ہے کیونکہ یہ آئٹم تکمیل کا ورک فلو چلاتا ہے جو رسائی دے سکتا ہے۔ ورک فلو ہٹائیں یا صرف لنک سے منظوری بند کریں۔',
  'errors.field.list_too_long': 'اس فہرست میں بہت زیادہ قدریں ہیں۔',
  'errors.field.logo_required': 'پہلے لوگو اپ لوڈ کریں۔',
  'errors.field.longer_than_a_month': 'ماہانہ وقت زیادہ سے زیادہ 28 دن کا ہو سکتا ہے۔',
  'errors.field.longer_than_a_week': 'ہفتہ وار ونڈو زیادہ سے زیادہ ایک ہفتے کی ہو سکتی ہے۔',
  'errors.field.mailbox_address_invalid': 'میل باکس کا ای میل پتہ درج کریں۔',
  'errors.field.mailbox_auth_model_unsupported': 'اس قسم کے میل باکس کے لیے دستیاب نہیں۔',
  'errors.field.mailbox_provider_results_graph_only':
    'صرف Microsoft 365 میل باکس Microsoft کے اپنے نتیجے پر اعتماد کر سکتا ہے۔',
  'errors.field.managed_by_directory': 'یہ فیلڈ آپ کی ڈائریکٹری رکھتی ہے۔ اسے وہیں تبدیل کریں۔',
  'errors.field.manager_loop':
    'یہ فرد پہلے ہی اس مینیجر کا مینیجر ہے (براہِ راست یا دوسروں کے ذریعے)۔',
  'errors.field.manager_not_changed':
    'اس فرد کا پہلے سے کوئی اور مینیجر ہے، اس لیے فائل والا مینیجر مقرر نہیں کیا گیا۔',
  'errors.field.mapping_exists': 'یہ گروپ پہلے ہی اس کردار یا سپورٹ گروپ سے منسلک ہے۔',
  'errors.field.mapping_grants_privileged_access':
    'اس سے SupportX کے باہر سے منتظم سطح کی رسائی ملے گی۔ پہلے گروپ میپنگ کی ترتیبات میں اس کی اجازت دیں۔',
  'errors.field.mapping_in_use_choice_required':
    'کچھ لوگوں کے پاس اس گروپ میپنگ کے ذریعے رسائی ہے۔ منتخب کریں کہ وہ اسے رکھیں یا ابھی کھو دیں۔',
  'errors.field.mapping_not_found': 'وہ گروپ میپنگ اب موجود نہیں۔',
  'errors.field.mapping_source_not_found': 'وہ ڈائریکٹری یا سنگل سائن آن سیٹ اپ اب موجود نہیں۔',
  'errors.field.matrix_incomplete': 'اثر اور فوریت کے ہر جوڑے کو ترجیح درکار ہے۔',
  'errors.field.matrix_needs_two_groupings':
    'میٹرکس کو دو گروپ بندیاں درکار ہیں: ایک قطاروں کے لیے اور ایک کالموں کے لیے۔',
  'errors.field.matrix_no_limit':
    'میٹرکس ہر قطار اور کالم دکھاتا ہے، اس لیے صرف سب سے اوپر والے نہیں رکھ سکتا۔',
  'errors.field.matrix_not_for_flow': 'فلو رپورٹ کو میٹرکس کے طور پر نہیں دکھایا جا سکتا۔',
  'errors.field.matrix_too_wide':
    'میٹرکس زیادہ سے زیادہ {{max}} کالم دکھاتا ہے۔ قطاریں اور کالم بدلیں، یا فلٹر محدود کریں۔',
  'errors.field.measure_not_available': 'یہ پیمانہ ابھی دستیاب نہیں۔',
  'errors.field.message_required': 'کم از کم انگریزی میں پیغام لکھیں۔',
  'errors.field.mfa_grace_out_of_range': '{{min}} اور {{max}} دن کے درمیان رکھیں۔',
  'errors.field.mfa_mode_invalid': 'بند، اختیاری یا لازمی منتخب کریں۔',
  'errors.field.mobile_invalid': 'پیغام انگریزی، عربی یا اردو میں لکھیں۔',
  'errors.field.mobile_limits_both':
    'موبائل سیشن کی دونوں حدیں مقرر کریں، یا ویب کی حدیں استعمال کرنے کے لیے دونوں خالی چھوڑیں۔',
  'errors.field.mobile_out_of_range': '1 سے 60 منٹ کے درمیان رکھیں۔',
  'errors.field.mobile_too_long': 'پیغام 500 حروف تک رکھیں۔',
  'errors.field.monitoring_base_url_insecure':
    'https:// والا پتہ استعمال کریں: API ٹوکن کبھی سادہ http پر نہیں بھیجا جاتا۔',
  'errors.field.monitoring_base_url_invalid':
    'MonetX کا پتا درج کریں، جیسے https://monetx.example.com۔',
  'errors.field.monitoring_kind_invalid': 'ہر MonetX قسم میں 1 سے 60 حروف ہوں۔',
  'errors.field.monitoring_kind_map_invalid': 'MonetX اقسام کی فہرست دیں اور ہر ایک کیا بنے گی۔',
  'errors.field.monitoring_kind_map_too_large': 'زیادہ سے زیادہ 100 اقسام جوڑی جا سکتی ہیں۔',
  'errors.field.monitoring_kind_not_lowercase': 'ہر MonetX قسم چھوٹے حروف میں لکھیں۔',
  'errors.field.monitoring_kind_target_unknown': 'موجود قسم منتخب کریں۔',
  'errors.field.monitoring_link_template_invalid':
    'اس کنکشن کے MonetX پر (اسی ہوسٹ اور پورٹ کے ساتھ) ایسا پتہ درج کریں جو https:// یا http:// سے شروع ہو، اس میں صارف نام نہ ہو، اور صرف دکھایا گیا پلیس ہولڈر ہو۔',
  'errors.field.monitoring_not_a_service_account': 'سروس اکاؤنٹ منتخب کریں۔',
  'errors.field.monitoring_policy_template_required':
    'پالیسی فعال کرنے سے پہلے واقعے کا سانچہ منتخب کریں۔',
  'errors.field.monitoring_service_account_rights':
    'سروس اکاؤنٹ کے پاس یہ اختیارات نہیں: {{rights}}۔',
  'errors.field.month_out_of_range': 'فہرست میں سے مہینہ چنیں۔',
  'errors.field.move_articles_first': 'اس موضوع میں ابھی مضامین ہیں۔ منتخب کریں کہ وہ کہاں جائیں۔',
  'errors.field.must_be_future': 'مستقبل کا کوئی وقت منتخب کریں۔',
  'errors.field.my_groups_in_records':
    'فہرست "میرے گروپ" استعمال نہیں کر سکتی۔ چارٹ استعمال کریں یا گروپ منتخب کریں۔',
  'errors.field.name_needs_letters': 'نام میں کم از کم ایک حرف یا ہندسہ استعمال کریں۔',
  'errors.field.name_required': 'نام درج کریں۔',
  'errors.field.name_taken': 'یہ نام پہلے سے استعمال میں ہے۔',
  'errors.field.needs_collapsible': 'صرف سمیٹا جانے والا حصہ بند حالت میں شروع ہو سکتا ہے۔',
  'errors.field.needs_scheduled_start': 'آغاز سے پہلے یاد دہانی کے لیے طے شدہ آغاز ضروری ہے۔',
  'errors.field.no_breach_reasons':
    'پہلے خلاف ورزی کی ایک وجہ شامل کریں: انتخاب کے لیے کوئی وجہ نہ ہو تو خلاف ورزی والے ریکارڈ حل نہیں ہو سکیں گے۔',
  'errors.field.no_default_allowed': 'اس فیلڈ کی ابتدائی قدر نہیں ہو سکتی۔',
  'errors.field.no_technician': 'اس درخواست پر ابھی کسی کو مقرر نہیں کیا گیا۔',
  'errors.field.not_a_business_service': 'ایسی کاروباری سروس منتخب کریں جو آپ دیکھ سکیں۔',
  'errors.field.not_a_field': 'اس قسم کے لیے یہ فیلڈ موجود نہیں۔',
  'errors.field.not_a_form_field': 'یہ فیلڈ فارم میں نہیں ہے۔',
  'errors.field.not_a_person_question':
    'اس فارم کا کوئی ایسا سوال چنیں جو کسی شخص کے بارے میں پوچھے۔',
  'errors.field.not_a_technician':
    'صرف وہی ٹیکنیشن جو مسائل پر کام کرتا ہے کسی مسئلے کی تفتیش کر سکتا ہے۔',
  'errors.field.not_allowed': 'یہ دوسری اقدار کے ساتھ اجازت شدہ نہیں۔',
  'errors.field.not_allowed_for_notes': 'نوٹس کے وصول کنندگان نہیں ہوتے۔',
  'errors.field.not_eligible': 'یہ شخص یا گروپ یہ کردار نہیں رکھ سکتا۔',
  'errors.field.not_for_personal': 'ذاتی سانچہ صرف آپ کا ہے، اس لیے اس کے گروپ نہیں ہوتے۔',
  'errors.field.not_for_replies': 'صرف حل کے سانچوں کی زمرہ جات ہوتی ہیں۔',
  'errors.field.not_for_this_status': 'یہ ترتیب صرف ان حالتوں کے لیے ہے جو کسی کا انتظار کرتی ہیں۔',
  'errors.field.not_found': 'یہ اب موجود نہیں۔',
  'errors.field.not_in_past': 'یہ وقت ماضی کا ہونا چاہیے۔',
  'errors.field.not_shown':
    'فارم کے اصول اس سوال کو چھپاتے ہیں، اس لیے اس کا جواب نہیں دیا جا سکتا۔',
  'errors.field.not_visible': 'ایسا منتخب کریں جو آپ دیکھ سکیں۔',
  'errors.field.note_too_long': 'نوٹ زیادہ سے زیادہ {{max}} حروف کا ہو سکتا ہے۔',
  'errors.field.notification_group_audience_unknown': 'اراکین یا سربراہ منتخب کریں۔',
  'errors.field.notification_group_event_unknown': 'یہ ایسا واقعہ نہیں جس کی گروپ سبسکرپشن لے سکے۔',
  'errors.field.number_already_used':
    'یہ نمبر پہلے ہی استعمال ہو چکا ہے۔ {{minimum}} یا اس سے زیادہ منتخب کریں۔',
  'errors.field.oauth_certificate_invalid':
    'سرٹیفکیٹ اور اس کی RSA پرائیویٹ کی، دونوں PEM میں چسپاں کریں۔',
  'errors.field.offset_too_large':
    'کوئی درجہ اپنے نقطۂ آغاز سے زیادہ سے زیادہ 30 کاروباری دن دور ہو سکتا ہے۔',
  'errors.field.one_day_required': 'ہفتے کا ایک دن منتخب کریں۔',
  'errors.field.one_rating_required': 'سروے میں ٹھیک ایک درجہ بندی کا سوال ہونا چاہیے۔',
  'errors.field.one_target_required': 'ایک کردار یا ایک سپورٹ گروپ منتخب کریں۔',
  'errors.field.operator_not_allowed': 'یہ موازنہ اس فیلڈ کے ساتھ استعمال نہیں ہو سکتا۔',
  'errors.field.order_incomplete': 'ترتیب بدلتے وقت فہرست بدل گئی۔ دوبارہ لوڈ کر کے پھر کوشش کریں۔',
  'errors.field.order_must_list_every_value':
    'اس دوران فہرست بدل گئی۔ ری لوڈ کر کے دوبارہ کوشش کریں۔',
  'errors.field.out_of_range': 'یہ عدد اجازت یافتہ حد سے باہر ہے۔',
  'errors.field.out_of_scope': 'یہ ریکارڈ اس درآمد کی تبدیلی کی حد سے باہر ہے۔',
  'errors.field.owner_not_allowed':
    'یہ شخص اعلانات کا انتظام نہیں کر سکتا، اس لیے مالک نہیں بن سکتا۔',
  'errors.field.parent_is_a_child': 'یہ واقعہ خود ذیلی ہے، اس لیے اس کے ذیلی واقعات نہیں ہو سکتے۔',
  'errors.field.parent_loop': 'اس سے یہ اپنا ہی والد بن جائے گا۔',
  'errors.field.password_breached': 'یہ پاس ورڈ ڈیٹا لیکس سے معلوم ہے۔ کوئی اور منتخب کریں۔',
  'errors.field.password_is_email': 'یہ آپ کا ای میل پتا نہیں ہونا چاہیے۔',
  'errors.field.password_is_username': 'یہ آپ کا یوزر نیم نہیں ہونا چاہیے۔',
  'errors.field.password_needs_digit': 'ایک ہندسہ شامل کریں۔',
  'errors.field.password_needs_lower': 'ایک چھوٹا لاطینی حرف شامل کریں۔',
  'errors.field.password_needs_special': 'کوئی علامت شامل کریں، جیسے ! یا #۔',
  'errors.field.password_needs_upper': 'ایک بڑا لاطینی حرف شامل کریں۔',
  'errors.field.password_policy_out_of_range': '{{min}} اور {{max}} کے درمیان رکھیں۔',
  'errors.field.password_rejected': 'یہ پاس ورڈ قبول نہیں ہوا۔ کوئی اور منتخب کریں۔',
  'errors.field.password_too_long': 'بہت لمبا: زیادہ سے زیادہ 128 حروف استعمال کریں۔',
  'errors.field.password_too_short': 'بہت چھوٹا: زیادہ حروف استعمال کریں۔',
  'errors.field.password_used_before': 'آپ یہ پاس ورڈ پہلے استعمال کر چکے ہیں۔ نیا منتخب کریں۔',
  'errors.field.pattern_mismatch': 'یہ قدر متوقع شکل میں نہیں ہے۔',
  'errors.field.pattern_too_complex':
    'یہ پیٹرن ایسے گروپ کو دہراتا ہے جو خود بھی دہرایا جاتا ہے، جس سے محفوظ کرنا بہت سست ہو سکتا ہے۔ اسے آسان کریں، مثلاً ([A-Z]+)+ کے بجائے [A-Z]+۔',
  'errors.field.period_time_invalid': 'اوقات HH:MM کی شکل میں درج کریں، 00:00 سے 24:00 تک۔',
  'errors.field.period_weekday_invalid': 'ہفتے کا کوئی دن منتخب کریں۔',
  'errors.field.periods_overlap':
    'کام کے دورانیے ایک دوسرے پر آ رہے ہیں۔ رات کا دورانیہ بھی اگلی صبح کے دورانیے سے پہلے ختم ہونا چاہیے۔',
  'errors.field.person_in_no_group':
    'یہ فرد کسی سپورٹ گروپ میں نہیں، اس لیے انہیں کچھ تفویض نہیں ہو سکتا۔',
  'errors.field.person_not_in_group': 'یہ فرد منتخب گروپ کے رکن نہیں۔',
  'errors.field.phone_not_valid': 'فون نمبر درج کریں: ہندسے، خالی جگہ، +، - اور قوسین۔',
  'errors.field.plain_connection_refused':
    'بغیر انکرپشن کنکشن رد کیا جاتا ہے جب تک آپ اجازت نہ دیں۔',
  'errors.field.plan_waits_in_a_loop':
    'یہ مراحل ایک دوسرے کے منتظر ہیں، اس لیے کوئی شروع نہیں ہو سکتا۔',
  'errors.field.po_padding_range': '0 سے 8 ہندسوں کے درمیان منتخب کریں۔',
  'errors.field.po_prefix_invalid': '2 سے 6 بڑے انگریزی حروف استعمال کریں، جیسے PO۔',
  'errors.field.po_restart_needs_year':
    "پہلے 'ہر سال نئے سرے سے' بند کریں۔ سال کے بغیر نمبر دہرائے جائیں گے۔",
  'errors.field.port_not_allowed': 'میل پورٹ استعمال کریں: 993 (TLS) یا 143۔',
  'errors.field.private_key_unreadable':
    'نجی کلید پڑھی نہیں جا سکی: اسے غیر خفیہ PEM فارمیٹ میں چسپاں کریں۔',
  'errors.field.purchase_order_contract_vendor': 'اس آرڈر کے فروش کنندہ کا معاہدہ منتخب کریں۔',
  'errors.field.quantity_over_max': 'آپ زیادہ سے زیادہ {{max}} مانگ سکتے ہیں۔',
  'errors.field.question_too_long': 'سوال زیادہ سے زیادہ 2,000 حروف کا ہو سکتا ہے۔',
  'errors.field.quick_sign_in_not_qa_tenant':
    'فوری سائن اِن صرف QA ٹیننٹ کے لیے آن ہو سکتا ہے۔ یہ ٹیننٹ اس انسٹالیشن کی غیر پروڈکشن ٹیننٹس کی فہرست میں نہیں ہے۔',
  'errors.field.range_end_before_start': 'اختتام آغاز کے بعد ہونا چاہیے۔',
  'errors.field.read_category_unknown': 'اس قسم کی پڑھائی لاگ نہیں کی جا سکتی۔',
  'errors.field.read_only': 'یہ فیلڈ یہاں تبدیل نہیں ہو سکتی۔',
  'errors.field.read_only_in_stage': 'موجودہ مرحلے میں یہ فیلڈ بدلی نہیں جا سکتی۔',
  'errors.field.reason_required': 'وجہ بتائیں۔',
  'errors.field.reassign_group_required':
    'یہ فرد کئی گروپوں میں ہیں: وہ گروپ چنیں جس میں ریکارڈ جائے گا۔',
  'errors.field.receipt_no_lines': 'وصول کرنے کے لیے کم از کم ایک سطر شامل کریں۔',
  'errors.field.receipt_not_asset_product':
    'اس لائن کی پروڈکٹ اب اثاثہ پروڈکٹ نہیں رہی، اس لیے اس سے اثاثہ نہیں بنایا جا سکتا۔',
  'errors.field.receipt_not_consumable':
    'اس لائن کا استعمالی سامان اب موجود نہیں، اس لیے اس کا اسٹاک وصول نہیں کیا جا سکتا۔',
  'errors.field.receipt_serial_repeated': 'یہ سیریل نمبر اس ترسیل میں پہلے سے موجود ہے۔',
  'errors.field.receipt_serials_more_than_units': 'سیریل نمبر وصول شدہ اکائیوں سے زیادہ ہیں۔',
  'errors.field.receipt_site_required':
    'وہ سائٹ منتخب کریں جہاں سامان وصول ہوا: اسٹاک ہر سائٹ کے لیے الگ رکھا جاتا ہے۔',
  'errors.field.receipt_too_many_assets':
    'ایک وقت میں زیادہ سے زیادہ {{max}} اثاثے وصول کریں؛ باقی کسی اور رسید میں لیں۔',
  'errors.field.receive_more_than_open': 'اس سطر پر صرف {{open}} باقی ہیں۔',
  'errors.field.recipient_shape': 'اس وصول کنندہ کے لیے شخص یا گروپ منتخب کریں۔',
  'errors.field.recipients_required': 'کم از کم ایک شخص یا گروپ منتخب کریں۔',
  'errors.field.record_closed': 'بند واقعات کو مرکزی یا ذیلی کے طور پر نہیں جوڑا جا سکتا۔',
  'errors.field.record_not_found': 'آپ کے دیکھنے کے قابل کسی ریکارڈ کی یہ شناخت نہیں۔',
  'errors.field.replies_are_public':
    'جوابات ٹیم سے باہر کے لوگوں کو جاتے ہیں، اس لیے وہ ہمیشہ عوامی ہوتے ہیں۔',
  'errors.field.report_footer_one_line': 'فوٹر ایک ہی سطر میں رکھیں۔',
  'errors.field.report_footer_too_long': 'فوٹر زیادہ سے زیادہ {{max}} حروف کا ہو سکتا ہے۔',
  'errors.field.report_not_found': 'یہ رپورٹ موجود نہیں یا آپ کے ساتھ شیئر نہیں۔',
  'errors.field.requester_always_needed':
    'درخواست گزار موضوع اور درخواست گزار ہمیشہ دیکھتے اور بھرتے ہیں۔',
  'errors.field.requester_audience_empty':
    'درخواست دہندگان کا کم از کم ایک گروپ، سائٹ یا شعبہ منتخب کریں۔',
  'errors.field.requester_only': 'یہ کوڈ صرف درخواست گزار کی تصدیق سے لگتا ہے۔',
  'errors.field.required': 'یہ خانہ ضروری ہے۔',
  'errors.field.required_for_known_error':
    'معلوم خرابی نشان زد کرنے سے پہلے عارضی حل یا بنیادی وجہ لکھیں۔',
  'errors.field.required_for_move': 'منتقلی سے پہلے یہ بھریں۔',
  'errors.field.required_to_close': 'بند کرنے سے پہلے درکار ہے۔',
  'errors.field.required_to_confirm_cause': 'تصدیق سے پہلے بنیادی وجہ لکھیں۔',
  'errors.field.required_to_leave_stage': 'اس مرحلے سے نکلنے سے پہلے یہ بھریں۔',
  'errors.field.required_to_resolve': 'حل کرنے سے پہلے درکار ہے۔',
  'errors.field.review_date_past': 'آج یا بعد کی تاریخ منتخب کریں۔',
  'errors.field.review_required_to_close': 'ریلیز بند کرنے سے پہلے اس کا جائزہ مکمل کریں۔',
  'errors.field.role_disabled': 'یہ کردار ختم کیا جا چکا ہے: کسی نئے کو نہیں دیا جا سکتا۔',
  'errors.field.role_held_by_record':
    'یہ کردار ریکارڈ کے اپنے فیلڈ سے آتا ہے۔ اسے تفصیلات کے پینل میں بدلیں۔',
  'errors.field.row_conflict':
    'یہ قطار ایک موجودہ کنفیگریشن آئٹم سے ٹکراتی ہے، اس لیے شامل نہیں کی گئی۔',
  'errors.field.rule_too_deep': 'شرطیں زیادہ سے زیادہ تین سطحوں تک ایک دوسرے کے اندر ہو سکتی ہیں۔',
  'errors.field.same_as_resolution_update_only':
    'صرف اپ ڈیٹ ہدف ہی حل کے ہدف کا کیلنڈر استعمال کر سکتا ہے۔',
  'errors.field.same_folder': 'اس کی رپورٹس کے لیے کوئی دوسرا فولڈر منتخب کریں۔',
  'errors.field.schedule_never_runs': 'ان تاریخوں کے ساتھ شیڈول کبھی نہیں چلے گا۔',
  'errors.field.scope_not_allowed': 'یہ دائرہ اس اجازت کے لیے دستیاب نہیں۔',
  'errors.field.sealed_filter_needs_post':
    'یہ فیلڈ محفوظ ہے، اس لیے اس پر فلٹر صرف فہرست کے اندر ہو سکتا ہے، کسی لنک میں نہیں۔',
  'errors.field.service_account_owner_invalid': 'مالک کے طور پر کوئی فعال ٹیکنیشن منتخب کریں۔',
  'errors.field.session_absolute_out_of_range':
    'کم از کم غیرفعالی کی مہلت جتنا اور زیادہ سے زیادہ {{max}} گھنٹے رکھیں۔',
  'errors.field.session_idle_out_of_range': '{{min}} سے {{max}} منٹ کے درمیان رکھیں۔',
  'errors.field.share_duplicate': 'یہ پہلے ہی ان کے ساتھ شیئر ہے۔',
  'errors.field.share_everyone_view_only': 'سب صرف ڈیش بورڈ دیکھ سکتے ہیں، ترمیم نہیں کر سکتے۔',
  'errors.field.share_principal_mismatch': 'چنیں کہ کس کے ساتھ شیئر کرنا ہے۔',
  'errors.field.share_principal_unknown':
    'یہ کردار، گروپ یا شخص اب موجود نہیں، یا کنسول نہیں کھول سکتا۔',
  'errors.field.siem_cert_and_key_together': 'کلائنٹ سرٹیفکیٹ اور اس کی کلید ایک ساتھ دیں۔',
  'errors.field.siem_kind_fixed': 'بھیجنے کا طریقہ نہیں بدل سکتا؛ اس کے بجائے نئی منزل شامل کریں۔',
  'errors.field.siem_pem_invalid': 'یہ قابلِ استعمال سرٹیفکیٹ یا کلید (PEM) نہیں۔',
  'errors.field.siem_port_not_allowed': 'TLS پر Syslog کا پورٹ استعمال کریں: 6514، 1514 یا 10514۔',
  'errors.field.siem_secret_webhook_only': 'دستخطی راز صرف ویب ہک کا ہوتا ہے۔',
  'errors.field.siem_webhook_https_only': 'ویب ہک ہمیشہ HTTPS پر بھیجا جاتا ہے۔',
  'errors.field.siem_webhook_json_only': 'ویب ہک صرف JSON بھیجتا ہے۔',
  'errors.field.site_inactive': 'یہ سائٹ غیر فعال ہے۔ فعال سائٹ منتخب کریں۔',
  'errors.field.site_network_invalid':
    '10.1.0.0/16 جیسی رینج درج کریں (ہوسٹ والا حصہ صفر ہو)، یا ایک ایڈریس۔',
  'errors.field.site_network_too_many': 'زیادہ سے زیادہ {{max}} رینجز منسلک کی جا سکتی ہیں۔',
  'errors.field.site_not_found': 'یہ مقام موجود نہیں۔',
  'errors.field.sla_test_field_unknown': 'یہ ایسی فیلڈ نہیں جسے SLA کی شرائط استعمال کر سکیں۔',
  'errors.field.sla_test_value_invalid': 'یہ قدر اس فیلڈ کے لیے درست نہیں۔',
  'errors.field.software_allocation_one_target': 'تنصیب یا فرد میں سے ایک منتخب کریں، دونوں نہیں۔',
  'errors.field.software_installation_uninstalled':
    'یہ سافٹ ویئر ان انسٹال ہو چکا ہے، اس لیے اس کے لیے لائسنس مختص نہیں ہو سکتا۔',
  'errors.field.software_licence_expired':
    'اس لائسنس کی میعاد ختم ہو چکی ہے، اس لیے اسے مختص نہیں کیا جا سکتا۔',
  'errors.field.software_licence_line_no_title':
    'یہ خریداری آرڈر لائن کسی سافٹ ویئر کا نام نہیں بتاتی۔',
  'errors.field.software_licence_line_not_software':
    'یہ خریداری آرڈر لائن سافٹ ویئر کے لیے نہیں ہے۔',
  'errors.field.software_licence_line_other_title':
    'یہ خریداری آرڈر لائن کسی دوسرے سافٹ ویئر کے لیے ہے۔',
  'errors.field.software_licence_other_title': 'یہ لائسنس کسی اور سافٹ ویئر کے لیے ہے۔',
  'errors.field.software_licence_renew_date_required':
    'اس لائسنس کی تجدید کی کوئی مدت نہیں: نئی اختتامی تاریخ چنیں۔',
  'errors.field.software_licence_renew_not_later': 'موجودہ اختتامی تاریخ کے بعد کی تاریخ چنیں۔',
  'errors.field.software_licence_title_gone':
    'یہ سافٹ ویئر ہٹا دیا گیا ہے، اس لیے اس کا لائسنس وصول نہیں کیا جا سکتا۔',
  'errors.field.software_licence_wrong_target':
    'اس لائسنس کی قسم دوسرے طریقے سے گنی جاتی ہے: کمپیوٹر یا افراد۔',
  'errors.field.software_suite_in_suite': 'سوئٹ میں دوسرا سوئٹ نہیں ہو سکتا۔',
  'errors.field.sso_certificate_expired':
    'سرٹیفکیٹ کی میعاد ختم ہو چکی ہے۔ شناخت فراہم کنندہ سے نیا لیں۔',
  'errors.field.sso_certificate_missing': 'میٹا ڈیٹا میں دستخطی سرٹیفکیٹ نہیں ہے۔',
  'errors.field.sso_certificate_required': 'شناخت فراہم کنندہ کا دستخطی سرٹیفکیٹ چسپاں کریں۔',
  'errors.field.sso_certificate_unreadable':
    'سرٹیفکیٹ پڑھا نہیں جا سکا: اسے PEM صورت میں چسپاں کریں۔',
  'errors.field.sso_client_id_required': 'کلائنٹ آئی ڈی درج کریں۔',
  'errors.field.sso_client_rejected':
    'شناخت فراہم کنندہ نے یہ کلائنٹ آئی ڈی اور سیکرٹ قبول نہیں کیے۔',
  'errors.field.sso_client_secret_masked':
    'یہ محفوظ راز کی چھپی ہوئی شکل ہے، نیا راز نہیں۔ محفوظ راز رکھنے کے لیے خانہ خالی چھوڑیں، یا نیا راز درج کریں۔',
  'errors.field.sso_client_secret_required': 'کلائنٹ سیکرٹ درج کریں۔',
  'errors.field.sso_discovery_invalid': 'یہ پتا OpenID Connect جاری کنندہ کی طرح جواب نہیں دیتا۔',
  'errors.field.sso_discovery_unreachable': 'SupportX اس جاری کنندہ تک نہیں پہنچ سکا۔ پتا جانچیں۔',
  // WP-039 identity: Admin > Sign-in and security
  'errors.field.sso_domain_in_use':
    '{{domain}} آپ کے کسی اور سنگل سائن آن سیٹ اپ میں استعمال ہو رہا ہے۔',
  'errors.field.sso_domain_invalid': '{{domain}} ڈومین کا نام نہیں، جیسے example.com۔',
  'errors.field.sso_domain_public':
    '{{domain}} عوامی میل سروس ہے اور سنگل سائن آن کے لیے استعمال نہیں ہو سکتی۔',
  'errors.field.sso_domain_required': 'کم از کم ایک ای میل ڈومین شامل کریں۔',
  'errors.field.sso_domain_taken': 'ان میں سے ایک ڈومین کسی اور تنظیم کے پاس ہے۔',
  'errors.field.sso_domain_unverified':
    'سنگل سائن آن کے استعمال سے پہلے ثابت کریں کہ {{domain}} آپ کی تنظیم کا ہے۔',
  'errors.field.sso_domains_too_many': 'زیادہ سے زیادہ {{max}} ڈومین رکھیں۔',
  'errors.field.sso_issuer_mismatch':
    'یہ پتا کسی اور جاری کنندہ کا نام دیتا ہے۔ جاری کنندہ کا عین پتا استعمال کریں۔',
  'errors.field.sso_issuer_required': 'جاری کنندہ کا پتا درج کریں۔',
  'errors.field.sso_metadata_required':
    'میٹا ڈیٹا اپ لوڈ کریں، اس کا پتا دیں، یا سائن اِن کا پتا بھریں۔',
  'errors.field.sso_metadata_unreachable': 'SupportX اس پتے سے میٹا ڈیٹا نہیں لا سکا۔',
  'errors.field.sso_metadata_unreadable': 'یہ فائل قابلِ مطالعہ SAML میٹا ڈیٹا نہیں۔',
  'errors.field.sso_name_length': '1 سے {{max}} حروف رکھیں۔',
  'errors.field.sso_protocol_fixed':
    'سیٹ اپ اپنا پروٹوکول برقرار رکھتا ہے۔ اس کے بجائے نیا شامل کریں۔',
  'errors.field.sso_sign_in_url_missing': 'میٹا ڈیٹا میں سائن اِن کا پتا نہیں ہے۔',
  'errors.field.sso_url_invalid': 'مکمل پتا درج کریں جو https:// سے شروع ہو۔',
  'errors.field.stage_not_open':
    'منظور کنندگان صرف اسی مرحلے میں شامل کیے جا سکتے ہیں جو ابھی زیرِ انتظار ہو۔',
  'errors.field.support_email_domain_not_allowed':
    'سپورٹ انجینئرز کو Extravis کے کسی اجازت یافتہ ڈومین کا پتہ استعمال کرنا ہوگا۔',
  'errors.field.support_email_invalid': 'ایک ای میل پتہ درج کریں۔',
  'errors.field.support_grant_length':
    'رسائی کل ملا کر 1 گھنٹے سے 72 گھنٹے تک رہتی ہے، توسیع سمیت۔',
  'errors.field.support_grants_limit':
    'ایک وقت میں زیادہ سے زیادہ تین سپورٹ رسائیاں کھلی رہ سکتی ہیں۔ پہلے ایک ختم کریں۔',
  'errors.field.support_ip_list_too_long': 'زیادہ سے زیادہ 20 پتے یا رینجز درج کریں۔',
  'errors.field.support_text_too_long': 'یہ بہت طویل ہے۔',
  'errors.field.survey_dates_whole_weeks':
    'گمنام سروے کے نتائج صرف مکمل ہو چکے ہفتے شمار کرتے ہیں: تاریخوں کو پچھلے ہفتے، اس مہینے یا پچھلے مہینے سے فلٹر کریں، اور ہفتے، مہینے، سہ ماہی یا سال کے لحاظ سے گروپ کریں۔ یہ ہفتہ ختم ہونے کے بعد دکھائی دے گا۔',
  'errors.field.survey_definition_conflict':
    'ایک اور فعال سروے پہلے ہی اس قسم کے ریکارڈ کے لیے ہے۔',
  'errors.field.survey_filter_limited':
    'گمنام سروے کے نتائج کی رپورٹیں صرف ایک سروے اور تاریخ کے مطابق فلٹر ہوتی ہیں۔',
  'errors.field.survey_one_grouping':
    'گمنام سروے کے نتائج کی رپورٹوں میں ایک ہی گروپ بندی ہوتی ہے، تاکہ دو رپورٹوں کا موازنہ کر کے کوئی چھپا گروپ ظاہر نہ ہو۔',
  'errors.field.survey_one_required':
    'ایک سروے منتخب کریں: گمنام سروے کے نتائج کی رپورٹیں ایک وقت میں ایک ہی سروے کا احاطہ کرتی ہیں۔',
  'errors.field.system_calendar_fixed':
    'چوبیس گھنٹے ہمیشہ ہر گھنٹہ گنتا ہے۔ صرف اس کا نام بدلا جا سکتا ہے۔',
  'errors.field.system_only': 'یہ کوڈ صرف منظوری کے مسترد ہونے پر لگتا ہے۔',
  'errors.field.target_amount_invalid': '1 سے 100,000 تک کا پورا عدد درج کریں۔',
  'errors.field.target_duplicate': 'اس ترجیح کے لیے یہ ہدف پہلے سے مقرر ہے۔',
  'errors.field.task_field_required': 'کام مکمل کرنے سے پہلے یہ بھریں۔',
  'errors.field.technician_audience_empty': 'تمام تکنیکی ماہرین یا کم از کم ایک گروپ منتخب کریں۔',
  'errors.field.technician_not_allowed': 'یہ شخص ان ریکارڈز پر کام نہیں کر سکتا۔',
  'errors.field.technician_not_in_group': 'یہ ٹیکنیشن منتخب گروپ کا رکن نہیں۔',
  'errors.field.template_arithmetic_not_allowed':
    'ٹیمپلیٹ حساب نہیں کر سکتے۔ فہرست کی قدریں جیسی ہیں ویسی استعمال کریں۔',
  'errors.field.template_call_not_allowed':
    'ٹیمپلیٹ فنکشن نہیں چلا سکتے۔ فہرست کی قدریں جیسی ہیں ویسی استعمال کریں۔',
  'errors.field.template_disabled': 'یہ سانچہ بند کر دیا گیا ہے۔ کوئی اور سانچہ منتخب کریں۔',
  'errors.field.template_dynamic_key':
    'فہرست میں سے قدر استعمال کریں، پیغام لکھتے وقت چنی گئی قدر نہیں۔',
  'errors.field.template_filter_not_allowed': 'ٹیمپلیٹس میں {{filter}} فلٹر کی اجازت نہیں۔',
  'errors.field.template_format_not_allowed':
    'ٹیمپلیٹ % سے متن فارمیٹ نہیں کر سکتے۔ اس کے بجائے قدر کے گرد متن لکھیں۔',
  'errors.field.template_loop_too_deep':
    'فہرستوں کے اندر فہرستیں زیادہ سے زیادہ {{max}} درجے گہری ہو سکتی ہیں۔',
  'errors.field.template_not_found': 'یہ سانچہ اب موجود نہیں۔ کوئی اور منتخب کریں۔',
  'errors.field.template_not_offered': 'یہ سانچہ آپ کے لیے دستیاب نہیں۔ کوئی اور سانچہ منتخب کریں۔',
  'errors.field.template_private_name':
    '{{name}} ٹیمپلیٹ میں استعمال نہیں ہو سکتا۔ فہرست میں سے کوئی قدر چنیں۔',
  'errors.field.template_syntax':
    'ٹیمپلیٹ کی لائن {{line}} میں غلطی ہے۔ وہاں بریکٹ اور ٹیگ دیکھیں۔',
  'errors.field.template_tag_not_allowed': 'ٹیمپلیٹس میں {{tag}} بلاک کی اجازت نہیں۔',
  'errors.field.template_variable_unknown':
    '{{variable}} اس اطلاع کی کوئی قدر نہیں۔ فہرست میں سے ایک چنیں۔',
  'errors.field.time_format_unknown': '24 گھنٹے یا 12 گھنٹے کا وقت چنیں۔',
  'errors.field.time_zone_unknown': 'فہرست میں سے ٹائم زون چنیں۔',
  'errors.field.timezone_required': 'ٹائم زون شامل کریں۔',
  'errors.field.title_required': 'عنوان درج کریں۔',
  'errors.field.too_deep': 'زمروں کی زیادہ سے زیادہ تین سطحیں ہیں۔',
  'errors.field.too_long': 'یہ بہت لمبا ہے۔',
  'errors.field.too_many': 'وصول کنندگان بہت زیادہ ہیں۔',
  'errors.field.too_many_actions': 'ایک قاعدے میں زیادہ سے زیادہ {{max}} عمل ہو سکتے ہیں۔',
  'errors.field.too_many_addresses': 'زیادہ سے زیادہ 20 پتوں کو باخبر رکھیں۔',
  'errors.field.too_many_approvers': 'ایک مرحلے میں زیادہ سے زیادہ 10 منظور کنندگان ہو سکتے ہیں۔',
  'errors.field.too_many_assets': 'ایک ریکارڈ میں زیادہ سے زیادہ {{max}} اثاثے ہو سکتے ہیں۔',
  'errors.field.too_many_categories':
    'کوئی آئٹم زیادہ سے زیادہ پانچ دیگر کیٹیگریز میں بھی دکھایا جا سکتا ہے۔',
  'errors.field.too_many_cis': 'ایک ریکارڈ میں زیادہ سے زیادہ {{max}} کنفیگریشن آئٹمز ہو سکتے ہیں۔',
  'errors.field.too_many_conditions': 'شرائط بہت زیادہ ہیں۔',
  'errors.field.too_many_copies': 'ایک وقت میں 1 سے {{max}} نقول بنائیں۔',
  'errors.field.too_many_decimals': 'زیادہ سے زیادہ {{max}} اعشاری مقامات استعمال کریں۔',
  'errors.field.too_many_items': 'اندراجات بہت زیادہ ہیں۔',
  'errors.field.too_many_keys': 'ایک لائسنس میں زیادہ سے زیادہ 20 کیز ہو سکتی ہیں۔',
  'errors.field.too_many_keywords': 'ہر زبان میں زیادہ سے زیادہ 20 کلیدی الفاظ استعمال کریں۔',
  'errors.field.too_many_levels': 'ہر ہدف کے لیے زیادہ سے زیادہ {{max}} ایسکلیشن درجے۔',
  'errors.field.too_many_options': 'ایک سوال میں زیادہ سے زیادہ 50 انتخاب ہو سکتے ہیں۔',
  'errors.field.too_many_questions': 'فارم میں زیادہ سے زیادہ 30 سوال ہو سکتے ہیں۔',
  'errors.field.too_many_recipients': 'زیادہ سے زیادہ 50 افراد اور 20 گروپ۔',
  'errors.field.too_many_records': 'زیادہ سے زیادہ {{max}} ریکارڈ منتخب کریں۔',
  'errors.field.too_many_rows': 'قطاریں اس سوال کی حد سے زیادہ ہیں۔',
  'errors.field.too_many_rules':
    'ایک مرحلے میں زیادہ سے زیادہ 5 خودکار منظوری کے قواعد ہو سکتے ہیں۔',
  'errors.field.too_many_shares':
    'ڈیش بورڈ زیادہ سے زیادہ {{max}} کرداروں، گروپس اور افراد کے ساتھ شیئر ہو سکتا ہے۔',
  'errors.field.too_many_stages': 'ایک منظوری میں زیادہ سے زیادہ 10 مراحل ہو سکتے ہیں۔',
  'errors.field.too_many_tasks': 'ایک منصوبے میں زیادہ سے زیادہ 20 کام ہو سکتے ہیں۔',
  'errors.field.too_many_values': 'زیادہ سے زیادہ {{max}} منتخب کریں۔',
  'errors.field.topic_too_deep': 'موضوعات زیادہ سے زیادہ {{max}} درجے گہرے ہو سکتے ہیں۔',
  'errors.field.topic_under_itself': 'کوئی موضوع خود اپنے یا اپنے ذیلی موضوع کے نیچے نہیں جا سکتا۔',
  'errors.field.trigger_event_not_offered': 'اس قسم کا ریکارڈ یہ واقعہ پیش نہیں کرتا۔',
  'errors.field.trusted_certificate_already_trusted': 'سرٹیفکیٹ {{position}} پر پہلے سے بھروسا ہے۔',
  'errors.field.trusted_certificate_empty': 'فائل خالی ہے۔',
  'errors.field.trusted_certificate_expired': 'سرٹیفکیٹ {{position}} کی مدت ختم ہو چکی ہے۔',
  'errors.field.trusted_certificate_not_ca':
    'سرٹیفکیٹ {{position}} سرٹیفکیٹ اتھارٹی نہیں۔ اپنی تنظیم کا CA سرٹیفکیٹ اپ لوڈ کریں، سرور کا نہیں۔',
  'errors.field.trusted_certificate_not_yet_valid': 'سرٹیفکیٹ {{position}} ابھی کارآمد نہیں۔',
  'errors.field.trusted_certificate_private_key':
    'اس فائل میں نجی کلید ہے۔ صرف CA سرٹیفکیٹ اپ لوڈ کریں اور کلید محفوظ رکھیں۔',
  'errors.field.trusted_certificate_too_large': 'فائل 64 KB سے بڑی ہے۔',
  'errors.field.trusted_certificate_too_many':
    'فہرست میں زیادہ سے زیادہ 20 سرٹیفکیٹ آ سکتے ہیں۔ پہلے ایک ہٹائیں۔',
  'errors.field.trusted_certificate_unreadable':
    'یہ فائل ایسا سرٹیفکیٹ نہیں جسے SupportX پڑھ سکے۔ PEM یا DER فائل استعمال کریں۔',
  'errors.field.trusted_certificate_weak_key':
    'سرٹیفکیٹ {{position}} کی کلید کمزور ہے۔ RSA 2048 بٹ یا زیادہ، یا EC P-256 یا مضبوط تر استعمال کریں۔',
  'errors.field.trusted_certificate_weak_signature':
    'سرٹیفکیٹ {{position}} پر SHA-1 یا MD5 کا دستخط ہے، جو محفوظ نہیں۔',
  'errors.field.trusted_servers_too_many': 'زیادہ سے زیادہ 5 سرور لکھیں۔',
  'errors.field.type_cannot_change':
    'خانے کی قسم تبدیل نہیں ہو سکتی۔ نیا خانہ بنائیں اور اسے ریٹائر کریں۔',
  'errors.field.unknown_article_type': 'مضمون کی یہ قسم موجود نہیں یا ختم کر دی گئی ہے۔',
  'errors.field.unknown_builtin_report': 'یہ بلٹ اِن رپورٹ موجود نہیں۔',
  'errors.field.unknown_category': 'ان میں سے ایک زمرہ یہاں موجود نہیں۔',
  'errors.field.unknown_column': 'یہ کالم ان ریکارڈز کے لیے موجود نہیں۔',
  'errors.field.unknown_dimension': 'رپورٹس کو اس فیلڈ کے مطابق گروپ نہیں کیا جا سکتا۔',
  'errors.field.unknown_entity': 'اس قسم کی کوئی چیز رپورٹ کے لیے موجود نہیں۔',
  'errors.field.unknown_field': 'آپ اس فیلڈ پر فلٹر نہیں کر سکتے۔',
  'errors.field.unknown_folder': 'یہ فولڈر اب موجود نہیں۔',
  'errors.field.unknown_group': 'ان میں سے ایک گروپ یہاں موجود نہیں۔',
  'errors.field.unknown_key': 'فلٹر کی یہ ترتیب پہچانی نہیں گئی۔',
  'errors.field.unknown_language': 'صرف انگریزی، عربی اور اردو نام قابل قبول ہیں۔',
  'errors.field.unknown_measure': 'یہ پیمانہ ان ریکارڈز کے لیے دستیاب نہیں۔',
  'errors.field.unknown_operator': 'یہ موازنہ پہچانا نہیں گیا۔',
  'errors.field.unknown_option': 'یہ انتخاب سوال کے اختیارات میں شامل نہیں۔',
  'errors.field.unknown_parameter': 'فہرست کا یہ اختیار پہچانا نہیں گیا۔',
  'errors.field.unknown_permission': 'یہ اجازت موجود نہیں ہے۔',
  'errors.field.unknown_placeholder':
    'قوسین میں صرف فارم کے سوالات کی کلیدیں، یا {person}، استعمال کریں۔',
  'errors.field.unknown_priority': 'فہرست سے ترجیح منتخب کریں۔',
  'errors.field.unknown_question': 'اس فارم میں یہ سوال نہیں ہے۔',
  'errors.field.unknown_recipient': 'منتخب کردہ کوئی شخص اب فعال نہیں یا کوئی گروپ اب موجود نہیں۔',
  'errors.field.unknown_record_type': 'منتخب کریں کہ قاعدہ کس پر لاگو ہو۔',
  'errors.field.unknown_reference': 'یہاں بتایا گیا کوئی شخص یا گروپ اب موجود نہیں۔',
  'errors.field.unknown_role': 'یہ کردار یہاں موجود نہیں۔ فہرست میں سے کوئی منتخب کریں۔',
  'errors.field.unknown_section': 'اس فارم میں یہ حصہ نہیں ہے۔',
  'errors.field.unknown_site': 'ایسی سائٹ منتخب کریں جو موجود ہو اور استعمال میں ہو۔',
  'errors.field.unknown_sort_field': 'فہرست کو اس فیلڈ کے لحاظ سے ترتیب نہیں دیا جا سکتا۔',
  'errors.field.unknown_stage': 'اس قسم میں ایسا کوئی مرحلہ نہیں۔',
  'errors.field.unknown_time_zone': 'فہرست سے ٹائم زون منتخب کریں۔',
  'errors.field.unknown_value': 'یہ قدر موجود نہیں (اب نہیں رہی)۔',
  'errors.field.unknown_variable': 'اس میں ایسا متغیر ہے جو موجود نہیں۔ فہرست میں سے منتخب کریں۔',
  'errors.field.url_not_valid': 'https:// یا http:// سے شروع ہونے والا ویب پتہ درج کریں۔',
  'errors.field.user_not_found': 'یہ شخص آپ کی تنظیم میں موجود نہیں۔',
  'errors.field.value_no_longer_valid': 'یہ قدر اب دستیاب نہیں۔',
  'errors.field.value_not_allowed': 'یہ موازنہ کوئی قدر نہیں لیتا۔',
  'errors.field.value_required_by_system':
    '"دیگر" ریٹائر نہیں ہو سکتا: جب کوئی وجہ موزوں نہ ہو تو یہی راستہ ہے۔',
  'errors.field.value_too_long': 'یہ قدر بہت لمبی ہے۔',
  'errors.field.value_too_long_max': 'زیادہ سے زیادہ {{max_length}} حروف استعمال کریں۔',
  'errors.field.value_too_short': 'کم از کم {{min}} حروف استعمال کریں۔',
  'errors.field.vendor_inactive': 'یہ وینڈر غیر فعال ہے اور منتخب نہیں ہو سکتا۔',
  'errors.field.vendor_name_taken': 'کسی اور وینڈر کا یہی نام ہے۔',
  'errors.field.vendor_not_found': 'یہ وینڈر اب موجود نہیں۔',
  'errors.field.vendor_support_disabled': 'اس ادارے کے لیے وینڈر سپورٹ بند ہے۔',
  'errors.field.view_filter_not_shareable':
    'یہ منظر ایسے فیلڈ پر فلٹر کرتا ہے جو کچھ لوگ نہیں دیکھ سکتے، اس لیے یہ صرف نجی رہ سکتا ہے۔ اسے شیئر کرنے کے لیے وہ شرط ہٹا دیں۔',
  'errors.field.view_filter_sealed_value':
    'اس فلٹر میں ایک محفوظ قدر ہے جو یہاں نہیں بھیجی جا سکتی۔ قدر دوبارہ لکھیں۔',
  'errors.field.view_filter_withheld_unknown':
    'اس منظر کی ایک چھپی ہوئی شرط اب محفوظ شدہ سے میل نہیں کھاتی۔ اسے ہٹا کر دوبارہ شامل کریں۔',
  'errors.field.week_empty': 'کم از کم ایک کام کا دورانیہ شامل کریں۔',
  'errors.field.week_start_unknown': 'ہفتہ شروع ہونے کا دن چنیں۔',
  'errors.field.week_too_many_periods':
    'ایک ہفتے میں زیادہ سے زیادہ 28 کام کے دورانیے ہو سکتے ہیں۔',
  'errors.field.whole_number_required': 'مکمل عدد درج کریں۔',
  'errors.field.wider_than_topic': 'مضمون اپنے موضوع کے سامعین کو صرف محدود کر سکتا ہے، وسیع نہیں۔',
  'errors.field.window_end_before_start': 'شروع کے بعد ہونا چاہیے۔',
  'errors.field.workflow_disabled': 'یہ ورک فلو بند ہے۔ پہلے اسے چالو کریں۔',
  'errors.field.workflow_not_found': 'ایسا ورک فلو چنیں جو موجود ہو۔',
  'errors.field.workflow_not_published': 'پہلے یہ ورک فلو شائع کریں۔',
  'errors.field.workflow_wrong_record_type': 'یہ ورک فلو کسی اور قسم کے ریکارڈ کے لیے ہے۔',
  'errors.field.would_loop': 'کوئی ریلیز خود اپنا حصہ نہیں بن سکتی، براہ راست یا دوسروں کے ذریعے۔',
  'errors.field_access_limit_reached':
    'آپ کی تنظیم کے پاس پہلے ہی {{limit}} فیلڈ اصول ہیں، جو زیادہ سے زیادہ حد ہے۔ پہلے ایک ہٹائیں۔',
  'errors.field_access_rule_exists':
    'اس کردار کے لیے اس فیلڈ کا اصول پہلے سے موجود ہے۔ اسی اصول کو بدلیں۔',
  'errors.field_access_rule_not_found': 'فیلڈ کا یہ اصول اب موجود نہیں۔',
  'errors.field_keys_unavailable':
    'محفوظ معلومات ابھی پڑھی یا محفوظ نہیں کی جا سکتیں: انسٹالیشن کی کلید دستیاب نہیں۔ اپنے ایڈمنسٹریٹر سے اسے چیک کرنے کو کہیں۔',
  'errors.field_not_permitted': 'یہ رپورٹ ایک ایسا فیلڈ استعمال کرتی ہے جو آپ کے لیے دستیاب نہیں۔',
  'errors.field_not_ruleable': 'اس فیلڈ پر پابندی نہیں لگائی جا سکتی۔',
  'errors.field_read_only': 'آپ یہ فیلڈ صرف پڑھ سکتے ہیں، اس لیے اسے بدلا نہیں جا سکتا۔',
  'errors.file_link_expired': 'لنک کی میعاد ختم ہو گئی۔ فائل دوبارہ کھولیں۔',
  'errors.file_not_an_image': 'یہ فائل تصویر نہیں ہے۔',
  'errors.file_not_found': 'یہ فائل موجود نہیں یا آپ اسے نہیں دیکھ سکتے۔',
  'errors.file_not_ready': 'یہ فائل کھولنے کے لیے تیار نہیں۔',
  'errors.file_not_rescannable': 'اس فائل کی دوبارہ جانچ نہیں ہو سکتی۔',
  'errors.file_owner_not_allowed': 'وہاں فائلیں منسلک نہیں کی جا سکتیں۔',
  'errors.file_owner_not_found':
    'جس چیز سے آپ منسلک کر رہے ہیں وہ موجود نہیں یا آپ اسے نہیں دیکھ سکتے۔',
  'errors.file_staff_only':
    'صرف سروس ڈیسک فائلیں ہٹا سکتا ہے یا کسی اور کے پیغام میں شامل کر سکتا ہے۔',
  'errors.file_thumbnail_not_found': 'اس فائل کا کوئی پیش منظر نہیں۔',
  'errors.file_too_large': 'فائل {{limit_mb}} MB کی حد سے بڑی ہے۔',
  'errors.file_type_blocked': 'اس قسم کی فائلوں کی اجازت نہیں (.{{extension}})۔',
  'errors.files_not_configured': 'فائلیں محفوظ نہیں ہو سکتیں: انکرپشن کیز ترتیب نہیں دی گئیں۔',
  'errors.follower_not_found': 'یہ شخص اسے فالو نہیں کر رہا۔',
  'errors.group_not_found': 'سپورٹ گروپ نہیں ملا۔',
  'errors.group_not_led': 'آپ صرف ان گروپس کا انتظام کر سکتے ہیں جن کی آپ قیادت کرتے ہیں۔',
  'errors.handoff_invalid':
    'یہ سائن اِن ختم ہو چکا ہے یا پہلے استعمال ہو چکا ہے۔ براہِ کرم دوبارہ سائن اِن کریں۔',
  'errors.holiday_list_not_found': 'تعطیلات کی یہ فہرست موجود نہیں یا حذف ہو چکی ہے۔',
  'errors.holiday_not_found': 'یہ تعطیل موجود نہیں یا حذف ہو چکی ہے۔',
  'errors.ical_too_large': 'فائل 1 MB سے بڑی ہے۔',
  'errors.idempotency_key_reused':
    'یہ درخواست پہلے ہی مختلف ڈیٹا کے لیے استعمال ہو چکی ہے۔ نئی درخواست شروع کریں۔',
  'errors.idempotency_request_in_progress':
    'یہی درخواست ابھی زیرِ کارروائی ہے۔ براہِ کرم ذرا انتظار کریں۔',
  'errors.identity_admin_not_configured':
    'اس انسٹالیشن پر سائن اِن کی ترتیبات ابھی تیار نہیں۔ اپنے ایڈمنسٹریٹر سے شناخت کے سیٹ اپ کا مرحلہ چلانے کو کہیں۔',
  'errors.identity_admin_unavailable':
    'سائن اِن کی سروس سے ابھی رابطہ نہیں ہو پا رہا۔ تھوڑی دیر میں دوبارہ کوشش کریں۔',
  'errors.identity_organization_missing':
    'آپ کی تنظیم ابھی سائن اِن کے لیے تیار نہیں۔ اپنے ایڈمنسٹریٹر سے پوچھیں۔',
  'errors.identity_provider_unavailable':
    'سائن اِن عارضی طور پر دستیاب نہیں۔ براہِ کرم تھوڑی دیر بعد دوبارہ کوشش کریں۔',
  'errors.idp_groups_unavailable':
    'آپ کے سائن اِن گروپس ابھی پڑھے نہیں جا سکے۔ تھوڑی دیر بعد دوبارہ سائن اِن کریں۔',
  'errors.import_cell_too_long': 'فائل کا ایک خانہ بہت لمبا ہے۔',
  'errors.import_connector_unavailable':
    'اس سورس کا کنکشن ابھی پڑھ نہیں سکتا۔ ایڈمنسٹریٹر سے کہیں۔',
  'errors.import_file_drop_blocked':
    'یہ پتہ یہاں سے اجازت شدہ نہیں ہے۔ انسٹالیشن کے منتظم سے اس کے میزبان کی اجازت مانگیں۔',
  'errors.import_file_drop_credential_type':
    'شیڈول شدہ فائل صرف API ٹوکن استعمال کر سکتی ہے۔ اسناد کو دوبارہ API ٹوکن کے طور پر سیٹ کریں۔',
  'errors.import_file_drop_credential_unreadable':
    'محفوظ اسناد یہاں پڑھی نہیں جا سکیں، اس لیے فائل حاصل نہیں کی گئی۔ اسناد دوبارہ سیٹ کریں۔',
  'errors.import_file_drop_empty': 'فائل میں ہیڈر والی قطار کے نیچے کوئی قطار نہیں تھی۔',
  'errors.import_file_drop_encoded':
    'سرور نے فائل کمپریس کر کے بھیجی۔ اسے بغیر کمپریشن کے بھیجنے کا کہیں۔',
  'errors.import_file_drop_encoding': 'فائل اس ماخذ کے لیے منتخب کردہ ٹیکسٹ انکوڈنگ میں نہیں ہے۔',
  'errors.import_file_drop_fetch_failed': 'فائل حاصل نہیں ہو سکی۔',
  'errors.import_file_drop_format_mismatch':
    'فائل اس ماخذ کے لیے منتخب کردہ قسم (CSV یا Excel) کی نہیں ہے۔',
  'errors.import_file_drop_http_status': 'سرور نے فائل بھیجنے سے انکار کر دیا۔',
  'errors.import_file_drop_infected': 'فائل غیر محفوظ لگتی ہے اور پڑھی نہیں گئی۔',
  'errors.import_file_drop_insecure': 'فائل محفوظ (https) کنکشن کے ذریعے آنی چاہیے۔',
  'errors.import_file_drop_invalid': 'فائل کا پتہ استعمال نہیں ہو سکتا۔',
  'errors.import_file_drop_redirect':
    'سرور نے فائل کسی اور جگہ بھیج دی۔ فائل کا حتمی پتہ استعمال کریں۔',
  'errors.import_file_drop_scanner_unavailable':
    'وائرس اسکینر فائل کی جانچ نہیں کر سکا، اس لیے اسے پڑھا نہیں گیا۔ اگلی بار چلنے پر دوبارہ کوشش ہو گی۔',
  'errors.import_file_drop_timeout': 'سرور نے فائل بھیجنے میں بہت دیر لگائی۔',
  'errors.import_file_drop_tls': 'سرور کے سرٹیفکیٹ پر بھروسا نہیں کیا جا سکا۔',
  'errors.import_file_drop_too_large': 'فائل درآمد کی اجازت سے بڑی ہے۔',
  'errors.import_file_drop_unreachable': 'سرور تک رسائی نہیں ہو سکی۔',
  'errors.import_file_empty': 'فائل میں کوئی قطار نہیں۔',
  'errors.import_file_not_readable':
    'فائل پڑھی نہیں جا سکی۔ اسے CSV یا Excel (.xlsx) میں محفوظ کر کے دوبارہ کوشش کریں۔',
  'errors.import_file_not_utf8': 'CSV فائل کو UTF-8 میں محفوظ کر کے دوبارہ کوشش کریں۔',
  'errors.import_file_too_large': 'فائل {{max_mb}} MB سے بڑی ہے۔',
  'errors.import_file_unsafe': 'فائل غیر محفوظ لگتی ہے اور پڑھی نہیں گئی۔',
  'errors.import_identity_inactive': 'اس سورس کی رن ایز شناخت بند ہے، اس لیے کچھ امپورٹ نہیں ہوا۔',
  'errors.import_pickup_changed': 'اٹھانے کے بعد فائل بدل گئی۔ اگلا رن اسے دوبارہ پڑھے گا۔',
  'errors.import_pickup_folder_invalid':
    'فولڈر نہیں کھل سکا۔ اپنے ایڈمنسٹریٹر سے اسے چیک کرنے کو کہیں۔',
  'errors.import_pickup_folder_not_offered': 'یہ فولڈر دستیاب نہیں۔ فہرست میں سے کوئی فولڈر چنیں۔',
  'errors.import_pickup_no_file': 'فولڈر میں کوئی نئی فائل نہیں ہے۔',
  'errors.import_pickup_not_regular': 'یہ عام فائل نہیں ہے اور پڑھی نہیں گئی۔',
  'errors.import_pickup_too_large': 'فائل امپورٹ کی حد سے بڑی ہے اور پڑھی نہیں گئی۔',
  'errors.import_pickup_unavailable': 'اس انسٹالیشن پر فولڈر سے فائلیں اٹھانا سیٹ اپ نہیں ہے۔',
  'errors.import_pickup_unreadable': 'فولڈر یا فائل پڑھی نہیں جا سکی۔',
  'errors.import_reader_missing':
    'اس درآمد کا ماخذ یہاں پڑھا نہیں جا سکتا۔ کسی ایڈمنسٹریٹر سے پوچھیں۔',
  'errors.import_rest_blocked': 'API کا پتا ایسے نیٹ ورک پر ہے جہاں درآمد نہیں پہنچ سکتی۔',
  'errors.import_rest_credential_missing': 'چلانے سے پہلے سورس کا راز سیٹ کریں۔',
  'errors.import_rest_credential_type': 'محفوظ کردہ راز اس سائن ان طریقے کے لیے غلط قسم کا ہے۔',
  'errors.import_rest_credential_unreadable':
    'محفوظ کردہ راز یہاں پڑھا نہیں جا سکا، اس لیے کچھ نہیں مانگا گیا۔ اسے دوبارہ سیٹ کریں۔',
  'errors.import_rest_deadline': 'رن میں 10 منٹ سے زیادہ لگے اور یہ رک گیا۔',
  'errors.import_rest_encoded': 'API نے جواب کمپریس کر کے بھیجا۔ اسے بغیر کمپریشن کے مانگیں۔',
  'errors.import_rest_fetch_failed': 'API پڑھا نہیں جا سکا۔',
  'errors.import_rest_http_status': 'API نے درخواست مسترد کر دی۔',
  'errors.import_rest_insecure': 'API تک محفوظ (https) کنکشن سے پہنچنا ضروری ہے۔',
  'errors.import_rest_invalid': 'API کا پتا استعمال نہیں ہو سکتا۔',
  'errors.import_rest_items_missing': 'سورس نے جہاں بتایا وہاں ریکارڈز کی کوئی فہرست نہیں ملی۔',
  'errors.import_rest_next_link_invalid': 'API کے اگلے صفحے کا پتا استعمال نہیں ہو سکتا۔',
  'errors.import_rest_next_link_loop':
    'API نے ایسا صفحہ پتا بھیجا جو پہلے بھیج چکا تھا، اس لیے رن رک گیا۔',
  'errors.import_rest_next_link_origin':
    'API نے اگلا صفحہ کسی دوسرے سرور کی طرف بھیجا، اس لیے رن اسناد وہاں بھیجے بغیر رک گیا۔',
  'errors.import_rest_not_json': 'API کا جواب JSON میں نہیں تھا۔',
  'errors.import_rest_rate_limited':
    'API بار بار رفتار کم کرنے کو کہتا رہا، اس لیے رن رک گیا۔ یہ اپنے اگلے وقت پر دوبارہ چلے گا۔',
  'errors.import_rest_redirect': 'API نے رن کو کہیں اور بھیجنے کی کوشش کی۔ آخری پتا استعمال کریں۔',
  'errors.import_rest_timeout': 'API نے جواب دینے میں بہت دیر لگائی۔',
  'errors.import_rest_tls': 'API کے سرٹیفکیٹ پر بھروسا نہیں کیا جا سکا۔',
  'errors.import_rest_token_invalid': 'سائن ان سرور کا جواب استعمال نہیں ہو سکا۔',
  'errors.import_rest_token_refused': 'سائن ان سرور نے کلائنٹ آئی ڈی یا راز مسترد کر دیا۔',
  'errors.import_rest_too_deep': 'API کا جواب پڑھنے کے لیے بہت گہرائی تک جڑا ہوا ہے۔',
  'errors.import_rest_too_large': 'API نے ایک رن کی حد سے زیادہ ڈیٹا بھیجا۔',
  'errors.import_rest_too_many_columns': 'ریکارڈز میں درآمد کی حد سے زیادہ فیلڈز ہیں۔',
  'errors.import_rest_too_many_pages': 'API نے ایک رن کی حد سے زیادہ صفحات بھیجے۔',
  'errors.import_rest_unauthorized': 'API نے اسناد مسترد کر دیں۔',
  'errors.import_rest_unreachable': 'API تک پہنچا نہیں جا سکا۔',
  'errors.import_restart_needs_match_key':
    'میچ کلید کے بغیر یہ درآمد محفوظ طریقے سے دوبارہ شروع نہیں ہو سکتی۔ میچ کلید منتخب کریں اور اسے دوبارہ چلائیں۔',
  'errors.import_row_decided': 'اس قطار کا فیصلہ پہلے ہی ہو چکا ہے۔',
  'errors.import_row_not_found': 'یہ قطار موجود نہیں۔',
  'errors.import_run_finished': 'یہ درآمد پہلے ہی مکمل ہو چکی ہے۔',
  'errors.import_run_not_checked': 'پہلے اس فائل کی جانچ کریں۔',
  'errors.import_run_not_found': 'یہ درآمد موجود نہیں یا آپ اسے نہیں دیکھ سکتے۔',
  'errors.import_run_not_yours': 'اس درآمد کو صرف وہی شخص اصل میں چلا سکتا ہے جس نے اسے شروع کیا۔',
  'errors.import_run_stalled': 'یہ درآمد آگے نہیں بڑھ رہی تھی اس لیے ختم کر دی گئی۔',
  'errors.import_source_busy': 'اس ماخذ کی پچھلی درآمد ابھی جاری ہے، اس لیے یہ درآمد چھوڑ دی گئی۔',
  'errors.import_source_gone': 'یہ امپورٹ سورس ہٹا دیا گیا، اس لیے اس کا رن رک گیا۔',
  'errors.import_source_name_taken': 'اس نام کا ایک اور امپورٹ سورس پہلے سے موجود ہے۔',
  'errors.import_source_no_credential': 'اس سورس کے لیے ابھی کوئی اسناد مقرر نہیں ہیں۔',
  'errors.import_source_not_found': 'یہ امپورٹ سورس اب موجود نہیں ہے۔',
  'errors.import_source_paused': 'یہ سورس بند ہے۔ اسے چلانے کے لیے آن کریں۔',
  'errors.import_source_setting_invalid':
    'اس ماخذ کی فائل کی ترتیبات اب درست نہیں ہیں۔ ماخذ میں ترمیم کر کے دوبارہ محفوظ کریں۔',
  'errors.import_target_not_found': 'آپ یہاں درآمد نہیں کر سکتے۔',
  'errors.import_target_unavailable': 'اس قسم کی درآمد اب دستیاب نہیں۔',
  'errors.import_too_many_columns': 'فائل میں بہت زیادہ کالم ہیں۔',
  'errors.import_too_many_rows': 'فائل میں بہت زیادہ قطاریں ہیں۔',
  'errors.incident_has_problem':
    'یہ واقعہ پہلے سے {{display_id}} سے جڑا ہے۔ تصدیق کے لیے اسے منتقل کریں۔',
  'errors.insert_too_large':
    'مضمون کی تصاویر ایک ساتھ شامل کرنے کے لیے بہت بڑی ہیں: زیادہ سے زیادہ {{limit_mb}} MB۔',
  'errors.instance_not_failed': 'صرف ناکام ورک فلو کو دوبارہ آزمایا جا سکتا ہے۔',
  'errors.instance_not_running': 'یہ ورک فلو نہیں چل رہا، اس لیے اسے روکا نہیں جا سکتا۔',
  'errors.instance_running': 'دوبارہ چلانے سے پہلے اس ورک فلو کو روکیں۔',
  'errors.instances_not_in_workflow': 'منتخب رنز میں سے کچھ اس ورک فلو کے نہیں ({{count}})۔',
  'errors.interactive_session_required':
    'یہ ویب کنسول سے سائن اِن ہو کر کریں۔ API کیز اور موبائل ایپ سے یہ ممکن نہیں۔',
  'errors.internal_error': 'ہماری طرف کچھ غلط ہو گیا۔ براہِ کرم دوبارہ کوشش کریں۔',
  'errors.invalid_choice': 'یہ قدر دستیاب انتخاب میں سے نہیں۔',
  'errors.invalid_cursor': 'یہ صفحہ لنک اب درست نہیں۔ پہلے صفحے سے شروع کریں۔',
  'errors.invalid_date': 'تاریخ لکھیں، جیسے 2026-11-30۔',
  'errors.invalid_display_id': 'یہ KB-12 جیسی مضمون کی آئی ڈی نہیں ہے۔',
  'errors.invalid_email': 'یہ ای میل پتہ نہیں ہے۔',
  'errors.invalid_etag':
    'اس تبدیلی کے ساتھ بھیجا گیا آئٹم کا ورژن درست نہیں۔ دوبارہ لوڈ کر کے پھر کوشش کریں۔',
  'errors.invalid_filter': 'فلٹر لاگو نہیں ہو سکا۔ نمایاں کی گئی شرط دیکھیں۔',
  'errors.invalid_idempotency_key': 'درخواست کا شناخت کنندہ درست نہیں۔',
  'errors.invalid_login_state': 'اس سائن اِن لنک کی میعاد ختم ہو گئی ہے۔ براہِ کرم دوبارہ شروع کریں۔',
  'errors.invalid_mobile_challenge':
    'ایپ سائن اِن شروع نہیں کر سکی۔ براہِ کرم ایپ اپ ڈیٹ کر کے دوبارہ کوشش کریں۔',
  'errors.invalid_number': 'عدد لکھیں۔',
  'errors.invalid_page_size': 'ایک صفحے کے لیے بہت زیادہ قطاریں مانگی گئیں۔',
  'errors.invalid_report': 'یہ رپورٹ اس حالت میں نہیں چل سکتی۔ نمایاں حصے چیک کریں۔',
  'errors.invalid_sort': 'فہرست کو اس طرح ترتیب نہیں دیا جا سکتا۔',
  'errors.invalid_tenant_id': 'ادارے کا شناخت کنندہ درست نہیں۔',
  'errors.invalid_transition':
    'موجودہ حیثیت میں یہ ممکن نہیں۔ تازہ ترین دیکھنے کے لیے دوبارہ لوڈ کریں۔',
  'errors.invalid_value': 'یہ قدر درست نہیں۔',
  'errors.investigator_not_found': 'یہ شخص اس مسئلے کا تفتیش کار نہیں ہے۔',
  'errors.invitation_already_signed_in':
    'یہ شخص پہلے ہی سائن اِن کر چکا ہے، اس لیے دعوت کی ضرورت نہیں۔',
  'errors.invitation_needs_email': 'پہلے اس شخص کا ای میل پتا شامل کریں۔',
  'errors.invitation_not_found': 'یہ دعوت نامہ نہیں ملا۔',
  'errors.invitation_not_pending': 'یہ دعوت نامہ اب منتظر نہیں: قبول ہو چکا یا واپس لیا جا چکا۔',
  'errors.invitation_pending': 'اس شخص کا ایک دعوت نامہ منتظر ہے۔ اس کے بجائے اسے دوبارہ بھیجیں۔',
  'errors.invitation_person_cannot_sign_in': 'یہ شخص غیر فعال ہے یا اسے سائن اِن کی اجازت نہیں۔',
  'errors.invite_link_has_account':
    'اس شخص کا پاس ورڈ پہلے سے ہے: وہ معمول کے مطابق سائن ان کریں، اس لیے نقل کرنے کو کوئی لنک نہیں۔',
  'errors.invite_link_invalid':
    'یہ دعوتی لنک کام نہیں کرتا۔ ہو سکتا ہے یہ استعمال ہو چکا ہو، نئے لنک سے بدل گیا ہو یا اس کی مدت ختم ہو گئی ہو۔ جس نے آپ کو مدعو کیا اس سے نیا لنک مانگیں۔',
  'errors.invite_link_mail_configured':
    'باہر جانے والی میل ترتیب دی گئی ہے، اس لیے دعوت نامہ ای میل سے جاتا ہے۔ لنک نقل کرنے کے بجائے اسے دوبارہ بھیجیں۔',
  'errors.invoice_not_flagged': 'صرف نشان زد انوائس قبول یا اس پر اعتراض کیا جا سکتا ہے۔',
  'errors.invoice_self_accept':
    'یہ انوائس آپ نے درج کی ہے یا آخری بار تبدیل کی ہے، اس لیے اسے کوئی اور قبول کرے گا۔',
  'errors.ip_not_allowed':
    'آپ کی تنظیم اس نیٹ ورک سے سائن اِن کی اجازت نہیں دیتی۔ کسی اجازت یافتہ نیٹ ورک سے جڑیں، یا اپنے منتظم سے کہیں۔',
  'errors.job_kind_not_available': 'اس قسم کی جاب ابھی دستیاب نہیں۔',
  'errors.job_size': '1 سے {{max}} تک رنز منتخب کریں۔',
  'errors.kb_article_not_editable':
    'آپ یہ مضمون نہیں بدل سکتے۔ اس کا مالک یا نالج مینیجر بدل سکتا ہے۔',
  'errors.kb_article_not_found': 'یہ مضمون موجود نہیں یا آپ کے ساتھ شیئر نہیں ہے۔',
  'errors.kb_article_not_published': 'اس مضمون کا ابھی کوئی شائع شدہ ورژن نہیں جو شامل کیا جا سکے۔',
  'errors.kb_article_withdrawn': 'یہ مضمون اب دستیاب نہیں ہے۔',
  'errors.kb_cannot_approve':
    'آپ یہ مضمون منظور نہیں کر سکتے۔ موضوع کا مالک یا منظور کنندہ کر سکتا ہے۔',
  'errors.kb_cannot_delete': 'آپ یہ مضمون ردی میں نہیں ڈال سکتے۔',
  'errors.kb_cannot_withdraw': 'آپ یہ مضمون واپس نہیں لے سکتے۔',
  'errors.kb_draft_exists': 'اس زبان میں ایک مسودہ پہلے سے کھلا ہے۔ اسی پر کام جاری رکھیں۔',
  'errors.kb_draft_in_review': 'یہ نسخہ جائزے میں ہے اور ابھی بدلا نہیں جا سکتا۔',
  'errors.kb_draft_not_found': 'اس زبان میں اس مضمون کا کوئی مسودہ نہیں۔',
  'errors.kb_import_file_not_readable': '{{csv}} یا {{xlsx}} فائل استعمال کریں۔',
  'errors.kb_import_file_purged': 'اس درآمد کی فائل 90 دن بعد ہٹا دی گئی۔ اسے دوبارہ اپ لوڈ کریں۔',
  'errors.kb_import_file_too_large': 'فائل {{max_mb}} MB سے بڑی ہے۔',
  'errors.kb_import_no_match': 'اس آئی ڈی کا کوئی مضمون نہیں۔',
  'errors.kb_import_not_checked': 'صرف مکمل آزمائشی جانچ چلائی جا سکتی ہے۔',
  'errors.kb_import_not_found': 'یہ درآمد موجود نہیں۔',
  'errors.kb_import_not_yours': 'یہ فائل صرف وہی چلا سکتا ہے جس نے اسے جانچا۔',
  'errors.kb_import_update_not_allowed':
    'اس درآمد میں تازہ کاری بند ہے: مضمون کی آئی ڈی خالی چھوڑیں۔',
  'errors.kb_link_not_found': 'یہ ربط اب موجود نہیں۔',
  'errors.kb_not_a_draft': 'صرف مسودہ جائزے کے لیے بھیجا جا سکتا ہے۔',
  'errors.kb_not_in_review': 'یہ ورژن جائزے کا منتظر نہیں ہے۔',
  'errors.kb_not_published': 'یہ مضمون ابھی شائع نہیں ہوا۔',
  'errors.kb_record_has_no_resolution': 'اس ریکارڈ کا ابھی کوئی حل نہیں جسے نالج بنایا جا سکے۔',
  'errors.kb_record_not_found': 'یہ ریکارڈ موجود نہیں یا آپ کے ساتھ شیئر نہیں ہے۔',
  'errors.kb_requesters_off': 'علمی مضامین یہاں دستیاب نہیں ہیں۔',
  'errors.kb_self_approval_off':
    'یہاں مصنف اپنے مضامین منظور نہیں کر سکتے۔ کسی اور منظور کنندہ سے کہیں۔',
  'errors.kb_topic_in_trash':
    'اس کا موضوع ردی میں ہے۔ پہلے موضوع بحال کریں یا کوئی اور موضوع چنیں۔',
  'errors.kb_topic_not_found': 'یہ موضوع موجود نہیں یا آپ کے ساتھ شیئر نہیں ہے۔',
  'errors.kb_type_not_found': 'مضمون کی یہ قسم موجود نہیں۔',
  'errors.kb_version_not_published':
    'یہ ورژن اب وہ نہیں جو قارئین دیکھتے ہیں۔ مضمون دوبارہ لوڈ کریں اور پھر کوشش کریں۔',
  'errors.kb_vote_comment_too_long': 'تبصرہ 1,000 حروف تک رکھیں۔',
  'errors.kb_vote_reason_for_no_only': 'وجہ صرف «نہیں» کے ساتھ دی جاتی ہے۔',
  'errors.kb_vote_reason_unknown': 'پیش کردہ وجوہات میں سے ایک منتخب کریں۔',
  'errors.last_break_glass_admin':
    'سنگل سائن آن لازمی ہونے کے دوران یہ آخری ہنگامی منتظم ہے۔ پہلے کسی اور کو مقرر کریں، یا سنگل سائن آن کی شرط ختم کریں۔',
  'errors.last_tenant_admin': 'ادارے میں کم از کم ایک ادارہ منتظم ہونا ضروری ہے۔',
  'errors.ldap_attribute_invalid': 'ڈائریکٹری خصوصیت کا نام درج کریں: حروف، ہندسے اور خط فاصل۔',
  'errors.ldap_bind_password_missing': 'کوئی بائنڈ پاس ورڈ محفوظ نہیں ہے۔ اسے دوبارہ درج کریں۔',
  'errors.ldap_dn_invalid': 'ایک ممتاز نام درج کریں، جیسے OU=People,DC=example,DC=com۔',
  'errors.ldap_federation_keycloak_unavailable':
    'شناختی سروس نے جواب نہیں دیا۔ واپس آنے پر ڈائریکٹری جوڑ دی جائے گی۔',
  'errors.ldap_federation_not_applied':
    'شناختی سروس نے ڈائریکٹری کی ترتیبات محفوظ نہیں رکھیں۔ آپ کی محفوظ ترتیبات نہیں بدلیں؛ انہیں دوبارہ محفوظ کریں۔',
  'errors.ldap_federation_not_installed':
    'اس تنصیب پر AD/LDAP فعال نہیں ہے۔ اپنے منتظم سے اسے فعال کرنے کو کہیں۔',
  'errors.ldap_federation_refused':
    'شناختی سروس نے ڈائریکٹری کی ترتیبات مسترد کر دیں۔ سرور، بائنڈ اکاؤنٹ اور راستے چیک کریں۔',
  'errors.ldap_filter_invalid': 'قوسین میں LDAP فلٹر درج کریں، جیسے (objectClass=person)۔',
  // WP-040 AD/LDAP (D-130)
  'errors.ldap_host_invalid': 'ڈائریکٹری سرور کا نام یا IP پتہ درج کریں، ldap:// یا راستے کے بغیر۔',
  'errors.ldap_single_tenant_only':
    'AD/LDAP ڈائریکٹریز صرف اس تنصیب پر جوڑی جا سکتی ہیں جو ایک ادارے کے لیے ہو۔',
  'errors.legal_hold_not_set': 'اس فرد پر قانونی روک نہیں ہے۔',
  'errors.lifecycle_draft_exists':
    'اس لائف سائیکل کا مسودہ پہلے سے موجود ہے۔ اسے کھولیں یا پہلے ختم کریں۔',
  'errors.lifecycle_draft_not_found':
    'اس لائف سائیکل کا کوئی مسودہ نہیں۔ تبدیلیوں کے لیے مسودہ شروع کریں۔',
  'errors.lifecycle_version_has_problems_one':
    'مسودے میں {{count}} مسئلہ ہے جسے شائع کرنے سے پہلے ٹھیک کرنا ہے۔',
  'errors.lifecycle_version_has_problems_other':
    'مسودے میں {{count}} مسائل ہیں جنہیں شائع کرنے سے پہلے ٹھیک کرنا ہے۔',
  'errors.lifecycle_version_last_published':
    'ورژن {{number}} وہ ہے جس پر نئے ریکارڈ شروع ہوتے ہیں، اس لیے اسے ریٹائر نہیں کیا جا سکتا۔',
  'errors.lifecycle_version_not_found': 'لائف سائیکل کا یہ ورژن نہیں ملا۔',
  'errors.lifecycle_version_not_published': 'صرف شائع شدہ ورژن ہی ریٹائر کیا جا سکتا ہے۔',
  'errors.limit_reached':
    'آپ کے پلان کی اس کے لیے حد پوری ہو چکی ہے۔ پلان بڑھانے کے لیے اپنے منتظم سے کہیں۔',
  'errors.link_has_own_route':
    'یہ لنک اپنی جگہ سے ہٹایا جاتا ہے: واقعے کو الگ کریں، یا ضم کرنا واپس لیں۔',
  'errors.link_not_found': 'یہ ربط موجود نہیں، یا ہٹا دیا گیا۔',
  'errors.linked_records_not_available': 'منسلک ریکارڈ ابھی دستیاب نہیں۔',
  'errors.list_body_too_large':
    'فہرست کی یہ درخواست بہت بڑی ہے۔ فلٹر مختصر کریں اور دوبارہ کوشش کریں۔',
  'errors.list_not_found': 'یہ فہرست ترتیبات محفوظ نہیں کرتی۔',
  'errors.live_call_needs_record': 'لائیو کال کے لیے ریکارڈ پر ٹیسٹ رن چاہیے، نمونہ قدروں پر نہیں۔',
  'errors.live_call_not_allowed': 'ٹیسٹ سے لائیو کال صرف ویب ہک یا اطلاع کا مرحلہ کر سکتا ہے۔',
  'errors.live_call_used': 'یہ ٹیسٹ رن اپنی واحد لائیو کال پہلے ہی کر چکا ہے۔',
  'errors.login_failed': 'سائن اِن مکمل نہیں ہوا۔ براہِ کرم دوبارہ کوشش کریں۔',
  'errors.login_not_this_browser':
    'یہ سائن اِن کسی اور براؤزر میں شروع ہوا تھا یا اس کی میعاد ختم ہو گئی ہے۔ براہِ کرم یہاں دوبارہ سائن اِن کریں۔',
  'errors.mail_address_invalid': 'ایک ای میل پتا درست نہیں۔',
  'errors.mail_attachment_name': 'ایک منسلکہ کا نام درست نہیں۔',
  'errors.mail_attachment_type': 'اس قسم کی فائل ای میل سے نہیں بھیجی جا سکتی۔',
  'errors.mail_attachments_too_large': 'منسلکات مل کر 10 MB سے بڑی ہیں۔',
  'errors.mail_block_rule_exists': 'اس کے لیے ایک اصول پہلے سے موجود ہے۔',
  'errors.mail_block_rule_not_found': 'یہ روک کا اصول موجود نہیں۔',
  'errors.mail_block_rules_full':
    'زیادہ سے زیادہ {{max}} روک کے اصول ہو سکتے ہیں۔ پہلے ایک ہٹائیں۔',
  'errors.mail_content_gone': 'اس ای میل کا متن اب محفوظ نہیں۔ جواب دوبارہ لکھیں۔',
  'errors.mail_kind_invalid': 'اس قسم کی ای میل معلوم نہیں۔',
  'errors.mail_language_invalid': 'یہ زبان ای میل کے لیے دستیاب نہیں۔',
  'errors.mail_not_configured':
    'اس انسٹالیشن پر باہر جانے والی ای میل سیٹ اپ نہیں۔ اپنے آپریٹر سے اسے ترتیب دینے کو کہیں۔',
  'errors.mail_not_waiting': 'یہ پیغام اب منتظر نہیں: کسی نے پہلے ہی اسے نمٹا دیا۔',
  'errors.mail_recipient_undeliverable': 'اس پیغام میں کوئی ایسا پتا نہیں جس پر یہ پہنچ سکے۔',
  'errors.mail_recipients': '1 سے 50 وصول کنندگان کو بھیجیں۔',
  'errors.mail_sender_invalid': 'بھیجنے والے کا نام یا جواب کا پتا درست نہیں۔',
  'errors.mail_status_staff_only': 'یہ صرف وہ لوگ دیکھ سکتے ہیں جو ریکارڈز پر جواب دیتے ہیں۔',
  'errors.mail_subject_invalid': 'موضوع ایک سطر کا ہو، زیادہ سے زیادہ 300 حروف۔',
  'errors.mailbox_address_taken': 'کوئی اور میل باکس یہ پتہ پہلے سے پڑھتا ہے۔',
  'errors.mailbox_credential_unreadable':
    'ایپ کا سیکرٹ یا سرٹیفکیٹ موجود نہیں یا پڑھا نہیں جا سکتا۔ دوبارہ درج کریں۔',
  'errors.mailbox_key_ring_missing':
    'میل باکس کے پاس ورڈ ابھی محفوظ طریقے سے نہیں رکھے جا سکتے: انسٹالیشن کی کلیدی رنگ سیٹ نہیں ہے۔',
  'errors.mailbox_not_found': 'یہ میل باکس موجود نہیں۔',
  'errors.mailbox_sign_in_not_needed': 'اس میل باکس کے لیے کسی کو سائن اِن کرنے کی ضرورت نہیں۔',
  // WP-040 session 2: directory sync.
  'errors.managed_by_directory': 'یہ فیلڈ آپ کی ڈائریکٹری رکھتی ہے۔ اسے وہیں تبدیل کریں۔',
  'errors.mapping_exists': 'یہ گروپ پہلے ہی اس کردار یا سپورٹ گروپ سے منسلک ہے۔',
  'errors.mapping_grants_privileged_access':
    'اس سے SupportX کے باہر سے منتظم سطح کی رسائی ملے گی۔ پہلے گروپ میپنگ کی ترتیبات میں اس کی اجازت دیں۔',
  'errors.mapping_in_use_choice_required':
    'کچھ لوگوں کے پاس اس گروپ میپنگ کے ذریعے رسائی ہے۔ منتخب کریں کہ وہ اسے رکھیں یا ابھی کھو دیں۔',
  'errors.mapping_not_found': 'وہ گروپ میپنگ اب موجود نہیں۔',
  'errors.mapping_source_not_found': 'وہ ڈائریکٹری یا سنگل سائن آن سیٹ اپ اب موجود نہیں۔',
  'errors.measure_not_permitted':
    'آپ یہ عدد نہیں دیکھ سکتے: اس کے لیے اس کے ڈیٹا تک رسائی چاہیے (اثاثوں کی رقم کے لیے، مالیات دیکھنے کا حق)۔',
  'errors.merge_undo_not_exact':
    'یہ انضمام اب ٹھیک ویسا واپس نہیں ہو سکتا، کیونکہ اس کے بعد واقعات بدل گئے ہیں۔',
  'errors.merge_widens_audience':
    'ضم کرنے سے زیادہ لوگ یہ واقعات دیکھ سکیں گے: {{staff}} عملہ، رکھے گئے واقعے کے {{requesters}} درخواست گزار اور دوہرے واقعے کے {{followers}} درخواست گزار۔ جاری رکھنے کے لیے تصدیق کریں۔',
  'errors.message_refused': 'میل سرور نے پیغام رد کر دیا۔',
  'errors.method_not_allowed': 'یہ کارروائی یہاں دستیاب نہیں۔',
  'errors.mfa_enrolment_due':
    'اس ادارے میں دو مرحلہ سائن اِن لازمی ہے اور اسے سیٹ اپ کرنے کی مہلت ختم ہو چکی ہے۔ سیٹ اپ کرنے کے لیے سائن آؤٹ کر کے دوبارہ سائن اِن کریں۔',
  'errors.mfa_enrolment_unavailable':
    'پہلے دو مرحلہ سائن اِن سیٹ اپ کرنا ہے، لیکن سائن اِن سروس تک رسائی نہیں ہو سکی۔ کچھ دیر بعد دوبارہ کوشش کریں۔',
  'errors.mfa_not_used':
    'اس ادارے میں دو مرحلہ سائن اِن لازمی ہے۔ دوبارہ سائن اِن کریں اور پوچھے جانے پر اپنی تصدیقی ایپ یا سیکیورٹی کلید استعمال کریں۔',
  'errors.mfa_reset_not_signed_in':
    'اس شخص نے ابھی سائن اِن نہیں کیا، اس لیے ری سیٹ کرنے کو کچھ نہیں۔',
  'errors.mfa_reset_own':
    'آپ اپنا دو مرحلہ سائن اِن خود ری سیٹ نہیں کر سکتے۔ کسی دوسرے ایڈمنسٹریٹر سے کہیں۔',
  'errors.mobile_mfa_enrolment_required':
    'آپ کی تنظیم موبائل ایپ پر دو مرحلہ سائن اِن لازمی کرتی ہے۔ اسے اپنے اکاؤنٹ میں ترتیب دیں، پھر دوبارہ تبدیل کریں۔',
  'errors.mobile_not_allowed':
    'آپ کی تنظیم موبائل ایپ کی اجازت نہیں دیتی۔ SupportX ویب براؤزر میں استعمال کریں۔',
  'errors.mobile_session_required': 'یہ صرف SupportX موبائل ایپ پڑھ سکتی ہے۔',
  'errors.monitoring_connection_name_taken': 'اس نام کا ایک اور MonetX کنکشن پہلے سے موجود ہے۔',
  'errors.monitoring_connection_not_found': 'MonetX کنکشن نہیں ملا۔',
  'errors.monitoring_incidents_not_available': 'MonetX کے مسائل سے ابھی واقعات نہیں بنائے جا سکتے۔',
  'errors.monitoring_policy_exists': 'اس کنکشن کی پہلے سے پالیسی ہے: اسی میں تبدیلی کریں۔',
  'errors.monitoring_policy_not_found': 'اس کنکشن کی کوئی مسئلہ پالیسی نہیں۔',
  'errors.monitoring_webhook_body_invalid': 'یہ ترسیل مسائل کی فہرست نہیں ہے۔',
  'errors.monitoring_webhook_refused': 'یہ ترسیل قبول نہیں کی گئی۔',
  'errors.name_invalid': '200 حروف تک کا نام دیں۔',
  'errors.name_taken': 'یہ نام پہلے سے استعمال میں ہے۔',
  'errors.network_error':
    'SupportX تک ابھی رسائی نہیں ہو رہی۔ اپنا کنکشن چیک کریں؛ ہم کوشش جاری رکھیں گے۔',
  'errors.no_organization':
    'آپ کا اکاؤنٹ ابھی کسی ادارے سے منسلک نہیں۔ براہِ کرم اپنے منتظم سے رابطہ کریں۔',
  'errors.node_not_found': 'یہ مرحلہ ورک فلو کے اس ورژن میں نہیں ہے۔',
  'errors.node_not_mapped':
    'یہ رن جس مرحلے پر ہے اس کی نئے ورژن میں جگہ نہیں: اسے کسی مرحلے سے جوڑیں۔',
  'errors.not_a_member': 'آپ اس ادارے کے رکن نہیں ہیں۔',
  'errors.not_a_person': 'یہ سروس شناخت ہے، فرد نہیں: اس کی کوئی فی گھنٹہ لاگت نہیں۔',
  'errors.not_a_service_identity': 'یہاں صرف ورک فلو یا کنیکٹر کی اپنی شناخت بدلی جا سکتی ہے۔',
  'errors.not_acceptable': 'مطلوبہ فارمیٹ معاون نہیں ہے۔',
  'errors.not_an_approver': 'آپ یہاں منظوری دہندگان میں شامل نہیں، اس لیے یہ فیصلہ نہیں کر سکتے۔',
  'errors.not_cancelable_from_here': 'اسے اس کی موجودہ جگہ سے منسوخ نہیں کیا جا سکتا۔',
  'errors.not_closable_from_here':
    'اسے موجودہ مرحلے سے بند نہیں کیا جا سکتا۔ پہلے اسے آگے بڑھائیں۔',
  'errors.not_convertible': 'اس قسم کا ریکارڈ تبدیل نہیں کیا جا سکتا۔',
  'errors.not_found': 'آئٹم نہیں ملا۔',
  'errors.not_known_error': '{{display_id}} معلوم خرابی نہیں ہے۔',
  'errors.not_major': '{{display_id}} بڑا واقعہ نہیں ہے۔',
  'errors.not_merged': '{{display_id}} ضم شدہ نہیں، اس لیے واپس لینے کو کچھ نہیں۔',
  'errors.not_resolved': 'یہ اب آپ کے جواب کا منتظر نہیں: یہ اب حل شدہ نہیں ہے۔',
  'errors.not_the_decider':
    'صرف تفویض شدہ شخص (یا، اگر کوئی نہیں، تو جو اسے ترمیم کر سکے) اس کا فیصلہ کر سکتا ہے۔',
  'errors.not_visible': 'آپ یہ تبدیلی نہیں دیکھ سکتے، اس لیے اسے ویسے ہی چھوڑ دیا گیا۔',
  'errors.nothing_to_override':
    'یہ تبدیلی دوبارہ منظوری کی منتظر نہیں، اس لیے نظر انداز کرنے کو کچھ نہیں۔',
  'errors.nothing_to_retry': 'دوبارہ چلانے کے لیے کوئی ناکام مرحلہ نہیں۔',
  'errors.notification_event_not_found': 'اطلاع کا یہ واقعہ موجود نہیں۔',
  'errors.notification_group_not_found': 'یہ گروپ موجود نہیں یا ہٹا دیا گیا۔',
  'errors.notification_language_not_found':
    'ٹیمپلیٹس صرف انگریزی، عربی اور اردو میں رکھے جاتے ہیں۔',
  'errors.notification_not_found': 'یہ اطلاع موجود نہیں یا آپ کی نہیں۔',
  'errors.notification_preview_unavailable':
    'اس قسم کے ریکارڈ کا ابھی پیش منظر نہیں دیکھا جا سکتا۔',
  'errors.notification_record_not_found': 'یہ ریکارڈ موجود نہیں یا آپ کے لیے دستیاب نہیں۔',
  'errors.notification_rule_locked':
    'یہ سکیورٹی اطلاع ہے: کوئی اسے بند نہیں کر سکتا، وصول کنندگان نہیں بدل سکتا اور نہ واپس کر سکتا ہے۔',
  'errors.notification_template_locked': 'یہ سیکیورٹی اطلاع ہے: اس کے الفاظ نہیں بدلے جا سکتے۔',
  'errors.notification_template_version_not_found': 'ٹیمپلیٹ کا یہ ورژن موجود نہیں۔',
  'errors.notification_test_no_address':
    'آپ کے اکاؤنٹ میں ای میل پتا نہیں، اس لیے ٹیسٹ نہیں بھیجا جا سکتا۔',
  'errors.notification_test_refused':
    'میل سرور نے یہ ٹیسٹ ای میل رد کر دی۔ سانچہ اور باہر جانے والی میل کی ترتیبات دیکھیں۔',
  'errors.notify_count_changed': 'لوگوں کی تعداد {{people}} ہو گئی: دیکھ کر دوبارہ بھیجیں۔',
  'errors.notify_link_not_found':
    'یہ لنک اب کام نہیں کرتا۔ شاید یہ پہلے استعمال ہو چکا ہے یا اس کی مدت ختم ہو گئی ہے۔',
  'errors.notify_too_many':
    'ایک اطلاع زیادہ سے زیادہ {{max}} لوگوں تک پہنچ سکتی ہے (یہ {{people}} ہوگی)۔',
  'errors.on_behalf_out_of_scope': 'آپ اس شخص کے لیے درخواست نہیں دے سکتے۔ سروس ڈیسک سے پوچھیں۔',
  'errors.one_target_required': 'ایک کردار یا ایک سپورٹ گروپ منتخب کریں۔',
  'errors.open_work_blocked': 'یہ کام کھلا ہونے تک یہ نہیں ہو سکتا: {{items}}۔',
  'errors.open_work_unconfirmed':
    'کام ابھی کھلا ہے: {{items}}۔ پھر بھی آگے بڑھنے کے لیے تصدیق کریں۔',
  'errors.order_out_of_date': 'اس دوران فہرست بدل گئی۔ دوبارہ لوڈ کر کے ترتیب دیں۔',
  'errors.out_of_range': 'یہ قدر اجازت شدہ حد سے باہر ہے۔',
  'errors.own_profile_only': 'آپ صرف اپنی ترجیحات تبدیل کر سکتے ہیں۔',
  'errors.parallel_in_progress':
    'یہ رن متوازی شاخوں کے اندر ہے اور ان کے ملنے تک منتقل نہیں ہو سکتا۔',
  'errors.password_policy_not_saved': 'پہلے پاس ورڈ پالیسی محفوظ کریں۔',
  'errors.password_policy_platform': 'اس انسٹالیشن پر پاس ورڈ پالیسی پلیٹ فارم طے کرتا ہے۔',
  'errors.password_reset_not_signed_in':
    'اس شخص نے ابھی سائن اِن نہیں کیا۔ اس کے بجائے دعوت نامہ بھیجیں۔',
  'errors.payload_too_large':
    'بھیجا گیا مواد قبول کرنے کے لیے بہت بڑا ہے۔ کم بھیجیں، یا چھوٹی فائل۔',
  'errors.pdf_not_available': 'اس سرور پر PDF ایکسپورٹ دستیاب نہیں۔',
  'errors.people_import_file_not_readable': 'CSV فائل یا Excel ورک بُک ({{xlsx}}) استعمال کریں۔',
  'errors.people_import_file_too_large': 'فائل 5 MB سے بڑی ہے۔',
  'errors.people_import_file_unsafe': 'ورک بُک نہیں کھولی گئی: یہ اپنے سائز سے کہیں بڑی ہو جاتی ہے۔',
  'errors.people_measures_not_permitted':
    'یہ رپورٹ انفرادی افراد کے اعداد دکھاتی ہے، جو آپ کے لیے دستیاب نہیں۔',
  'errors.permission_denied': 'آپ کو یہ کرنے کی اجازت نہیں ہے۔',
  'errors.person_already_erased': 'اس فرد کا ڈیٹا مٹایا جا چکا ہے۔',
  'errors.person_erasure_in_progress':
    'اس فرد کو مٹایا جا رہا ہے؛ انہیں دوبارہ فعال یا تبدیل نہیں کیا جا سکتا۔',
  'errors.person_on_legal_hold': 'اس فرد پر قانونی روک ہے، اس کا ڈیٹا مٹایا نہیں جا سکتا۔',
  'errors.person_search_masked':
    'اس اکاؤنٹ کے لیے لوگوں کے نام اور ای میل پتے چھپے ہیں، اس لیے یہ ان سے تلاش نہیں کر سکتا۔',
  'errors.pick_list_not_found': 'یہ فہرست موجود نہیں۔',
  'errors.pick_list_value_not_found': 'یہ قدر اب موجود نہیں۔',
  'errors.plain_connection_refused':
    'بغیر انکرپشن کا کنکشن مسترد کیا جاتا ہے جب تک آپ اس کی اجازت نہ دیں۔',
  'errors.plan_section_not_found': 'منصوبے کا یہ حصہ موجود نہیں۔',
  'errors.precondition_required':
    'اس تبدیلی کے لیے وہ ورژن درکار ہے جس میں آپ ترمیم کر رہے ہیں۔ آئٹم دوبارہ لوڈ کر کے پھر کوشش کریں۔',
  'errors.preview_ended': 'پیش منظر ختم ہو گیا ہے۔ کنسول سے نیا شروع کریں۔',
  'errors.preview_handoff_invalid':
    'اس پیش منظر کے لنک کی مدت ختم ہو گئی ہے یا یہ پہلے استعمال ہو چکا ہے۔ کنسول سے نیا پیش منظر شروع کریں۔',
  'errors.preview_not_allowed': 'آپ اس شخص کے طور پر پورٹل کا پیش منظر نہیں دیکھ سکتے۔',
  'errors.preview_read_only': 'یہ پیش منظر ہے: پیش منظر کے دوران کچھ بھی تبدیل نہیں کیا جا سکتا۔',
  'errors.private_key_unreadable':
    'نجی کلید پڑھی نہیں جا سکی: اسے غیر خفیہ PEM فارمیٹ میں چسپاں کریں۔',
  'errors.privilege_escalation': 'آپ وہ رسائی نہیں دے سکتے جو خود آپ کے پاس نہیں۔',
  'errors.problem_closed': '{{display_id}} بند ہے، اس لیے ضم نہیں ہو سکتا۔',
  'errors.purchase_order_action_not_allowed': 'اس حیثیت کے خریداری آرڈر پر یہ نہیں ہو سکتا۔',
  'errors.purchase_order_action_refused': 'یہ خریداری آرڈر ابھی اس کے لیے تیار نہیں۔',
  'errors.purchase_order_invoice_not_found': 'یہ انوائس اب موجود نہیں۔',
  'errors.purchase_order_line_not_found': 'یہ سطر موجود نہیں یا ہٹا دی گئی۔',
  'errors.purchase_order_not_deletable':
    'صرف مسودہ یا منسوخ خریداری آرڈر ردی کی ٹوکری میں جا سکتا ہے۔',
  'errors.purchase_order_not_editable': 'صرف مسودہ خریداری آرڈر بدلا جا سکتا ہے۔',
  'errors.purchase_order_not_found': 'یہ خریداری آرڈر موجود نہیں یا حذف کر دیا گیا۔',
  'errors.purchase_order_not_invoiceable': 'انوائس صرف سامان وصول ہونے کے بعد درج کی جا سکتی ہے۔',
  'errors.purchase_order_not_receivable':
    'سامان صرف آرڈر شدہ خریداری آرڈر کے مقابل وصول کیا جا سکتا ہے۔',
  'errors.quick_sign_in_not_configured':
    'اس اسٹیک پر فوری سائن اِن سیٹ اپ نہیں: make dev-quick-sign-in چلائیں۔',
  'errors.quick_sign_in_refused': 'Keycloak نے یہ فوری سائن اِن مسترد کر دیا۔',
  'errors.quick_sign_in_wait':
    'اس کردار نے پچھلے 30 سیکنڈ میں دو بار سائن اِن کیا۔ {{seconds}} سیکنڈ بعد دوبارہ کوشش کریں۔',
  'errors.range_not_satisfiable': 'فائل کا یہ حصہ موجود نہیں۔',
  'errors.rate_limited': 'بہت زیادہ درخواستیں۔ براہِ کرم ذرا انتظار کر کے دوبارہ کوشش کریں۔',
  'errors.read_only_mode':
    'آپ کا ادارہ صرف پڑھنے کی حالت میں ہے۔ آپ ڈیٹا دیکھ اور برآمد کر سکتے ہیں، لیکن لائسنس کی تجدید تک تبدیلیاں رکی ہوئی ہیں۔',
  'errors.realtime_channel_denied':
    'آپ اب اسے براہِ راست نہیں دیکھ سکتے۔ تازہ ترین ڈیٹا دیکھنے کے لیے صفحہ دوبارہ لوڈ کریں۔',
  'errors.realtime_not_configured':
    'اس سرور پر براہِ راست اپ ڈیٹس ترتیب نہیں دی گئیں۔ تازہ ترین ڈیٹا دیکھنے کے لیے صفحہ دوبارہ لوڈ کریں۔',
  'errors.reauth_failed': 'تصدیق نہ ہو سکی کہ یہ آپ ہیں۔ کچھ نہیں بدلا۔',
  'errors.reauth_required':
    'جاری رکھنے کے لیے تصدیق کریں کہ یہ آپ ہیں: دوبارہ سائن اِن کریں، پھر ایک بار پھر کوشش کریں۔',
  'errors.reauth_unavailable':
    'آپ کی تنظیم آپ کو ایسے فراہم کنندہ کے ذریعے سائن اِن کرتی ہے جو درخواست پر دوبارہ تصدیق نہیں کر سکتا۔ ایڈمنسٹریٹر سے کہیں۔',
  'errors.receive_by_approver':
    'آپ نے یہ خریداری آرڈر منظور کیا، اس لیے کسی اور کو اسے وصول کرنا ہوگا۔',
  'errors.receiving_unavailable':
    'سافٹ ویئر ابھی لائسنس میں وصول نہیں کیا جا سکتا۔ بعد میں کوشش کریں یا منتظم سے پوچھیں۔',
  'errors.recipient_deferred': 'وصول کنندہ کے میل سرور نے بعد میں کوشش کرنے کو کہا۔',
  'errors.recipient_refused': 'میل سرور نے وصول کنندہ رد کر دیا۔',
  'errors.record_closed': 'بند یا منسوخ ریکارڈ تبدیل نہیں ہو سکتے۔',
  'errors.record_not_editable': 'یہ کرنے کے لیے آپ کو ریکارڈ میں ترمیم کا اختیار ہونا چاہیے۔',
  'errors.record_not_found': 'یہ ریکارڈ نہیں ملا، یا آپ اسے نہیں دیکھ سکتے۔',
  'errors.reference_copied': 'حوالہ کاپی ہو گیا',
  'errors.reference_is': 'حوالہ: {{reference}}',
  'errors.release_not_failed':
    'فالو اپ تب پیش کیے جاتے ہیں جب ریلیز کی تعیناتی ناکام ہو یا واپس لی جائے۔',
  'errors.reminded_recently':
    'منظور کنندگان کو {{minutes}} منٹ سے کم پہلے یاد دلایا گیا تھا۔ بعد میں دوبارہ کوشش کریں۔',
  'errors.reminder_not_found': 'یہ یاد دہانی اب موجود نہیں۔',
  'errors.repeat_hit_not_found': 'بار بار واقعات کا یہ مجموعہ اب موجود نہیں۔',
  'errors.repeat_rule_not_found': 'بار بار واقعات کا یہ اصول اب موجود نہیں۔',
  'errors.reply_template_not_found': 'جواب کا یہ سانچہ اب موجود نہیں ہے۔',
  'errors.report_deleted': 'یہ رپورٹ حذف کر دی گئی ہے۔',
  'errors.report_entity_not_found': 'اس قسم کی کوئی چیز رپورٹ کے لیے موجود نہیں۔',
  'errors.report_export_not_found': 'یہ ایکسپورٹ موجود نہیں یا آپ کا نہیں۔',
  'errors.report_export_not_ready':
    'یہ فائل تیار نہیں یا اس کا لنک ختم ہو گیا ہے۔ رپورٹ دوبارہ ایکسپورٹ کریں۔',
  'errors.report_not_allowed': 'آپ کو ان ریکارڈز پر رپورٹس چلانے کی اجازت نہیں۔',
  'errors.report_not_editable':
    'اس رپورٹ کو صرف اس کا مالک یا مشترکہ فولڈرز کا منتظم بدل سکتا ہے۔ اپنی نقل بنانے کے لیے اسے کاپی کریں۔',
  'errors.report_not_found': 'یہ رپورٹ موجود نہیں یا آپ کے ساتھ شیئر نہیں کی گئی۔',
  'errors.report_queue_full':
    'آپ کی تنظیم اس وقت بہت سی رپورٹس چلا رہی ہے۔ چند سیکنڈ بعد دوبارہ کوشش کریں۔',
  // Reports (WP-035)
  'errors.report_schedule_not_found': 'یہ شیڈول موجود نہیں یا آپ کا نہیں۔',
  'errors.report_timeout':
    'رپورٹ {{seconds}} سیکنڈ سے زیادہ لے گئی اور روک دی گئی۔ تاریخ کی حد یا فلٹر محدود کریں اور دوبارہ کوشش کریں۔',
  'errors.request_in_fulfilment':
    'اس درخواست پر عمل درآمد شروع ہو چکا ہے، اس لیے یہ تبدیلی نہیں ہو سکتی۔ عمل درآمد منظور شدہ درخواست کے مطابق ہوتا ہے۔',
  'errors.request_not_awaiting_answers': 'یہ درخواست اب جوابات کی منتظر نہیں ہے۔',
  'errors.request_too_slow':
    'اس میں بہت زیادہ وقت لگا، اس لیے اسے روک دیا گیا۔ محدود تلاش یا فلٹر آزمائیں، یا بعد میں دوبارہ کوشش کریں۔',
  'errors.requester_action_closed':
    'اب آپ اسے تبدیل نہیں کر سکتے: یہ پہلے ہی حل، بند یا منسوخ ہو چکا ہے۔',
  'errors.requester_cancel_not_possible':
    'اس مرحلے پر اسے منسوخ نہیں کیا جا سکتا۔ ٹیم کو بتانے کے لیے جواب بھیجیں۔',
  'errors.requester_cancel_off':
    'آپ کی تنظیم یہاں درخواست گزاروں کو منسوخ کرنے نہیں دیتی۔ اس کے بجائے جواب بھیج کر ٹیم سے کہیں۔',
  'errors.required': 'یہ فیلڈ لازمی ہے۔',
  'errors.resource_access_limit_reached':
    'آپ کی تنظیم کے پاس پہلے ہی {{limit}} ریکارڈ رسائی اصول ہیں، جو زیادہ سے زیادہ حد ہے۔ پہلے ایک ہٹائیں۔',
  'errors.resource_access_rule_not_found': 'ریکارڈ تک رسائی کا یہ اصول اب موجود نہیں۔',
  'errors.restart_at_end': 'چلانے کے لیے کوئی مرحلہ چنیں، اختتام نہیں۔',
  'errors.role_in_use':
    'یہ کردار ابھی صارفین کو تفویض ہے۔ پہلے وہ کردار منتخب کریں جس میں انہیں منتقل کرنا ہے۔',
  'errors.role_not_found': 'یہ رول نہیں ملا۔',
  'errors.rule_not_found': 'یہ قاعدہ اب موجود نہیں۔',
  'errors.rule_refused': '{{message_ur}}',
  'errors.sample_too_large': 'زیادہ سے زیادہ {{max}} نمونہ قدریں استعمال کریں۔',
  'errors.saved_search_limit': 'آپ محفوظ تلاشوں کی حد تک پہنچ گئے ہیں۔ پہلے ایک حذف کریں۔',
  'errors.saved_search_not_found': 'یہ محفوظ تلاش موجود نہیں ہے۔',
  'errors.saved_view_not_found': 'یہ محفوظ منظر اب موجود نہیں، یا یہ آپ کا نہیں۔',
  'errors.scale_value_not_found': 'یہ قدر موجود نہیں۔',
  'errors.server_busy': 'میل سرور مصروف تھا۔',
  'errors.service_account_owner_invalid': 'مالک کے طور پر کوئی فعال ٹیکنیشن منتخب کریں۔',
  'errors.service_category_in_use':
    'اس کیٹیگری میں ابھی آئٹمز یا کیٹیگریز موجود ہیں۔ پہلے انہیں منتقل یا حذف کریں۔',
  'errors.service_category_not_found': 'یہ کیٹیگری موجود نہیں۔',
  'errors.service_identity_managed':
    'یہ ایک کنیکٹر کی اپنی شناخت ہے۔ اسے ایڈمن › انٹیگریشنز سے تبدیل کریں۔',
  'errors.service_identity_role_not_allowed':
    'ورک فلو یا کنیکٹر یہ کردار نہیں رکھ سکتا: اس سے وہ بدل سکے گا کہ کون کیا کر سکتا ہے۔',
  'errors.service_identity_roles_elsewhere':
    'ورک فلو یا کنیکٹر کی اپنی شناخت کو کردار اس کی اپنی ترتیبات سے ملتے ہیں، یہاں سے نہیں۔',
  'errors.service_unavailable':
    'سروس عارضی طور پر دستیاب نہیں۔ براہِ کرم تھوڑی دیر بعد دوبارہ کوشش کریں۔',
  'errors.session_expired': 'آپ کا سیشن ختم ہو گیا ہے۔ براہِ کرم دوبارہ سائن اِن کریں۔',
  'errors.session_key_still_in_use':
    'یہ سرور شروع نہیں ہو سکتا: سائن اِن کی جو کلید اب فہرست میں نہیں، اس کی ابھی ضرورت ہے۔ کلید دوبارہ فہرست میں شامل کریں۔',
  'errors.session_not_found': 'یہ سیشن پہلے ہی ختم ہو چکا ہے یا آپ کا نہیں ہے۔',
  'errors.siem_destination_name_taken': 'کسی اور منزل کا پہلے سے یہی نام ہے۔',
  'errors.siem_destination_not_found': 'یہ منزل اب موجود نہیں۔',
  'errors.siem_destinations_limit': 'زیادہ سے زیادہ {{max}} منزلیں۔',
  'errors.siem_rotation_open': 'ایک تبدیلی پہلے سے جاری ہے: پہلے پرانا راز ختم کریں۔',
  'errors.sign_in_blocked': 'منتظم نے یہاں آپ کا اکاؤنٹ روک دیا ہے۔ اپنے منتظم سے رابطہ کریں۔',
  'errors.sign_in_not_allowed': 'آپ کے اکاؤنٹ کے لیے سائن اِن بند ہے۔ اپنے منتظم سے رابطہ کریں۔',
  'errors.sign_in_unavailable':
    'سائن اِن عارضی طور پر دستیاب نہیں۔ اگر آپ پہلے سے سائن اِن ہیں تو کام جاری رکھ سکتے ہیں۔',
  'errors.sign_in_unknown_person':
    'آپ کی تنظیم نے ابھی آپ کو SupportX میں شامل نہیں کیا۔ رسائی کے لیے اپنے سروس ڈیسک سے رابطہ کریں۔',
  'errors.site_not_found': 'سائٹ نہیں ملی۔',
  'errors.skip_without_next':
    'اس مرحلے کے بعد کوئی ایک اگلا مرحلہ نہیں، اس لیے اسے چھوڑا نہیں جا سکتا؛ اسے دوبارہ آزمائیں یا کسی منتخب مرحلے سے ورک فلو دوبارہ چلائیں۔',
  'errors.sla_fallback_required':
    'ڈیفالٹ پالیسی حذف نہیں ہو سکتی: یہ تب لاگو ہوتی ہے جب کوئی اور پالیسی لاگو نہ ہو۔',
  'errors.sla_policy_not_found': 'یہ ایس ایل اے پالیسی موجود نہیں یا حذف کر دی گئی ہے۔',
  'errors.sla_reapply_job_not_found': 'دوبارہ لاگو کرنے کا یہ کام موجود نہیں یا ہٹا دیا گیا ہے۔',
  'errors.sla_record_type_not_found': 'اس قسم کے ریکارڈ کے لیے سروس کے اہداف دستیاب نہیں۔',
  'errors.sla_target_done':
    'یہ SLA ہدف پورا ہو چکا ہے یا رک چکا ہے، اس لیے اس کی مقررہ تاریخ اب نہیں بدل سکتی۔',
  'errors.sla_target_not_found': 'اس واقعے کا ایسا کوئی SLA ہدف نہیں ہے۔',
  'errors.sla_test_record_not_found': 'یہ ریکارڈ موجود نہیں یا آپ کے لیے دستیاب نہیں۔',
  'errors.software_allocation_exists': 'یہ لائسنس یہاں پہلے سے مختص ہے۔',
  'errors.software_allocation_not_found': 'یہ تخصیص نہیں ملی۔',
  'errors.software_category_exists': 'کسی اور زمرے کا یہی نام ہے۔',
  'errors.software_category_in_use_one':
    '1 سافٹ ویئر ٹائٹل یہ زمرہ استعمال کرتا ہے۔ پہلے اسے منتقل کریں۔',
  'errors.software_category_in_use_other':
    '{{count}} سافٹ ویئر ٹائٹلز یہ زمرہ استعمال کرتے ہیں۔ پہلے انہیں منتقل کریں۔',
  'errors.software_category_not_found': 'یہ زمرہ نہیں ملا۔',
  'errors.software_installation_exists': 'یہ سافٹ ویئر اس اثاثے پر پہلے سے انسٹال ہے۔',
  'errors.software_installation_not_found': 'یہ تنصیب نہیں ملی۔',
  'errors.software_licence_allocated_one': 'اس لائسنس کی 1 سیٹ مختص ہے۔ پہلے اسے آزاد کریں۔',
  'errors.software_licence_allocated_other':
    'اس لائسنس کی {{count}} سیٹیں مختص ہیں۔ پہلے انہیں آزاد کریں۔',
  'errors.software_licence_full':
    'اس لائسنس کی تمام {{allowed}} نشستیں استعمال میں ہیں۔ ایک واپس لیں یا مزید خریدیں۔',
  'errors.software_licence_keys_unreadable':
    'یہ لائسنس کیز ابھی پڑھی نہیں جا سکتیں۔ بعد میں کوشش کریں یا منتظم سے رابطہ کریں۔',
  'errors.software_licence_not_found': 'یہ لائسنس نہیں ملا۔',
  'errors.software_licence_right_in_use':
    'اس حق کو ابھی ایک مختص نشست استعمال کر رہی ہے۔ پہلے وہ نشست واپس لیں۔',
  'errors.software_licence_type_built_in':
    'پہلے سے موجود لائسنس قسم میں صرف اختیارات بدلے جا سکتے ہیں، اور اسے ہٹایا نہیں جا سکتا۔',
  'errors.software_licence_type_exists': 'اس نام کی ایک اور لائسنس قسم پہلے سے موجود ہے۔',
  'errors.software_licence_type_in_use_one': '1 لائسنس یہ قسم استعمال کرتا ہے۔ پہلے اسے بدلیں۔',
  'errors.software_licence_type_in_use_other':
    '{{count}} لائسنس یہ قسم استعمال کرتے ہیں۔ پہلے انہیں بدلیں۔',
  'errors.software_licence_type_not_found': 'یہ لائسنس قسم نہیں ملی۔',
  'errors.software_licence_upgraded_one':
    '1 اپ گریڈ لائسنس اس لائسنس کا حوالہ دیتا ہے۔ پہلے اسے ہٹائیں۔',
  'errors.software_licence_upgraded_other':
    '{{count}} اپ گریڈ لائسنس اس لائسنس کا حوالہ دیتے ہیں۔ پہلے انہیں ہٹائیں۔',
  'errors.software_manufacturer_exists': 'کسی اور مینوفیکچرر کا یہی نام ہے۔',
  'errors.software_manufacturer_not_found': 'یہ مینوفیکچرر نہیں ملا۔',
  'errors.software_merge_same': 'مینوفیکچرر کو اسی میں ضم نہیں کیا جا سکتا۔',
  'errors.software_merge_title_clash':
    'دونوں مینوفیکچررز کے پاس ایک ہی نام اور ورژن کا ٹائٹل ہے۔ پہلے ایک کا نام بدلیں۔',
  'errors.software_title_exists':
    'اس مینوفیکچرر کے لیے اس نام اور ورژن کا سافٹ ویئر ٹائٹل پہلے سے موجود ہے۔',
  'errors.software_title_not_a_suite': 'یہ ٹائٹل سوئٹ نہیں ہے۔',
  'errors.software_title_not_found': 'یہ سافٹ ویئر ٹائٹل نہیں ملا۔',
  'errors.software_type_built_in': 'بلٹ اِن قسم ہٹائی نہیں جا سکتی۔',
  'errors.software_type_exists': 'کسی اور قسم کا یہی نام ہے۔',
  'errors.software_type_in_use_one': '1 سافٹ ویئر ٹائٹل کی یہ قسم ہے۔ پہلے اسے بدلیں۔',
  'errors.software_type_in_use_other': '{{count}} سافٹ ویئر ٹائٹلز کی یہ قسم ہے۔ پہلے انہیں بدلیں۔',
  'errors.software_type_not_found': 'یہ سافٹ ویئر قسم نہیں ملی۔',
  'errors.special_hours_not_found': 'یہ مخصوص اوقات موجود نہیں یا ہٹا دیے گئے ہیں۔',
  'errors.sso_not_tested': 'چالو کرنے سے پہلے سیٹ اپ کو ایک سائن اِن سے آزمائیں۔',
  'errors.sso_provider_limit': 'آپ زیادہ سے زیادہ {{max}} سنگل سائن آن سیٹ اپ رکھ سکتے ہیں۔',
  'errors.sso_provider_missing':
    'یہ سیٹ اپ سائن اِن کی سروس میں موجود نہیں۔ اسے ہٹا کر دوبارہ شامل کریں۔',
  'errors.sso_provider_not_found': 'یہ سنگل سائن آن سیٹ اپ نہیں ملا۔',
  'errors.sso_provider_not_this_tenant':
    'آپ نے کسی دوسری تنظیم کے شناختی فراہم کنندہ کے ذریعے سائن اِن کیا ہے۔ اپنی تنظیم کے سائن اِن صفحے سے سائن اِن کریں۔',
  'errors.sso_provider_refused':
    'سائن اِن کی سروس نے یہ ترتیبات قبول نہیں کیں۔ انہیں جانچ کر دوبارہ کوشش کریں۔',
  'errors.sso_required':
    'آپ کی تنظیم سنگل سائن آن کا تقاضا کرتی ہے۔ پاس ورڈ کے بجائے اپنی تنظیم کے اکاؤنٹ سے سائن اِن کریں۔',
  'errors.sso_required_needs_break_glass':
    'سنگل سائن آن لازمی کرنے سے پہلے کم از کم ایک ہنگامی منتظم، دو مرحلہ سائن اِن کے ساتھ، مقرر کریں۔',
  'errors.sso_secret_not_kept':
    'سائن اِن کی سروس نے اس سیٹ اپ کا کلائنٹ سیکرٹ کھو دیا۔ کچھ محفوظ نہیں ہوا؛ کلائنٹ سیکرٹ دوبارہ درج کر کے محفوظ کریں۔',
  'errors.sso_switch_off_first':
    'رابطے کا طریقہ بدلنے سے پہلے سیٹ اپ بند کریں، تاکہ کوئی باہر نہ رہ جائے۔',
  'errors.sso_switched_off': 'آزمانے سے پہلے سیٹ اپ چالو کریں یا اسے بدلیں۔',
  'errors.sso_test_not_found': 'یہ آزمائش ختم ہو گئی۔ نئی شروع کریں۔',
  'errors.stage_move_not_allowed':
    'موجودہ حیثیت سے یہ منتقلی ممکن نہیں۔ تازہ ترین دیکھنے کے لیے دوبارہ لوڈ کریں۔',
  'errors.stage_move_refused': 'اس منتقلی سے پہلے کچھ کام باقی ہے۔ ریکارڈ پر وجوہات دیکھیں۔',
  'errors.stage_not_found': 'یہ مرحلہ موجود نہیں۔',
  'errors.stage_path_disabled': 'یہ راستہ نئے ریکارڈز کے لیے بند ہے۔',
  'errors.stage_status_system_only': 'یہ حیثیت صرف منظوری کے فیصلے سے لگتی ہے۔',
  'errors.standard_change_locked':
    'معیاری تبدیلی اپنا منصوبہ منظور شدہ حالت میں رکھتی ہے۔ اسے بدلنے سے یہ عام تبدیلی بن جائے گی، جسے عام منظوری درکار ہے۔',
  'errors.status_not_found': 'یہ حالت اب موجود نہیں۔',
  'errors.storage_not_configured': 'اس تنصیب کے لیے فائل اسٹوریج ترتیب نہیں دی گئی۔',
  'errors.storage_quota_exceeded':
    'آپ کی تنظیم کا فائل اسٹوریج بھر گیا ہے ({{used_gb}} از {{limit_gb}} GB)۔',
  'errors.storage_unavailable':
    'فائل اسٹوریج تک رسائی نہیں ہو سکی۔ بعد میں کوشش کریں یا منتظم سے رابطہ کریں۔',
  'errors.support_grant_inactive':
    'یہ سپورٹ رسائی ختم ہو چکی ہے یا ابھی شروع نہیں ہوئی۔ ادارے کے منتظم سے پوچھیں۔',
  'errors.support_grant_not_found': 'یہ سپورٹ رسائی نہیں ملی۔',
  'errors.support_grant_not_open':
    'یہ سپورٹ رسائی پہلے ہی ختم ہو چکی ہے، اس لیے اسے بدلا نہیں جا سکتا۔',
  'errors.support_link_invalid':
    'یہ لنک استعمال نہیں ہو سکتا۔ ہو سکتا ہے یہ استعمال ہو چکا ہو، اس کی میعاد ختم ہو گئی ہو یا رسائی ختم ہو گئی ہو۔ ادارے کے منتظم سے نیا لنک بھیجنے کو کہیں۔',
  'errors.support_link_not_resendable':
    'نیا لنک صرف انجینئر کے پہلے سائن اِن سے پہلے، اور ای میل سے تصدیق شدہ رسائی کے لیے بھیجا جا سکتا ہے۔',
  'errors.support_sign_in_brokered':
    'Extravis سپورٹ اکاؤنٹ صرف اپنے پاس ورڈ اور دوسرے مرحلے سے سائن اِن کرتا ہے، آپ کے ادارے کے سائن اِن فراہم کنندہ سے کبھی نہیں۔',
  'errors.survey_already_answered': 'اس سروے کا جواب پہلے ہی دیا جا چکا ہے۔ شکریہ۔',
  'errors.survey_anonymity_locked':
    'اس سروے نے جواب دینے والوں سے گمنامی کا وعدہ کیا تھا، اس لیے یہ گمنام رہے گا۔',
  'errors.survey_definition_conflict':
    'ایک اور فعال سروے پہلے ہی اس قسم کے ریکارڈ کے لیے ہے۔ پہلے اسے غیر فعال کریں۔',
  'errors.survey_definition_not_found': 'یہ سروے موجود نہیں یا آپ اسے نہیں دیکھ سکتے۔',
  'errors.survey_draft_exists':
    'اس سروے کا ایک مسودہ پہلے ہی کھلا ہے۔ اسی مسودے میں ترمیم جاری رکھیں۔',
  'errors.survey_expired': 'یہ سروے بند ہو چکا ہے۔',
  'errors.survey_invite_not_found':
    'اس سروے کا لنک کام نہیں کرتا۔ ہو سکتا ہے اس کا جواب پہلے ہی دیا جا چکا ہو۔',
  'errors.survey_no_draft': 'اس سروے کا کوئی مسودہ کھلا نہیں ہے۔ تبدیلیوں کے لیے ایک کھولیں۔',
  'errors.survey_not_published': 'فعال کرنے سے پہلے اس سروے کو شائع کریں۔',
  'errors.survey_retired': 'یہ سروے ریٹائر ہو چکا ہے اور اب بدل نہیں سکتا۔',
  'errors.survey_test_mail_off':
    'باہر جانے والی ای میل ترتیب نہیں دی گئی، اس لیے آزمائش نہیں بھیجی جا سکتی۔',
  'errors.survey_test_no_address': 'آپ کے اکاؤنٹ میں آزمائش بھیجنے کے لیے کوئی ای میل پتہ نہیں ہے۔',
  'errors.survey_test_not_published': 'آزمائش بھیجنے سے پہلے اس سروے کو شائع کریں۔',
  'errors.survey_version_not_found': 'سروے کا یہ ورژن موجود نہیں۔',
  'errors.survivor_is_a_child':
    '{{display_id}} کسی اور واقعے کا ذیلی ہے، اس لیے یہ ذیلی واقعات نہیں لے سکتا۔',
  'errors.system_calendar_required':
    'ہر ادارہ یہ کیلنڈر رکھتا ہے، اس لیے اسے حذف نہیں کیا جا سکتا۔',
  'errors.system_role_immutable': 'پہلے سے موجود کردار تبدیل یا حذف نہیں کیے جا سکتے۔',
  'errors.system_role_not_deletable':
    'بلٹ ان رولز حذف نہیں کیے جا سکتے۔ اپنا ورژن بنانے کے لیے رول کی نقل بنائیں۔',
  'errors.task_blocked': 'یہ کام پہلے {{task}} کے مکمل ہونے کا انتظار کرتا ہے۔',
  'errors.task_template_not_found': 'کاموں کا یہ سانچہ اب موجود یا پیش نہیں ہے۔',
  'errors.technician_limit_reached':
    'آپ کے ادارے کے پلان میں ٹیکنیشن کی تمام نشستیں استعمال میں ہیں۔ نشست خالی کرنے یا مزید شامل کرنے کے لیے اپنے منتظم سے کہیں۔',
  'errors.technicians_only': 'صرف ٹیکنیشن دوسرے صارفین کو دیکھ سکتا ہے۔',
  'errors.template_not_found': 'یہ سانچہ اب موجود نہیں۔',
  'errors.templates_not_found': 'کچھ ٹیمپلیٹس یہاں اس قسم کے ریکارڈ کے ٹیمپلیٹس نہیں ({{count}})۔',
  'errors.tenant_admin_is_technician':
    'ٹیننٹ منتظم ٹیکنیشن ہی رہتا ہے۔ پہلے منتظم کا کردار ہٹائیں۔',
  'errors.tenant_has_an_admin': 'اس ادارے کا پہلے سے ایک منتظم موجود ہے۔',
  'errors.tenant_not_found': 'آپ کا ادارہ نہیں مل سکا۔',
  'errors.tenant_not_provisioned':
    'آپ کا ادارہ ابھی SupportX میں ترتیب نہیں دیا گیا۔ براہِ کرم اپنے منتظم سے رابطہ کریں۔',
  'errors.tenant_suspended': 'آپ کے ادارے کی رسائی معطل ہے۔',
  'errors.test_answer_one_of': 'ایک وقت میں ایک چیز کا جواب دیں: مرحلہ، تبدیلی یا گھڑی۔',
  'errors.timer_not_running': 'اس ریکارڈ پر آپ کا کوئی ٹائمر نہیں چل رہا۔',
  'errors.timer_record_done':
    'یہ ریکارڈ حل یا بند ہو چکا ہے۔ اس کے بجائے وقت کو ورک لاگ کے طور پر درج کریں۔',
  'errors.timer_running': 'اس ریکارڈ پر آپ کا ٹائمر پہلے سے چل رہا ہے۔',
  'errors.too_many_favourites': 'آپ زیادہ سے زیادہ {{max}} رپورٹس کو ستارہ لگا سکتے ہیں۔',
  'errors.too_many_files': 'ایک ساتھ بہت زیادہ فائلیں: زیادہ سے زیادہ {{max}}۔',
  'errors.too_many_keywords': 'زیادہ سے زیادہ 30 کلیدی الفاظ لکھیں۔',
  'errors.too_many_moves': 'ایک لائف سائیکل میں زیادہ سے زیادہ {{max}} منتقلیاں ہو سکتی ہیں۔',
  'errors.too_many_reminders':
    'اس درخواست کے منظور کنندگان کو پہلے ہی {{max}} بار یاد دلایا جا چکا ہے۔',
  'errors.too_many_rules': 'ہر ریکارڈ قسم کے لیے زیادہ سے زیادہ {{max}} قاعدے۔',
  'errors.topic_name_too_long': 'کسی موضوع کا نام 120 حروف سے لمبا ہے۔',
  'errors.topic_path_empty_part': 'موضوع کے راستے میں دو ترچھی لکیروں کے بیچ خالی حصہ ہے۔',
  'errors.topic_too_deep': 'موضوعات زیادہ سے زیادہ 6 درجے گہرے ہو سکتے ہیں۔',
  'errors.transition_condition_not_met':
    'حالت کی یہ تبدیلی اس وقت اس ریکارڈ پر آپ کے لیے دستیاب نہیں۔',
  'errors.transition_not_allowed': 'حالت کی یہ تبدیلی اس ریکارڈ پر آپ کے لیے دستیاب نہیں۔',
  'errors.transition_not_found': 'حالت کی یہ تبدیلی لائف سائیکل کا حصہ نہیں۔',
  'errors.trusted_certificate_not_found': 'یہ سرٹیفکیٹ اب فہرست میں نہیں ہے۔',
  'errors.trusted_certificates_installation_admin_only':
    'صرف اس انسٹالیشن کے ایڈمن ہی قابلِ بھروسا سرٹیفکیٹ سنبھال سکتے ہیں۔',
  'errors.trusted_certificates_operator_only':
    'اس انسٹالیشن کے قابلِ بھروسا سرٹیفکیٹ اس کا آپریٹر سرور پر سنبھالتا ہے۔',
  'errors.unauthenticated': 'جاری رکھنے کے لیے براہِ کرم سائن اِن کریں۔',
  'errors.unknown_article_type': 'مضمون کی یہ قسم موجود نہیں یا بند ہے۔',
  'errors.unknown_record_type': 'اس قسم کے ریکارڈ کے لیے آٹومیشن دستیاب نہیں۔',
  'errors.unsupported_media_type': 'یہ فائل یا مواد کی قسم معاون نہیں۔',
  'errors.user_disabled': 'آپ کا اکاؤنٹ غیر فعال کر دیا گیا ہے۔ براہِ کرم اپنے منتظم سے رابطہ کریں۔',
  'errors.user_email_conflict':
    'آپ کے ادارے میں ایک اور اکاؤنٹ پہلے سے یہ ای میل پتہ استعمال کرتا ہے۔',
  'errors.user_not_found': 'صارف نہیں ملا۔',
  'errors.validation_failed': 'کچھ فیلڈز پر توجہ درکار ہے۔',
  'errors.value_too_long': 'یہ قدر بہت لمبی ہے۔',
  'errors.vendor_in_use':
    'ریکارڈز ابھی بھی اس وینڈر کا نام لیتے ہیں ({{used}})۔ اس کے بجائے اسے غیر فعال کریں۔',
  'errors.vendor_not_found': 'یہ وینڈر اب موجود نہیں۔',
  'errors.vendor_support_drafts_only':
    'Extravis سپورٹ اکاؤنٹ صرف ورک فلو کے مسودے محفوظ کرتا ہے۔ ٹیننٹ ایڈمن انہیں شائع، فعال، حذف اور چلاتا ہے۔',
  'errors.vendor_support_grants_open': 'پہلے کھلی سپورٹ رسائی ختم کریں، پھر وینڈر سپورٹ بند کریں۔',
  'errors.vendor_support_no_ai': 'Extravis سپورٹ اکاؤنٹ AI کی خصوصیات استعمال نہیں کر سکتا۔',
  'errors.vendor_support_roles_from_grant':
    'Extravis سپورٹ اکاؤنٹ کو رسائی صرف اپنی اجازت سے ملتی ہے، کبھی کسی کردار یا گروپ سے نہیں۔',
  'errors.vendor_support_tenant_admin_only':
    'صرف ادارے کے منتظمین وینڈر سپورٹ رسائی کا انتظام کر سکتے ہیں۔',
  'errors.vendor_support_type_fixed': 'Extravis سپورٹ اکاؤنٹ کی قسم تبدیل نہیں کی جا سکتی۔',
  'errors.version_conflict':
    'آپ کے کھولنے کے بعد کسی اور نے یہ آئٹم محفوظ کر دیا۔ ان کی تبدیلیاں دیکھنے کے لیے دوبارہ لوڈ کریں۔',
  'errors.view_share_not_allowed': 'آپ یہ منظر اس سامعین کے ساتھ شیئر نہیں کر سکتے۔',
  'errors.window_not_found': 'یہ ونڈو موجود نہیں، یا ہٹا دی گئی۔',
  'errors.withdraw_not_allowed': 'صرف درخواست گزار یہ درخواست واپس لے سکتا ہے۔',
  'errors.withdraw_not_pending': 'صرف منظوری کی منتظر درخواست واپس لی جا سکتی ہے۔',
  'errors.work_item_asset_not_found': 'یہ اثاثہ اب ریکارڈ سے منسلک نہیں۔',
  'errors.work_item_ci_not_found': 'یہ کنفیگریشن آئٹم اب ریکارڈ سے منسلک نہیں ہے۔',
  'errors.work_item_link_not_found': 'یہ ربط اب موجود نہیں۔',
  'errors.work_item_not_found': 'یہ ریکارڈ موجود نہیں یا آپ اسے نہیں دیکھ سکتے۔',
  'errors.work_item_task_not_found': 'یہ کام اب موجود نہیں۔',
  'errors.work_item_type_not_found': 'اس قسم کا کوئی ریکارڈ نہیں۔',
  'errors.work_item_view_not_found': 'یہ محفوظ ویو اب موجود نہیں، یا آپ کے ساتھ شیئر نہیں کیا گیا۔',
  'errors.work_item_worklog_not_found': 'یہ ورک لاگ اب موجود نہیں۔',
  'errors.workflow_already_running': 'یہ ورک فلو اس ریکارڈ پر پہلے سے چل رہا ہے۔',
  'errors.workflow_disabled': 'یہ ورک فلو بند ہے، اس لیے شروع نہیں ہو سکتا۔',
  'errors.workflow_file_other_tenant':
    'یہ فائل کسی اور ادارے کی ہے، اس لیے اس میں نامزد افراد، گروپس اور ٹیمپلیٹس آپ کے نہیں۔ اسے وہیں امپورٹ کریں جہاں سے ایکسپورٹ کیا گیا تھا۔',
  'errors.workflow_file_too_large': 'یہ فائل بہت بڑی ہے (حد {{max}} بائٹس ہے)۔',
  'errors.workflow_has_problems': 'شائع کرنے سے پہلے ورک فلو کے مسائل درست کریں۔',
  'errors.workflow_has_running_instances':
    'اس ورک فلو کے ابھی رنز چل رہے ہیں ({{count}})۔ اس کے بجائے اسے غیر فعال کریں، یا پہلے انہیں روکیں۔',
  'errors.workflow_instance_changed':
    'آپ کے کھولنے کے بعد یہ ورک فلو بدل گیا۔ دوبارہ لوڈ کر کے پھر کوشش کریں۔',
  'errors.workflow_instance_not_found': 'ورک فلو کا یہ رن نہیں ملا۔',
  'errors.workflow_job_not_found': 'یہ جاب نہیں ملی۔',
  'errors.workflow_move_without_action':
    'یہ ورک فلو قدم ریکارڈ منتقل کرتا ہے مگر کوئی حالت کی منتقلی نہیں بتاتا۔ ورک فلو میں ایک منتخب کریں۔',
  'errors.workflow_name_taken': 'اس ریکارڈ کی قسم کے لیے اس نام کا ورک فلو پہلے سے موجود ہے۔',
  'errors.workflow_not_found': 'ورک فلو نہیں ملا۔',
  'errors.workflow_not_published': 'پہلے ورک فلو شائع کریں۔',
  'errors.workflow_test_run_changed':
    'آپ کے کھولنے کے بعد یہ ٹیسٹ رن آگے بڑھ گیا۔ دوبارہ لوڈ کر کے پھر کوشش کریں۔',
  'errors.workflow_test_run_not_found': 'یہ ٹیسٹ رن نہیں ملا۔',
  'errors.workflow_unreadable':
    'یہ مسودہ ابھی ورک فلو کے طور پر پڑھا نہیں جا سکتا۔ پہلے اس کے مسائل درست کریں۔',
  'errors.workflow_version_not_found': 'ورک فلو کا یہ ورژن نہیں ملا۔',
  'errors.workflow_wrong_record_type': 'یہ ورک فلو کسی اور قسم کے ریکارڈ کے لیے ہے۔',
  'errors.worklog_record_closed': 'یہاں بند ریکارڈ پر وقت درج یا تبدیل نہیں کیا جا سکتا۔',
  'errors.would_lose_access':
    'اس تبدیلی کے بعد آپ {{display_id}} نہیں دیکھ سکیں گے۔ حوالے کرنے کے لیے تصدیق کریں۔',
};

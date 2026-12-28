import type { LabelResource } from '../en';

// notifications labels (see ../README.md).
export const ur: LabelResource = {
  'assignee_unavailable.away': 'غیر حاضر پر ہیں',
  'assignee_unavailable.inactive': 'اب فعال نہیں',
  'assignee_unavailable.not_in_group': 'اب اس گروپ میں نہیں',
  'delivery_reason.authentication_failed': 'میل سرور نے SupportX کا سائن اِن رد کر دیا',
  'delivery_reason.email_channel_not_configured': 'ای میل چینل ترتیب نہیں دیا گیا',
  'delivery_reason.gave_up': 'ہر کوشش کے بعد بھی ناکام',
  'delivery_reason.mail_not_configured': 'باہر جانے والی میل ترتیب نہیں دی گئی',
  'delivery_reason.mail_refused': 'پیغام لکھے گئے انداز میں نہیں بھیجا جا سکا',
  'delivery_reason.message_refused': 'میل سرور نے پیغام رد کر دیا',
  'delivery_reason.no_address': 'درخواست گزار کا کوئی ای میل پتہ نہیں',
  'delivery_reason.not_notified': 'درخواست گزار کو اس بارے میں ای میل نہیں جاتی',
  'delivery_reason.not_sent_in_time': 'نہیں بھیجا گیا: 7 دن میں میل ترتیب نہیں دی گئی',
  'delivery_reason.recipient_deferred': 'وصول کنندہ کے میل سرور نے بعد میں کوشش کرنے کو کہا',
  'delivery_reason.recipient_refused': 'وصول کنندہ کے میل سرور نے پتہ رد کر دیا',
  'delivery_reason.server_busy': 'میل سرور مصروف تھا',
  'delivery_reason.server_unavailable': 'میل سرور تک رسائی نہیں ہو سکی',
  'delivery_state.failed': 'بھیجنا ناکام ہوا',
  'delivery_state.not_sent': 'نہیں بھیجا گیا',
  'delivery_state.queued': 'بھیجا جا رہا ہے',
  'delivery_state.received': 'موصول',
  'delivery_state.retrying': 'دوبارہ کوشش جاری',
  'delivery_state.sent': 'بھیج دیا گیا',
  'delivery_state.waiting': 'میل ترتیب دیے جانے کا انتظار',
  'erasure_count.deliveries_deleted': 'اطلاعات کی ترسیلات حذف کی گئیں',
  'erasure_count.notifications_deleted': 'ایپ کے اندر اطلاعات حذف کی گئیں',
  'erasure_count.preferences_deleted': 'اطلاعات کی ترجیحات حذف کی گئیں',
  'event_delivery.stalled.body':
    'اطلاعات، براہ راست اپ ڈیٹس اور ایکسپورٹس میں تاخیر ہے۔ کچھ ضائع نہیں ہوگا: سروس بحال ہوتے ہی یہ بھیج دیے جائیں گے۔',
  'event_delivery.stalled.title': 'واقعات کی ترسیل رکی ہوئی ہے',
  'event_delivery_state.ok': 'ترسیل جاری',
  'event_delivery_state.stalled': 'رکی ہوئی',
  'group_notifications.audience.head': 'صرف گروپ کا سربراہ',
  'group_notifications.audience.members': 'تمام اراکین',
  'group_notifications.audience.off': 'بند',
  'group_notifications.help':
    'اس گروپ کو اس کے اپنے ریکارڈز کی خبر دیں۔ یہ کسی اور ترتیب کے بغیر خود کام کرتی ہیں اور تنظیم کے اطلاعی قاعدے کی شرائط استعمال نہیں کرتیں۔ ہر شخص کو صرف ان ریکارڈز کی خبر دی جاتی ہے جو وہ دیکھ سکتا ہے۔',
  'group_notifications.save': 'اطلاعات محفوظ کریں',
  'group_notifications.saved': 'گروپ کی اطلاعات محفوظ ہو گئیں۔',
  'group_notifications.title': 'اطلاعات',
  'group_notifications.turned_off':
    'اطلاعی قواعد میں پوری تنظیم کے لیے بند کیا گیا، اس لیے اس گروپ کے لیے بھی بند ہے۔',
  'group_notifications.updated_warning':
    'ہر اپ ڈیٹ آپ کے منتخب پورے حلقے کو بتاتی ہے (دس منٹ میں کئی ترامیم پر ایک پیغام جاتا ہے)۔',
  'notice.approval_link.link_only':
    'یہ لنک صرف ایک بار اور صرف آپ کے لیے کام کرتا ہے۔ آپ سائن ان کیے بغیر اس سے فیصلہ کر سکتے ہیں۔',
  'notice.approval_link.sign_in': 'یہ لنک سائن ان کے بعد صرف آپ کے لیے، ایک بار کام کرتا ہے۔',
  'notice.custom_field.seal_opening': 'قدروں کو کھولنا',
  'notice.custom_field.seal_sealing': 'قدروں کی مہر بندی',
  'notice.sign_in_secret.days_1': 'ایک دن کے اندر ختم ہو جائے گی',
  'notice.sign_in_secret.days_30': '30 دن میں ختم ہو جائے گی',
  'notice.sign_in_secret.days_7': '7 دن میں ختم ہو جائے گی',
  'notice.sign_in_secret.expired': 'ختم ہو چکی ہے',
  'notice.sign_in_secret.item_certificate': 'دستخطی سرٹیفکیٹ',
  'notice.sign_in_secret.item_client_secret': 'کلائنٹ کی خفیہ کلید',
  'notice.software_licence.days_30': '30 دن',
  'notice.software_licence.days_60': '60 دن',
  'notice.software_licence.days_7': '7 دن',
  'notification.answers.answer': 'جواب',
  'notification.answers.question': 'سوال',
  'notification.answers.someone': 'کوئی شخص',
  'notification.open_record': '{{id}} کھولیں',
  'notification.table_more_rows_one': 'اور 1 قطار جو یہاں نہیں دکھائی گئی',
  'notification.table_more_rows_other': 'اور {{count}} قطاریں جو یہاں نہیں دکھائی گئیں',
  'notification.table_rows_one': '1 قطار',
  'notification.table_rows_other': '{{count}} قطاریں',
  'notification.test_prefix': '[ٹیسٹ]',
  'notification_area.announcement': 'اعلانات',
  'notification_area.approval_delegation': 'منظوری کی تفویضات',
  'notification_area.asset': 'اثاثے',
  'notification_area.automation_rule': 'آٹومیشن کے اصول',
  'notification_area.break_glass': 'ہنگامی سائن اِن',
  'notification_area.change': 'تبدیلیاں',
  'notification_area.cmdb_ci': 'کنفیگریشن آئٹمز',
  'notification_area.connector': 'کنیکٹرز',
  'notification_area.contract': 'معاہدے',
  'notification_area.custom_field': 'اپنی مرضی کے خانے',
  'notification_area.incident': 'واقعات',
  'notification_area.kb_article': 'علمی ذخیرہ',
  'notification_area.kb_reminder_digest': 'علمی ذخیرے کی یاد دہانیاں',
  'notification_area.licence': 'لائسنس',
  'notification_area.mailbox': 'میل',
  'notification_area.outgoing_mail': 'جانے والی میل',
  'notification_area.problem': 'مسائل',
  'notification_area.problem_repeat': 'مسائل',
  'notification_area.purchase_order': 'پرچیز آرڈرز',
  'notification_area.release': 'ریلیزز',
  'notification_area.reminder': 'یاد دہانیاں',
  'notification_area.report_schedule': 'شیڈول شدہ رپورٹس',
  'notification_area.rule_step': 'قواعد اور ایسکلیشن',
  'notification_area.security': 'سیکیورٹی اطلاعات',
  'notification_area.service_account': 'سروس اکاؤنٹس',
  'notification_area.service_request': 'سروس کی درخواستیں',
  'notification_area.sign_in_secret': 'سائن اِن کے سرٹیفکیٹ اور خفیہ کلیدیں',
  'notification_area.software_licence': 'سافٹ ویئر لائسنس',
  'notification_area.support_grant': 'وینڈر سپورٹ رسائی',
  'notification_area.task': 'کام',
  'notification_area.vendor_document': 'وینڈر دستاویزات',
  'notification_area.verified_domain': 'تصدیق شدہ ڈومینز',
  'notification_area.work_item_view': 'محفوظ منظر',
  'notification_category.approval': 'منظوریاں',
  'notification_category.assignment': 'تفویض',
  'notification_category.conversation': 'جوابات اور نوٹس',
  'notification_category.created': 'نئے ریکارڈ',
  'notification_category.following': 'فالو کرنا',
  'notification_category.mention': 'تذکرے',
  'notification_category.status': 'حالت کی تبدیلیاں',
  'notification_category.workflow': 'ورک فلو پیغامات',
  'notification_channel.email': 'ای میل',
  'notification_channel.in_app': 'ایپ میں',
  'notification_condition_operator.in': 'ان میں سے ایک ہے',
  'notification_condition_operator.not_in': 'ان میں سے کوئی نہیں',
  'notification_event.announcement.ended': 'آپ کا فالو کردہ اعلان ختم ہوا',
  'notification_event.announcement.updated': 'آپ کا فالو کردہ اعلان اپ ڈیٹ ہوا',
  'notification_event.approval_delegation.changed': 'منظوری کی تفویض تبدیل کی گئی',
  'notification_event.approval_delegation.ended': 'منظوری کی تفویض ختم ہوئی',
  'notification_event.approval_delegation.set': 'منظوری کی تفویض مقرر کی گئی',
  'notification_event.asset.ack_disputed': 'اثاثے کے حامل نے اعتراض کیا',
  'notification_event.asset.ack_requested': 'آپ کو اثاثہ دیا گیا: براہ کرم تصدیق کریں',
  'notification_event.asset.erased_holder_items':
    'جس فرد کو مٹایا جا رہا ہے اس کے پاس ابھی اثاثے ہیں',
  'notification_event.asset.loan_due': 'ادھار کل واپس کرنا ہے',
  'notification_event.asset.loan_overdue': 'ادھار کی مدت گزر گئی',
  'notification_event.asset.mentioned': 'اثاثے کے نوٹ میں ذکر',
  'notification_event.asset.overdue_trash_paused':
    'تاخیر سے اسکین کے اصول کا ردی میں منتقل کرنا روک دیا گیا',
  'notification_event.asset.state_changed': 'کسی اثاثے کی حالت بدل گئی',
  'notification_event.asset.stock_low': 'اسٹاک کم از کم پر',
  'notification_event.asset.warranty_expiring': 'وارنٹی جلد ختم ہو رہی ہے',
  'notification_event.automation_rule.failing': 'ایک اصول بار بار ناکام ہو رہا ہے',
  'notification_event.break_glass.signed_in': 'ایک ہنگامی منتظم نے سائن اِن کیا',
  'notification_event.change.approval_fallback': 'تبدیلی کی منظوری جس کا کوئی فیصلہ کرنے والا نہیں',
  'notification_event.change.approval_requested': 'تبدیلی کی منظوری درکار',
  'notification_event.change.approved': 'تبدیلی منظور',
  'notification_event.change.assigned': 'تبدیلی آپ کے سپرد',
  'notification_event.change.backed_out': 'تبدیلی واپس لی گئی',
  'notification_event.change.board_empty': 'تبدیلی بورڈ کا کوئی رکن نہیں',
  'notification_event.change.cab_reminder': 'تبدیلی بورڈ میں آپ کے فیصلے کی منتظر',
  'notification_event.change.clarification': 'تبدیلی کو مزید معلومات درکار',
  'notification_event.change.closed': 'تبدیلی بند',
  'notification_event.change.implementation_failed': 'تبدیلی کا نفاذ ناکام',
  'notification_event.change.implementation_overdue': 'تبدیلی کا نفاذ تاخیر کا شکار',
  'notification_event.change.implemented': 'تبدیلی نافذ',
  'notification_event.change.mentioned': 'تبدیلی پر آپ کا ذکر',
  'notification_event.change.note': 'تبدیلی پر نوٹ',
  'notification_event.change.overridden': 'ہنگامی استثنا استعمال ہوا',
  'notification_event.change.public_reply': 'درخواست گزار کو جواب',
  'notification_event.change.rejected': 'تبدیلی مسترد',
  'notification_event.change.review_due': 'تبدیلی کے جائزے کا وقت',
  'notification_event.change.sent_back': 'منظور شدہ تبدیلی کو دوبارہ منظوری درکار',
  'notification_event.change.status_entered': 'تبدیلی ایک حالت میں داخل ہوئی',
  'notification_event.change.submitted': 'تبدیلی جمع ہوئی',
  'notification_event.change.window_reminder': 'تبدیلی کا وقت جلد شروع',
  'notification_event.cmdb_ci.state_changed': 'کسی کنفیگریشن آئٹم کی حالت بدل گئی',
  'notification_event.connector.failing': 'کنیکٹر نے کام کرنا چھوڑ دیا',
  'notification_event.connector.recovered': 'کنیکٹر دوبارہ کام کر رہا ہے',
  'notification_event.contract.entitlement_low':
    'آپ کے یا آپ کے زیر نگرانی معاہدے کی ایک سطر انتباہ کی حد تک پہنچ گئی',
  'notification_event.contract.renewal_due': 'آپ کے یا آپ کے زیرِ نظر معاہدے کی تجدید کا وقت ہے',
  'notification_event.contract.renewed': 'آپ کا یا آپ کے زیرِ نظر معاہدہ تجدید ہو گیا',
  'notification_event.custom_field.seal_paused': 'حساس فیلڈ کی قدروں کی مہر بندی رک گئی ہے',
  'notification_event.incident.approval_rejected': 'منظوری مسترد ہوئی',
  'notification_event.incident.approval_requested': 'منظوری مانگی گئی',
  'notification_event.incident.assigned': 'واقعہ تفویض ہوا',
  'notification_event.incident.canceled': 'واقعہ منسوخ ہوا',
  'notification_event.incident.cancellation_to_managers':
    'منسوخی کی درخواست سروس ڈیسک مینیجرز کو بھیجی گئی',
  'notification_event.incident.closed': 'واقعہ بند ہوا',
  'notification_event.incident.created': 'نیا واقعہ: وصولی کی تصدیق',
  'notification_event.incident.created_in_group': 'گروپ میں نیا واقعہ',
  'notification_event.incident.follower_added': 'فالوور کے طور پر شامل',
  'notification_event.incident.major_declared': 'بڑا واقعہ قرار دیا گیا',
  'notification_event.incident.major_ended': 'بڑا واقعہ ختم ہوا',
  'notification_event.incident.manual_notice': 'ہاتھ سے بھیجا گیا پیغام',
  'notification_event.incident.mentioned': 'ذکر',
  'notification_event.incident.private_note': 'نجی نوٹ',
  'notification_event.incident.public_note': 'عوامی نوٹ',
  'notification_event.incident.public_reply': 'عوامی جواب',
  'notification_event.incident.reopened': 'واقعہ دوبارہ کھلا',
  'notification_event.incident.requester_replied': 'درخواست گزار نے جواب دیا',
  'notification_event.incident.resolved': 'واقعہ حل ہوا',
  'notification_event.incident.sla_breached': 'ایس ایل اے ہدف میں تاخیر',
  'notification_event.incident.sla_escalated': 'ایس ایل اے ایسکلیشن',
  'notification_event.incident.sla_warning': 'ایس ایل اے کی انتباہی حد آ گئی',
  'notification_event.incident.source_recovered': 'مانیٹرنگ کا ذریعہ بحال، واقعہ کھلا رہا',
  'notification_event.incident.status_changed': 'حالت بدلی',
  'notification_event.incident.updated_in_group': 'گروپ میں واقعہ اپ ڈیٹ ہوا',
  'notification_event.incident.workflow_notice': 'ورک فلو کا پیغام',
  'notification_event.kb_article.approved': 'مضمون منظور ہوا',
  'notification_event.kb_article.expiry_soon': 'مضمون کی میعاد جلد ختم ہو رہی ہے',
  'notification_event.kb_article.feedback':
    'ایک قاری نے تبصرے کے ساتھ کہا کہ مضمون مددگار نہیں تھا',
  'notification_event.kb_article.rejected': 'مضمون واپس بھیجا گیا',
  'notification_event.kb_article.review_due': 'مضمون کے جائزے کا وقت',
  'notification_event.kb_article.review_soon': 'مضمون کا جائزہ قریب ہے',
  'notification_event.kb_article.submitted': 'مضمون جائزے کے لیے بھیجا گیا',
  'notification_event.kb_article.withdrawn': 'مضمون واپس لیا گیا',
  'notification_event.kb_reminder_digest.daily': 'مضامین کی یاد دہانیوں کا روزانہ خلاصہ',
  'notification_event.licence.expiry_warning': 'لائسنس جلد ختم ہو رہا ہے',
  'notification_event.licence.limit_warning': 'پلان کی کوئی حد تقریباً پوری ہو چکی ہے',
  'notification_event.mailbox.credential_expiring':
    'میل باکس ایپ کا سیکرٹ یا سرٹیفکیٹ ختم ہونے والا ہے',
  'notification_event.mailbox.failing': 'میل باکس نے کام کرنا بند کر دیا',
  'notification_event.mailbox.mail_held': 'ایک بھیجنے والا میل باکس کو پیغامات سے بھر رہا ہے',
  'notification_event.outgoing_mail.not_sent': 'ای میلز کبھی نہیں بھیجی گئیں: میل سیٹ اپ نہیں',
  'notification_event.problem.assigned': 'مسئلہ تفویض ہوا',
  'notification_event.problem.closed': 'مسئلہ بند ہوا',
  'notification_event.problem.created_in_group': 'آپ کے گروپ میں مسئلہ بنا',
  'notification_event.problem.investigator_added': 'تفتیش کار شامل ہوا',
  'notification_event.problem.known_error': 'معلوم خرابی شائع ہوئی',
  'notification_event.problem.mentioned': 'مسئلے پر ذکر',
  'notification_event.problem.note': 'مسئلے پر نوٹ',
  'notification_event.problem.resolved': 'مسئلہ حل ہوا',
  'notification_event.problem.target_breached': 'مسئلے کی ہدف تاریخ گزر گئی',
  'notification_event.problem.target_warning': 'مسئلے کی ہدف تاریخ قریب',
  'notification_event.problem.updated_in_group': 'گروپ میں مسئلہ اپ ڈیٹ ہوا',
  'notification_event.problem_repeat.detected': 'بار بار واقعات ملے',
  'notification_event.purchase_order.invoice_due':
    'آپ کے مانگے گئے پرچیز آرڈر کی انوائس کی ادائیگی قریب ہے',
  'notification_event.release.public_reply': 'درخواست گزار کو جواب',
  'notification_event.reminder.due': 'آپ کی یاد دہانی',
  'notification_event.report_schedule.recipients_skipped':
    'ایک شیڈول شدہ رپورٹ نے کچھ لوگوں کو چھوڑ دیا',
  'notification_event.rule_step.assignee_unavailable': 'قاعدہ اپنے فرد کو تفویض نہیں کر سکا',
  'notification_event.security.locked_out': 'ناکام سائن اِن کے بعد آپ کا اکاؤنٹ مقفل ہو گیا',
  'notification_event.security.mfa_added': 'آپ کے اکاؤنٹ میں سائن اِن جانچ (MFA) شامل کی گئی',
  'notification_event.security.mfa_removed': 'آپ کے اکاؤنٹ سے سائن اِن جانچ (MFA) ہٹا دی گئی',
  'notification_event.security.new_device': 'نئے براؤزر یا آلے سے سائن اِن',
  'notification_event.security.password_changed': 'آپ کا پاس ورڈ بدل دیا گیا',
  'notification_event.service_account.needs_owner': 'سروس اکاؤنٹ کو نئے مالک کی ضرورت ہے',
  'notification_event.service_request.answers_needed': 'ای میل سے درخواست: جوابات درکار',
  'notification_event.service_request.answers_needed_no_access':
    'ای میل سے درخواست: جوابات درکار، پورٹل تک رسائی نہیں',
  'notification_event.service_request.approval_decided_by_mail': 'ای میل جواب سے منظوری کا فیصلہ',
  'notification_event.service_request.approval_fallback': 'منتظمین کی منتظر منظوری',
  'notification_event.service_request.approval_requested': 'منظوری کی درخواست',
  'notification_event.service_request.approval_restarted': 'درخواست کی منظوری دوبارہ شروع ہوئی',
  'notification_event.service_request.approved': 'درخواست منظور',
  'notification_event.service_request.clarification_answered':
    'درخواست پر آپ کے سوال کا جواب آ گیا',
  'notification_event.service_request.fulfilled': 'درخواست مکمل',
  'notification_event.service_request.public_reply': 'درخواست گزار کو جواب',
  'notification_event.service_request.ready_to_fulfil': 'درخواست تکمیل کے لیے تیار',
  'notification_event.service_request.received': 'درخواست موصول: تصدیق',
  'notification_event.service_request.rejected': 'درخواست نامنظور',
  'notification_event.service_request.withdrawn': 'درخواست واپس لی گئی',
  'notification_event.service_request.workflow_waiting': 'درخواست کا ورک فلو انتظار میں ہے',
  'notification_event.sign_in_secret.expiring': 'سائن اِن کا سرٹیفکیٹ یا خفیہ کلید ختم ہونے والی ہے',
  'notification_event.software_licence.expiry_due': 'آپ کا سافٹ ویئر لائسنس جلد ختم ہو رہا ہے',
  'notification_event.support_grant.ended': 'وینڈر سپورٹ رسائی ختم ہوئی',
  'notification_event.support_grant.extended': 'وینڈر سپورٹ رسائی میں توسیع',
  'notification_event.support_grant.first_used': 'سپورٹ انجینئر نے پہلی بار سائن اِن کیا',
  'notification_event.support_grant.granted': 'وینڈر سپورٹ رسائی دی گئی',
  'notification_event.support_grant.removal_stuck': 'سپورٹ اکاؤنٹ ابھی تک نہیں ہٹایا گیا',
  'notification_event.task.assigned': 'آپ کو ایک کام دیا گیا',
  'notification_event.task.overdue': 'آپ کا کام تاخیر کا شکار ہے',
  'notification_event.task.starts_soon': 'آپ کا کام جلد شروع ہو رہا ہے',
  'notification_event.vendor_document.expiring':
    'آپ کے زیرِ انتظام وینڈر کی ایک دستاویز کی میعاد ختم ہونے والی ہے',
  'notification_event.verified_domain.lapsed': 'تصدیق شدہ ڈومین اب تصدیق شدہ نہیں رہا',
  'notification_event.work_item_view.unshared': 'آپ کا شیئر کیا ہوا منظر نجی کر دیا گیا',
  'notification_preferences.col.category': 'قسم',
  'notification_preferences.dnd_help':
    'کوئی پاپ اپ نہیں اور فوری و لازمی کے سوا کوئی ای میل نہیں؛ سب کچھ آپ کی اطلاعات میں پھر بھی آتا ہے۔',
  'notification_preferences.help':
    'منتخب کریں کہ آپ کو کس بارے میں اور کہاں اطلاع ملے۔ کچھ اطلاعات آپ کی تنظیم کی طرف سے لازمی ہیں۔',
  'notification_preferences.locked': 'آپ کی تنظیم کی طرف سے لازمی: اسے بند نہیں کیا جا سکتا۔',
  'notification_preferences.saved': 'ترجیحات محفوظ ہو گئیں۔',
  'notification_preferences.title': 'اطلاعات',
  'notification_reason.coalesced': 'چند منٹ پہلے اس ریکارڈ کی اپ ڈیٹ بتائی جا چکی',
  'notification_reason.do_not_disturb': 'پریشان نہ کریں آن تھا',
  'notification_reason.gave_up': 'کئی کوششوں کے بعد ترسیل روک دی گئی',
  'notification_reason.mail_refused': 'میل سرور نے پیغام مسترد کر دیا',
  'notification_reason.no_access': 'وہ اب ریکارڈ نہیں دیکھ سکتے',
  'notification_reason.no_address': 'غیر فعال، یا ای میل پتہ نہیں',
  'notification_reason.preference': 'ان کی ترجیحات میں بند ہے',
  'notification_recipient.approval_administrators': 'منظوری کے منتظمین',
  'notification_recipient.approver': 'منظوری دینے والا',
  'notification_recipient.approvers': 'منظور کنندگان',
  'notification_recipient.asset_managers': 'اثاثوں کے منتظمین',
  'notification_recipient.assigned_by': 'جس نے یہ دیا',
  'notification_recipient.assignee': 'تفویض شدہ تکنیکی ماہر',
  'notification_recipient.author': 'مصنف',
  'notification_recipient.automation_admins': 'اس قسم کے ریکارڈ کی آٹومیشن کا انتظام کرنے والے',
  'notification_recipient.borrower': 'ادھار لینے والا',
  'notification_recipient.cab': 'تبدیلی بورڈ کے ارکان',
  'notification_recipient.cab_member': 'فیصلے کا منتظر بورڈ رکن',
  'notification_recipient.change_manager': 'تبدیلی مینیجر',
  'notification_recipient.change_owner': 'تبدیلی کا مالک',
  'notification_recipient.ci_owner': 'کنفیگریشن آئٹم کا مالک',
  'notification_recipient.connector_admins': 'وہ لوگ جو یہ کنیکٹر سیٹ اپ کرتے ہیں',
  'notification_recipient.contract_owner': 'معاہدے کا مالک',
  'notification_recipient.custom_field_admins': 'جو اپنی مرضی کے خانوں کا انتظام کرتے ہیں',
  'notification_recipient.delegate': 'نائب',
  'notification_recipient.delegator': 'تفویض کرنے والا منظوری دہندہ',
  'notification_recipient.escalation_recipients': 'ایسکلیشن درجے کے وصول کنندگان',
  'notification_recipient.followers': 'فالوورز',
  'notification_recipient.group': 'گروپ کے اراکین',
  'notification_recipient.group_head': 'گروپ لیڈ اور شعبے کا سربراہ',
  'notification_recipient.group_subscription': 'گروپ کی اپنی سبسکرپشن',
  'notification_recipient.holder': 'جس کے پاس یہ ہے',
  'notification_recipient.implementer': 'نافذ کنندہ',
  'notification_recipient.licence_admins': 'لائسنس سنبھالنے والے افراد',
  'notification_recipient.licence_owner': 'لائسنس کا مالک (ورنہ سافٹ ویئر منتظمین)',
  'notification_recipient.line_manager': 'براہِ راست مینیجر',
  'notification_recipient.linked_incident_technicians': 'منسلک واقعات کے تکنیکی ماہرین',
  'notification_recipient.loan_creator': 'جس نے ادھار دیا',
  'notification_recipient.mail_admins': 'میل باکس سنبھالنے والے افراد',
  'notification_recipient.major_team': 'بڑے واقعات کی ٹیم',
  'notification_recipient.managed_by_group': 'انتظامی گروپ',
  'notification_recipient.mentioned': 'جن کا ذکر ہوا',
  'notification_recipient.new_follower': 'نیا فالوور',
  'notification_recipient.new_investigator': 'شامل کیا گیا تفتیش کار',
  'notification_recipient.notified': 'بھیجتے وقت چنے گئے لوگ',
  'notification_recipient.on_behalf_of': 'جس کے لیے ہے',
  'notification_recipient.other_tenant_admins': 'دیگر ٹیننٹ منتظمین',
  'notification_recipient.owner': 'مضمون کا مالک',
  'notification_recipient.owner_group': 'مالک گروپ',
  'notification_recipient.previous_assignee': 'سابقہ تکنیکی ماہر',
  'notification_recipient.purchase_order_requester': 'آرڈر کا درخواست گزار',
  'notification_recipient.requester': 'درخواست گزار',
  'notification_recipient.reviewer': 'جائزہ کار',
  'notification_recipient.rule_fixers': 'وہ لوگ جو اثاثے حذف اور ترتیب دے سکتے ہیں',
  'notification_recipient.schedule_owner': 'شیڈول کا مالک',
  'notification_recipient.step_owner': 'قاعدے کا مالک (ورنہ اس کے منتظمین)',
  'notification_recipient.stock_watchers': 'کم از کم حد کے نامزد لوگ',
  'notification_recipient.tenant_admins': 'ادارے کے ایڈمنسٹریٹرز',
  'notification_recipient.the_person': 'متعلقہ شخص',
  'notification_recipient.topic_owner': 'موضوع کا مالک',
  'notification_recipient.vendor_manager': 'وینڈر منیجر (ورنہ وینڈرز کا انتظام کرنے والے)',
  'notification_recipient.view_owner': 'منظر کا مالک',
  'notification_recipient.workflow_audience': 'ورک فلو میں نامزد افراد',
  'notification_rules.any_priority': 'کوئی بھی ترجیح',
  'notification_rules.any_status': 'کوئی بھی حالت',
  'notification_rules.changed': '{{when}} کو تبدیل ہوا',
  'notification_rules.col.channels': 'کیسے',
  'notification_rules.col.event': 'واقعہ',
  'notification_rules.col.on': 'آن',
  'notification_rules.col.priority': 'صرف اس ترجیح کے لیے',
  'notification_rules.col.recipients': 'کون',
  'notification_rules.col.status': 'صرف اس حالت کے لیے',
  'notification_rules.intro':
    'کون سے واقعات کسے اور کیسے اطلاع دیتے ہیں۔ ہر واقعہ ایک مناسب پہلے سے طے شدہ ترتیب سے شروع ہوتا ہے؛ تبدیلیاں آڈٹ لاگ میں درج ہوتی ہیں۔',
  'notification_rules.locked': 'سکیورٹی کے لیے طے شدہ',
  'notification_rules.locked_help':
    'سکیورٹی اطلاع: ہمیشہ انہی لوگوں کو بھیجی جاتی ہے جن کا اس میں ذکر ہے۔ کوئی اسے بند یا وصول کنندگان تبدیل نہیں کر سکتا۔',
  'notification_rules.none': 'کوئی واقعہ نہیں ملا',
  'notification_rules.required': 'لوگوں کے لیے لازمی',
  'notification_rules.reset': 'پہلے سے طے شدہ پر واپس',
  'notification_rules.saved': 'اطلاع کا قاعدہ محفوظ ہو گیا۔',
  'notification_rules.search': 'واقعات تلاش کریں',
  'notification_state.failed': 'ناکام',
  'notification_state.queued': 'بھیجی جا رہی ہے',
  'notification_state.sent': 'بھیج دی گئی',
  'notification_state.suppressed': 'نہیں بھیجی گئی',
  'notification_state.waiting': 'میل سیٹ اپ کا انتظار',
  'notification_template.announcement.ended.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ کا فالو کردہ اعلان "{{ record.title }}" ختم ہو گیا ہے۔',
  'notification_template.announcement.ended.in_app': 'ختم: {{ record.title }}',
  'notification_template.announcement.ended.subject': 'ختم: {{ record.title }}',
  'notification_template.announcement.updated.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ کا فالو کردہ اعلان "{{ record.title }}" اپ ڈیٹ ہو گیا ہے۔',
  'notification_template.announcement.updated.in_app': 'اپ ڈیٹ: {{ record.title }}',
  'notification_template.announcement.updated.subject': 'اپ ڈیٹ: {{ record.title }}',
  'notification_template.approval_delegation.changed.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ delegation.delegator }} کی منظوریوں کی تفویض اب {{ delegation.starts_at }} سے {{ delegation.ends_at }} تک، {{ delegation.delegate }} کو ہے۔',
  'notification_template.approval_delegation.changed.in_app':
    '{{ delegation.delegator }} کی منظوریوں کی تفویض تبدیل ہوئی',
  'notification_template.approval_delegation.changed.subject': 'منظوری کی تفویض تبدیل ہوئی',
  'notification_template.approval_delegation.ended.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ delegation.delegator }} کی منظوریوں کی {{ delegation.delegate }} کو تفویض ختم ہو گئی۔ منتظر منظوریاں واپس {{ delegation.delegator }} کے پاس ہیں۔',
  'notification_template.approval_delegation.ended.in_app':
    '{{ delegation.delegator }} کی منظوریوں کی تفویض ختم ہوئی',
  'notification_template.approval_delegation.ended.subject': 'منظوری کی تفویض ختم ہوئی',
  'notification_template.approval_delegation.set.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ delegation.starts_at }} سے {{ delegation.ends_at }} تک، {{ delegation.delegator }} کی نئی درخواست منظوریاں {{ delegation.delegate }} کو جائیں گی۔ {{ delegation.delegator }} اب بھی ان کا فیصلہ کر سکتے ہیں۔',
  'notification_template.approval_delegation.set.in_app':
    '{{ delegation.delegator }} کی منظوریاں {{ delegation.ends_at }} تک {{ delegation.delegate }} کو',
  'notification_template.approval_delegation.set.subject':
    'منظوریاں {{ delegation.delegate }} کو تفویض',
  'notification_template.asset.ack_disputed.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ holder.name }} نے {{ record.display_id }} "{{ record.title }}" پر اعتراض کیا: {{ acknowledgement.comment }}',
  'notification_template.asset.ack_disputed.in_app':
    '{{ holder.name }} نے {{ record.display_id }} پر اعتراض کیا: {{ acknowledgement.comment }}',
  'notification_template.asset.ack_disputed.subject':
    'اعتراض: {{ record.display_id }} {{ record.title }}',
  'notification_template.asset.ack_requested.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ کو {{ record.display_id }} "{{ record.title }}" دیا گیا ہے۔ اسے قبول کرنے یا مسئلہ بتانے کے لیے میرے اثاثے کھولیں۔',
  'notification_template.asset.ack_requested.in_app':
    'براہ کرم تصدیق کریں {{ record.display_id }}: {{ record.title }}',
  'notification_template.asset.ack_requested.subject':
    'براہ کرم {{ record.display_id }} {{ record.title }} کی تصدیق کریں',
  'notification_template.asset.erased_holder_items.body':
    'السلام علیکم {{ recipient.name }}،\nجس فرد کا ڈیٹا درخواست پر مٹایا جا رہا ہے اس کے پاس یہ اثاثے ابھی ہیں یا عاریتاً ہیں: {{ holdings.assets }}۔ ان کی تفویض اور عاریتیں کھلی رہیں گی: براہِ کرم اثاثے واپس لیں اور معمول کے مطابق بند کریں۔ {{ record.link }}',
  'notification_template.asset.erased_holder_items.in_app':
    'مٹائے جانے والے فرد کے پاس ابھی: {{ holdings.assets }}',
  'notification_template.asset.erased_holder_items.subject':
    'مٹائے جانے والے فرد سے {{ holdings.count }} اثاثے واپس لیں',
  'notification_template.asset.loan_due.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ holder.name }} کو ادھار دیے گئے اثاثے کل واپس کرنے ہیں۔',
  'notification_template.asset.loan_due.in_app': '{{ holder.name }} کا ادھار کل واپس کرنا ہے',
  'notification_template.asset.loan_due.subject': 'ادھار اثاثے کل واپس کرنے ہیں',
  'notification_template.asset.loan_overdue.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ holder.name }} کو ادھار دیے گئے اثاثوں کی واپسی کا وقت گزر گیا اور وہ ابھی واپس نہیں آئے۔',
  'notification_template.asset.loan_overdue.in_app': '{{ holder.name }} کے ادھار کی مدت گزر گئی',
  'notification_template.asset.loan_overdue.subject': 'ادھار اثاثوں کی مدت گزر گئی',
  'notification_template.asset.mentioned.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ conversation.author }} نے {{ record.display_id }} "{{ record.title }}" کے ایک نوٹ میں آپ کا ذکر کیا۔',
  'notification_template.asset.mentioned.in_app':
    '{{ conversation.author }} نے {{ record.display_id }} پر آپ کا ذکر کیا',
  'notification_template.asset.mentioned.subject':
    '{{ record.display_id }} پر آپ کا ذکر ہوا: {{ record.title }}',
  'notification_template.asset.overdue_trash_paused.body':
    'السلام علیکم {{ recipient.name }}،\nتاخیر سے اسکین کا اصول اثاثے ردی میں منتقل کرنے پر مقرر ہے، لیکن جس شخص نے اسے آخری بار محفوظ کیا وہ اب اثاثے حذف نہیں کر سکتا، اس لیے کچھ بھی ردی میں ڈالنے سے پہلے اسے بند کر دیا گیا۔ دوبارہ چالو کرنے کے لیے اثاثہ حذف کرنے کا اختیار رکھنے والا اسے پھر محفوظ کرے۔ {{ record.link }}',
  'notification_template.asset.overdue_trash_paused.in_app':
    'تاخیر سے اسکین کے اصول کا ردی میں منتقل کرنا رکا ہوا ہے: اثاثہ حذف کرنے کا اختیار رکھنے والا اسے دوبارہ محفوظ کرے',
  'notification_template.asset.overdue_trash_paused.subject':
    'تاخیر سے اسکین کا اصول اثاثے ردی میں منتقل کرنے سے پہلے روک دیا گیا',
  'notification_template.asset.state_changed.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کی حالت اب {{ record.status }} ہے۔\n\n{{ record.link }}',
  'notification_template.asset.state_changed.in_app':
    '{{ record.display_id }} کی حالت اب {{ record.status }} ہے',
  'notification_template.asset.state_changed.subject':
    '{{ record.display_id }} {{ record.title }}: حالت اب {{ record.status }}',
  'notification_template.asset.stock_low.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.title }} کا اسٹاک {{ stock.quantity }} تک گر گیا ہے، جو اس کی کم از کم حد {{ stock.minimum }} کے برابر یا اس سے کم ہے۔',
  'notification_template.asset.stock_low.in_app':
    '{{ record.title }} {{ stock.quantity }} تک رہ گیا (کم از کم {{ stock.minimum }})',
  'notification_template.asset.stock_low.subject': '{{ record.title }} کم از کم اسٹاک پر ہے',
  'notification_template.asset.warranty_expiring.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کی وارنٹی {{ warranty.ends_on }} کو ختم ہو رہی ہے۔',
  'notification_template.asset.warranty_expiring.in_app':
    '{{ record.display_id }} کی وارنٹی {{ warranty.ends_on }} کو ختم',
  'notification_template.asset.warranty_expiring.subject':
    'وارنٹی ختم ہو رہی ہے: {{ record.display_id }} {{ record.title }}',
  'notification_template.automation_rule.failing.body':
    'سلام {{ recipient.name }}،\n\nاصول {{ rule.name }} ({{ rule.area }}) پچھلے {{ rule.window_minutes }} منٹ میں {{ rule.failures }} بار ناکام ہوا۔\n\nیہ دیکھنے کے لیے کہ یہ کیا نہ کر سکا، رن لاگ کھولیں: {{ record.link }}',
  'notification_template.automation_rule.failing.in_app':
    'اصول {{ rule.name }} ({{ rule.area }}) پچھلے {{ rule.window_minutes }} منٹ میں {{ rule.failures }} بار ناکام ہوا۔',
  'notification_template.automation_rule.failing.subject': 'اصول ناکام ہو رہا ہے: {{ rule.name }}',
  'notification_template.break_glass.signed_in.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.title }} نے ہنگامی ایڈمنسٹریٹر اکاؤنٹ سے سائن اِن کیا، جو سنگل سائن آن لازمی ہونے پر بھی کام کرتا ہے۔ اگر آپ کو اس کی توقع نہیں تھی تو ابھی سائن اِن اور سیکیورٹی دیکھیں: {{ record.link }}',
  'notification_template.break_glass.signed_in.in_app':
    '{{ record.title }} نے ہنگامی ایڈمنسٹریٹر اکاؤنٹ سے سائن اِن کیا',
  'notification_template.break_glass.signed_in.subject': 'ہنگامی سائن اِن: {{ record.title }}',
  'notification_template.change.approval_fallback.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کی ایک منظوری کسی کے پاس نہیں۔ منظوری کا منتظم اس کا فیصلہ کر سکتا ہے۔',
  'notification_template.change.approval_fallback.in_app':
    '{{ record.display_id }} کی ایک منظوری کا کوئی منظور کنندہ نہیں: {{ record.title }}',
  'notification_template.change.approval_fallback.subject':
    'کوئی منظور کنندہ نہیں: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.approval_requested.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" آپ کی منظوری کی منتظر ہے۔\n\nمنظور یا مسترد کریں: {{ approval_link }}\n\nیہ لنک سائن ان کے بعد صرف آپ کے لیے، ایک بار کام کرتا ہے۔',
  'notification_template.change.approval_requested.in_app':
    '{{ record.display_id }} آپ کی منظوری کی منتظر ہے: {{ record.title }}',
  'notification_template.change.approval_requested.subject':
    'آپ کی منظوری: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.approved.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" منظور ہو گئی۔ اب اس کی حالت: {{ record.status }}۔',
  'notification_template.change.approved.in_app':
    '{{ record.display_id }} منظور ہوئی: {{ record.title }}',
  'notification_template.change.approved.subject':
    'منظور: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.assigned.body':
    'السلام علیکم {{ recipient.name }}،\n\nاب آپ {{ record.display_id }} "{{ record.title }}" کے مالک ہیں۔',
  'notification_template.change.assigned.in_app':
    'آپ {{ record.display_id }} کے مالک ہیں: {{ record.title }}',
  'notification_template.change.assigned.subject':
    'آپ {{ record.display_id }} {{ record.title }} کے مالک ہیں',
  'notification_template.change.backed_out.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" واپس لے لی گئی۔ اب اس کی حالت: {{ record.status }}۔',
  'notification_template.change.backed_out.in_app':
    '{{ record.display_id }} واپس لی گئی: {{ record.title }}',
  'notification_template.change.backed_out.subject':
    'واپس لی گئی: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.board_empty.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" ایسے تبدیلی بورڈ کی منتظر ہے جس کا کوئی رکن نہیں۔ بورڈ میں ارکان شامل کریں یا کوئی اور بورڈ چنیں۔',
  'notification_template.change.board_empty.in_app':
    '{{ record.display_id }} ایسے بورڈ کی منتظر ہے جس کا کوئی رکن نہیں: {{ record.title }}',
  'notification_template.change.board_empty.subject':
    'بورڈ بغیر ارکان: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.cab_reminder.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" {{ window.start }} پر شروع ہوگی اور ابھی تک آپ کے فیصلے کی منتظر ہے۔\n\nمنظور یا مسترد کریں: {{ approval_link }}',
  'notification_template.change.cab_reminder.in_app':
    '{{ record.display_id }} {{ window.start }} پر شروع ہوگی اور آپ کی منتظر ہے: {{ record.title }}',
  'notification_template.change.cab_reminder.subject':
    'آپ کا فیصلہ، جلد شروع: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.clarification.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کو آگے بڑھنے سے پہلے مزید معلومات درکار ہیں۔ کیا مانگا گیا ہے، دیکھنے کے لیے اسے کھولیں۔',
  'notification_template.change.clarification.in_app':
    '{{ record.display_id }} کو مزید معلومات درکار ہیں: {{ record.title }}',
  'notification_template.change.clarification.subject':
    'مزید معلومات درکار: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.closed.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" بند ہو گئی۔',
  'notification_template.change.closed.in_app':
    '{{ record.display_id }} بند ہوئی: {{ record.title }}',
  'notification_template.change.closed.subject': 'بند: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.implementation_failed.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کا نفاذ ناکام ہو گیا۔ اب اس کی حالت: {{ record.status }}۔',
  'notification_template.change.implementation_failed.in_app':
    '{{ record.display_id }} کا نفاذ ناکام ہوا: {{ record.title }}',
  'notification_template.change.implementation_failed.subject':
    'نفاذ ناکام: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.implementation_overdue.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کے نفاذ کا وقت ختم ہو گیا، اور تبدیلی ابھی نافذ نہیں ہوئی۔',
  'notification_template.change.implementation_overdue.in_app':
    '{{ record.display_id }} کا وقت ختم ہو گیا اور یہ نافذ نہیں ہوئی: {{ record.title }}',
  'notification_template.change.implementation_overdue.subject':
    'نفاذ میں تاخیر: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.implemented.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" نافذ ہو گئی۔ اب اس کی حالت: {{ record.status }}۔',
  'notification_template.change.implemented.in_app':
    '{{ record.display_id }} نافذ ہوئی: {{ record.title }}',
  'notification_template.change.implemented.subject':
    'نافذ: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.mentioned.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ conversation.author }} نے {{ record.display_id }} "{{ record.title }}" پر آپ کا ذکر کیا:\n\n{{ conversation.excerpt }}',
  'notification_template.change.mentioned.in_app':
    '{{ conversation.author }} نے {{ record.display_id }} پر آپ کا ذکر کیا',
  'notification_template.change.mentioned.subject':
    '{{ record.display_id }} {{ record.title }} پر آپ کا ذکر ہوا',
  'notification_template.change.note.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ conversation.author }} نے {{ record.display_id }} "{{ record.title }}" پر نوٹ لکھا:\n\n{{ conversation.excerpt }}',
  'notification_template.change.note.in_app':
    '{{ conversation.author }} نے {{ record.display_id }} پر نوٹ لکھا',
  'notification_template.change.note.subject':
    'نیا نوٹ: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.overridden.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" پر ہنگامی استثنا استعمال ہوا۔ اب اس کا جائزہ لازمی ہے۔',
  'notification_template.change.overridden.in_app':
    '{{ record.display_id }} پر ہنگامی استثنا استعمال ہوا: {{ record.title }}',
  'notification_template.change.overridden.subject':
    'ہنگامی استثنا: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.public_reply.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ conversation.author }} نے {{ record.display_id }} "{{ record.title }}" پر جواب دیا:\n\n{{ conversation.excerpt }}',
  'notification_template.change.public_reply.in_app':
    '{{ conversation.author }} نے {{ record.display_id }} پر جواب دیا',
  'notification_template.change.public_reply.subject':
    '{{ record.display_id }} پر نیا جواب: {{ record.title }}',
  'notification_template.change.rejected.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" مسترد ہو گئی۔ اب اس کی حالت: {{ record.status }}۔',
  'notification_template.change.rejected.in_app':
    '{{ record.display_id }} مسترد ہوئی: {{ record.title }}',
  'notification_template.change.rejected.subject':
    'مسترد: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.review_due.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کے نفاذ کے بعد کے جائزے کا وقت آ گیا ہے۔',
  'notification_template.change.review_due.in_app':
    '{{ record.display_id }} کے جائزے کا وقت آ گیا: {{ record.title }}',
  'notification_template.change.review_due.subject':
    'جائزے کا وقت: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.sent_back.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" منظوری کے بعد بدل گئی، اس لیے اسے دوبارہ منظوری درکار ہے۔',
  'notification_template.change.sent_back.in_app':
    '{{ record.display_id }} کو دوبارہ منظوری درکار ہے: {{ record.title }}',
  'notification_template.change.sent_back.subject':
    'دوبارہ منظوری درکار: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.status_entered.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کی حالت اب: {{ record.status }}۔',
  'notification_template.change.status_entered.in_app':
    '{{ record.display_id }} اب {{ record.status }} ہے: {{ record.title }}',
  'notification_template.change.status_entered.subject':
    '{{ record.status }}: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.submitted.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" جمع ہوئی اور تبدیلی مینیجر کی منتظر ہے۔',
  'notification_template.change.submitted.in_app':
    '{{ record.display_id }} جمع ہوئی: {{ record.title }}',
  'notification_template.change.submitted.subject':
    'جمع شدہ: {{ record.display_id }} {{ record.title }}',
  'notification_template.change.window_reminder.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کے نفاذ کا وقت {{ window.start }} پر شروع ہوتا ہے۔',
  'notification_template.change.window_reminder.in_app':
    '{{ record.display_id }} {{ window.start }} پر شروع ہوگی: {{ record.title }}',
  'notification_template.change.window_reminder.subject':
    'جلد شروع: {{ record.display_id }} {{ record.title }}',
  'notification_template.cmdb_ci.state_changed.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کی حالت اب {{ record.status }} ہے۔\n\n{{ record.link }}',
  'notification_template.cmdb_ci.state_changed.in_app':
    '{{ record.display_id }} کی حالت اب {{ record.status }} ہے',
  'notification_template.cmdb_ci.state_changed.subject':
    '{{ record.display_id }} {{ record.title }}: حالت اب {{ record.status }}',
  'notification_template.connector.failing.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.title }} نے کام کرنا چھوڑ دیا: {{ connector.reason }}۔\n\nآپ کو ہر کوشش پر نہیں بلکہ ایک بار بتایا جائے گا، اور دوبارہ جب یہ کام کرنے لگے۔ اسے دیکھنے کے لیے ایڈمن › انٹیگریشنز کھولیں۔',
  'notification_template.connector.failing.in_app':
    '{{ record.title }} نے کام کرنا چھوڑ دیا: {{ connector.reason }}',
  'notification_template.connector.failing.subject': '{{ record.title }} نے کام کرنا چھوڑ دیا',
  'notification_template.connector.recovered.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.title }} دوبارہ کام کر رہا ہے۔ مزید کچھ کرنے کی ضرورت نہیں۔',
  'notification_template.connector.recovered.in_app': '{{ record.title }} دوبارہ کام کر رہا ہے',
  'notification_template.connector.recovered.subject': '{{ record.title }} دوبارہ کام کر رہا ہے',
  'notification_template.contract.entitlement_low.body':
    'السلام علیکم {{ recipient.name }}،\n\nاس مدت میں معاہدہ {{ record.display_id }} "{{ record.title }}" ({{ contract.vendor }}) کی سطر "{{ contract_line.description }}" کا {{ contract_line.percent }}% استعمال ہو چکا ہے۔',
  'notification_template.contract.entitlement_low.in_app':
    '{{ contract_line.description }}: {{ contract_line.percent }}% استعمال',
  'notification_template.contract.entitlement_low.subject':
    '{{ contract_line.percent }}% استعمال: {{ record.display_id }} {{ contract_line.description }}',
  'notification_template.contract.renewal_due.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ contract.vendor }} کے ساتھ معاہدہ {{ record.display_id }} "{{ record.title }}" {{ contract.ends_on }} کو، {{ contract.days_left }} دن میں ختم ہو رہا ہے۔ اس کی تجدید کریں یا اسے ختم ہونے دیں۔',
  'notification_template.contract.renewal_due.in_app':
    'تجدید {{ contract.days_left }} دن میں: {{ record.title }}',
  'notification_template.contract.renewal_due.subject':
    'تجدید {{ contract.days_left }} دن میں: {{ record.display_id }} {{ record.title }}',
  'notification_template.contract.renewed.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ contract.vendor }} کے ساتھ معاہدہ "{{ record.title }}" تجدید ہو گیا: نئی مدت {{ record.display_id }} ہے اور {{ contract.ends_on }} کو ختم ہوگی۔',
  'notification_template.contract.renewed.in_app': 'تجدید ہوئی: {{ record.title }}',
  'notification_template.contract.renewed.subject':
    'تجدید ہوئی: {{ record.display_id }} {{ record.title }}',
  'notification_template.custom_field.seal_paused.body':
    'سلام {{ recipient.name }}،\nاپنی مرضی کا خانہ {{ record.title }} کے لیے {{ notice.direction }} رک گیا ہے: خفیہ کاری کی کلیدیں دستیاب نہیں ہیں۔ فیلڈ کی قدریں جیسی ہیں ویسی رہیں گی، اور کلیدیں واپس آنے پر کام خود جاری ہو جائے گا۔ براہِ کرم کلیدوں کی ترتیب چیک کریں۔ {{ record.link }}',
  'notification_template.custom_field.seal_paused.in_app':
    'کلیدیں نہ ہونے کی وجہ سے رکا ہوا: {{ record.title }} کے لیے {{ notice.direction }}',
  'notification_template.custom_field.seal_paused.subject':
    'رکا ہوا: {{ record.title }} کے لیے {{ notice.direction }}',
  'notification_template.incident.approval_rejected.body':
    'السلام علیکم {{ recipient.name }}،\n\nواقعہ {{ record.display_id }} «{{ record.title }}» کے لیے مانگی گئی منظوری مسترد ہو گئی۔ کس نے اور کیوں فیصلہ کیا، دیکھنے کے لیے واقعہ کھولیں: {{ record.link }}',
  'notification_template.incident.approval_rejected.in_app':
    '{{ record.display_id }} کی منظوری مسترد ہوئی: {{ record.title }}',
  'notification_template.incident.approval_rejected.subject':
    'منظوری مسترد: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.approval_requested.body':
    'السلام علیکم {{ recipient.name }}،\n\nواقعہ {{ record.display_id }} «{{ record.title }}» آپ کی منظوری کا منتظر ہے۔\n\nمنظور یا مسترد کریں: {{ approval_link }}\n\nیہ لنک سائن ان کے بعد صرف آپ کے لیے، ایک بار کام کرتا ہے۔',
  'notification_template.incident.approval_requested.in_app':
    '{{ record.display_id }} آپ کی منظوری کا منتظر ہے: {{ record.title }}',
  'notification_template.incident.approval_requested.subject':
    'آپ کی منظوری: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.assigned.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" اب {{ assignee.name }} کو تفویض ہے۔\n\nترجیح: {{ record.priority }}\nحالت: {{ record.status }}\nدرخواست گزار: {{ requester.name }}',
  'notification_template.incident.assigned.in_app':
    '{{ record.display_id }} {{ assignee.name }} کو تفویض ہوا: {{ record.title }}',
  'notification_template.incident.assigned.subject':
    '{{ assignee.name }} کو تفویض: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.canceled.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" منسوخ کر دیا گیا۔',
  'notification_template.incident.canceled.in_app': '{{ record.display_id }} منسوخ ہو گیا',
  'notification_template.incident.canceled.subject':
    'منسوخ: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.cancellation_to_managers.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} “{{ record.title }}” کسی کو تفویض نہیں، اس لیے اسے منسوخ کرنے کی آپ کی درخواست سروس ڈیسک مینیجرز کو بھیج دی گئی ہے۔ وہ فیصلہ کریں گے: {{ record.link }}',
  'notification_template.incident.cancellation_to_managers.in_app':
    '{{ record.display_id }} منسوخ کرنے کی آپ کی درخواست سروس ڈیسک مینیجرز کے پاس ہے',
  'notification_template.incident.cancellation_to_managers.subject':
    '{{ record.display_id }} منسوخ کرنے کی آپ کی درخواست',
  'notification_template.incident.closed.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" اب بند ہے۔',
  'notification_template.incident.closed.in_app': '{{ record.display_id }} بند ہو گیا',
  'notification_template.incident.closed.subject':
    'بند: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.created.body':
    'السلام علیکم {{ recipient.name }}،\n\nہمیں آپ کی درخواست "{{ record.title }}" موصول ہوئی اور اسے {{ record.display_id }} کے طور پر درج کر لیا گیا ہے۔ ہم آپ کو باخبر رکھیں گے۔',
  'notification_template.incident.created.in_app':
    'ہمیں {{ record.display_id }} موصول ہوا: {{ record.title }}',
  'notification_template.incident.created.subject':
    'آپ کی درخواست {{ record.display_id }} موصول ہوئی: {{ record.title }}',
  'notification_template.incident.created_in_group.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" آپ کے گروپ میں آیا ہے۔\n\nترجیح: {{ record.priority }}\nدرخواست گزار: {{ requester.name }}',
  'notification_template.incident.created_in_group.in_app':
    'آپ کے گروپ میں نیا: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.created_in_group.subject':
    'نیا واقعہ {{ record.display_id }}: {{ record.title }}',
  'notification_template.incident.follower_added.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ اب {{ record.display_id }} "{{ record.title }}" کو فالو کرتے ہیں اور اس کی تازہ کاریوں سے باخبر رہیں گے۔',
  'notification_template.incident.follower_added.in_app':
    'آپ اب {{ record.display_id }} کو فالو کرتے ہیں: {{ record.title }}',
  'notification_template.incident.follower_added.subject':
    'آپ اب {{ record.display_id }} کو فالو کرتے ہیں: {{ record.title }}',
  'notification_template.incident.major_declared.body':
    'السلام علیکم {{ recipient.name }}،\n\nواقعہ {{ record.display_id }} "{{ record.title }}" بڑا واقعہ قرار دیا گیا۔ آپ بڑے واقعات کی ٹیم میں ہیں: {{ record.link }}',
  'notification_template.incident.major_declared.in_app':
    '{{ record.display_id }} کو بڑا واقعہ قرار دیا گیا: {{ record.title }}',
  'notification_template.incident.major_declared.subject':
    'بڑا واقعہ: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.major_ended.body':
    'السلام علیکم {{ recipient.name }}،\n\nواقعہ {{ record.display_id }} "{{ record.title }}" اب بڑا واقعہ نہیں رہا: {{ record.link }}',
  'notification_template.incident.major_ended.in_app':
    '{{ record.display_id }} اب بڑا واقعہ نہیں رہا: {{ record.title }}',
  'notification_template.incident.major_ended.subject':
    'بڑا واقعہ ختم: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.manual_notice.body': '{{ notice.body }}',
  'notification_template.incident.manual_notice.in_app': '{{ notice.subject }}',
  'notification_template.incident.manual_notice.subject': '{{ notice.subject }}',
  'notification_template.incident.mentioned.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ conversation.author }} نے {{ record.display_id }} "{{ record.title }}" پر آپ کا ذکر کیا:\n\n{{ conversation.excerpt }}',
  'notification_template.incident.mentioned.in_app':
    '{{ conversation.author }} نے {{ record.display_id }} پر آپ کا ذکر کیا',
  'notification_template.incident.mentioned.subject':
    '{{ record.display_id }} پر آپ کا ذکر ہوا: {{ record.title }}',
  'notification_template.incident.private_note.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ conversation.author }} نے {{ record.display_id }} "{{ record.title }}" پر نجی نوٹ شامل کیا:\n\n{{ conversation.excerpt }}',
  'notification_template.incident.private_note.in_app':
    '{{ conversation.author }} نے {{ record.display_id }} پر نجی نوٹ شامل کیا',
  'notification_template.incident.private_note.subject':
    '{{ record.display_id }} پر نجی نوٹ: {{ record.title }}',
  'notification_template.incident.public_note.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ conversation.author }} نے {{ record.display_id }} "{{ record.title }}" پر نوٹ شامل کیا:\n\n{{ conversation.excerpt }}',
  'notification_template.incident.public_note.in_app':
    '{{ conversation.author }} نے {{ record.display_id }} پر نوٹ شامل کیا',
  'notification_template.incident.public_note.subject':
    '{{ record.display_id }} پر نیا نوٹ: {{ record.title }}',
  'notification_template.incident.public_reply.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ conversation.author }} نے {{ record.display_id }} "{{ record.title }}" پر جواب دیا:\n\n{{ conversation.excerpt }}',
  'notification_template.incident.public_reply.in_app':
    '{{ conversation.author }} نے {{ record.display_id }} پر جواب دیا',
  'notification_template.incident.public_reply.subject':
    '{{ record.display_id }} پر نیا جواب: {{ record.title }}',
  'notification_template.incident.reopened.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" دوبارہ کھل گیا ہے اور پھر توجہ چاہتا ہے۔\n\nحالت: {{ record.status }}',
  'notification_template.incident.reopened.in_app': '{{ record.display_id }} دوبارہ کھل گیا',
  'notification_template.incident.reopened.subject':
    'دوبارہ کھلا: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.requester_replied.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ conversation.author }} نے {{ record.display_id }} "{{ record.title }}" پر جواب دیا:\n\n{{ conversation.excerpt }}',
  'notification_template.incident.requester_replied.in_app':
    'درخواست گزار {{ conversation.author }} نے {{ record.display_id }} پر جواب دیا',
  'notification_template.incident.requester_replied.subject':
    'درخواست گزار نے {{ record.display_id }} پر جواب دیا: {{ record.title }}',
  'notification_template.incident.resolved.body':
    'السلام علیکم {{ recipient.name }}،\n\nہم نے {{ record.display_id }} "{{ record.title }}" حل کر دیا ہے۔ اگر مسئلہ اب بھی موجود ہے تو جواب دے کر ہمیں بتائیں۔',
  'notification_template.incident.resolved.in_app': '{{ record.display_id }} حل ہو گیا',
  'notification_template.incident.resolved.subject':
    'حل ہو گیا: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.sla_breached.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" اپنے {{ sla.target }} ہدف کا وقت گزار چکا ہے۔',
  'notification_template.incident.sla_breached.in_app':
    '{{ record.display_id }}: {{ sla.target }} میں تاخیر ہو گئی',
  'notification_template.incident.sla_breached.subject':
    'تاخیر: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.sla_escalated.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" اس کے {{ sla.target }} ایس ایل اے کے تحت آپ کو ایسکلیٹ کیا گیا ہے۔',
  'notification_template.incident.sla_escalated.in_app':
    'آپ کو ایسکلیٹ کیا گیا: {{ record.display_id }} ({{ sla.target }})',
  'notification_template.incident.sla_escalated.subject':
    'ایسکلیشن: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.sla_warning.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" اپنے {{ sla.target }} ہدف کی انتباہی حد تک پہنچ گیا ہے۔',
  'notification_template.incident.sla_warning.in_app':
    '{{ record.display_id }}: {{ sla.target }} کا وقت قریب ہے',
  'notification_template.incident.sla_warning.subject':
    'جلد واجب: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.source_recovered.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کے پیچھے مانیٹرنگ کا مسئلہ بحال ہو گیا ہے۔ واقعہ کھلا رہے گا کیونکہ اس پر کام ہو رہا ہے: کام ختم ہونے پر اسے حل کریں۔\n\nحالت: {{ record.status }}',
  'notification_template.incident.source_recovered.in_app':
    '{{ record.display_id }} کا ذریعہ بحال ہو گیا، یہ کھلا رہے گا',
  'notification_template.incident.source_recovered.subject':
    'ذریعہ بحال: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.status_changed.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کی حالت {{ change.from_status }} سے {{ record.status }} ہو گئی۔',
  'notification_template.incident.status_changed.in_app':
    '{{ record.display_id }} اب {{ record.status }} ہے',
  'notification_template.incident.status_changed.subject':
    '{{ record.display_id }} اب {{ record.status }} ہے: {{ record.title }}',
  'notification_template.incident.updated_in_group.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ کے گروپ میں {{ record.display_id }} "{{ record.title }}" اپ ڈیٹ ہوا۔\n\nحالت: {{ record.status }}\nترجیح: {{ record.priority }}',
  'notification_template.incident.updated_in_group.in_app':
    'آپ کے گروپ میں اپ ڈیٹ: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.updated_in_group.subject':
    'آپ کے گروپ میں اپ ڈیٹ: {{ record.display_id }} {{ record.title }}',
  'notification_template.incident.workflow_notice.body': '{{ notice.body }}',
  'notification_template.incident.workflow_notice.in_app': '{{ notice.subject }}',
  'notification_template.incident.workflow_notice.subject': '{{ notice.subject }}',
  'notification_template.kb_article.approved.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ actor.name }} نے مضمون {{ record.display_id }} "{{ record.title }}" منظور کر دیا۔ اب اس کے قارئین اسے دیکھ سکتے ہیں۔',
  'notification_template.kb_article.approved.in_app':
    '{{ record.display_id }} شائع ہو گیا: {{ record.title }}',
  'notification_template.kb_article.approved.subject':
    'شائع شدہ: {{ record.display_id }} {{ record.title }}',
  'notification_template.kb_article.expiry_soon.body':
    'السلام علیکم {{ recipient.name }}،\n\nمضمون {{ record.display_id }} "{{ record.title }}" کی میعاد {{ article.expires_on }} کو ختم ہو رہی ہے۔ دیکھیں کہ کیا اسے رہنا چاہیے، اور ضرورت ہو تو اس کی میعاد کی تاریخ بدلیں۔',
  'notification_template.kb_article.expiry_soon.in_app':
    '{{ record.display_id }} کی میعاد {{ article.expires_on }} کو ختم ہو رہی ہے: {{ record.title }}',
  'notification_template.kb_article.expiry_soon.subject':
    'میعاد جلد ختم: {{ record.display_id }} {{ record.title }}',
  'notification_template.kb_article.feedback.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ actor.name }} نے کہا کہ مضمون {{ record.display_id }} "{{ record.title }}" مددگار نہیں تھا۔\n\nان کا تبصرہ: {{ article.comment }}\n\nتمام تبصرے دیکھنے کے لیے مضمون کا رائے والا ٹیب کھولیں۔',
  'notification_template.kb_article.feedback.in_app':
    '{{ actor.name }} نے کہا کہ {{ record.display_id }} مددگار نہیں تھا: {{ article.comment }}',
  'notification_template.kb_article.feedback.subject':
    'رائے: {{ record.display_id }} {{ record.title }}',
  'notification_template.kb_article.rejected.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ actor.name }} نے مضمون {{ record.display_id }} "{{ record.title }}" مسودے کے طور پر واپس بھیج دیا۔\n\nوجہ: {{ article.reason }}',
  'notification_template.kb_article.rejected.in_app':
    '{{ record.display_id }} واپس بھیجا گیا: {{ article.reason }}',
  'notification_template.kb_article.rejected.subject':
    'واپس بھیجا گیا: {{ record.display_id }} {{ record.title }}',
  'notification_template.kb_article.review_due.body':
    'السلام علیکم {{ recipient.name }}،\n\nمضمون {{ record.display_id }} "{{ record.title }}" کا جائزہ {{ article.review_on }} کو ہونا تھا۔ دیکھیں کہ یہ اب بھی درست ہے، یا اس میں ترمیم کریں۔',
  'notification_template.kb_article.review_due.in_app':
    '{{ record.display_id }} کے جائزے کا وقت ہے: {{ record.title }}',
  'notification_template.kb_article.review_due.subject':
    'جائزے کا وقت: {{ record.display_id }} {{ record.title }}',
  'notification_template.kb_article.review_soon.body':
    'السلام علیکم {{ recipient.name }}،\n\nمضمون {{ record.display_id }} "{{ record.title }}" کا جائزہ {{ article.review_on }} کو ہونا ہے۔ اس سے پہلے دیکھیں کہ یہ اب بھی درست ہے، یا اس میں ترمیم کریں۔',
  'notification_template.kb_article.review_soon.in_app':
    '{{ record.display_id }} کا جائزہ {{ article.review_on }} کو ہے: {{ record.title }}',
  'notification_template.kb_article.review_soon.subject':
    'جائزہ قریب ہے: {{ record.display_id }} {{ record.title }}',
  'notification_template.kb_article.submitted.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ actor.name }} نے مضمون {{ record.display_id }} "{{ record.title }}" جائزے کے لیے بھیجا ہے۔ اسے کھول کر منظور کریں یا واپس بھیجیں۔',
  'notification_template.kb_article.submitted.in_app':
    '{{ actor.name }} نے {{ record.display_id }} جائزے کے لیے بھیجا: {{ record.title }}',
  'notification_template.kb_article.submitted.subject':
    'جائزہ درکار: {{ record.display_id }} {{ record.title }}',
  'notification_template.kb_article.withdrawn.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ actor.name }} نے مضمون {{ record.display_id }} "{{ record.title }}" واپس لے لیا۔ قارئین اب اسے نہیں دیکھ سکتے۔\n\nوجہ: {{ article.reason }}',
  'notification_template.kb_article.withdrawn.in_app':
    '{{ record.display_id }} واپس لیا گیا: {{ article.reason }}',
  'notification_template.kb_article.withdrawn.subject':
    'واپس لیا گیا: {{ record.display_id }} {{ record.title }}',
  'notification_template.kb_reminder_digest.daily.body':
    'السلام علیکم {{ recipient.name }}،\n\nاگلے 14 دنوں میں آپ کے کئی مضامین توجہ چاہتے ہیں: {{ reminders.review_soon }} کا جائزہ اور {{ reminders.expiry_soon }} کی میعاد ختم ہو رہی ہے۔ انہیں دیکھنے کے لیے علمی ذخیرہ کھولیں۔',
  'notification_template.kb_reminder_digest.daily.in_app':
    'اگلے 14 دنوں میں آپ کے مضامین: {{ reminders.review_soon }} کا جائزہ، {{ reminders.expiry_soon }} کی میعاد ختم',
  'notification_template.kb_reminder_digest.daily.subject':
    'آپ کے علمی مضامین: قریب آتے جائزے اور میعادیں',
  'notification_template.licence.expiry_warning.body':
    'السلام علیکم {{ recipient.name }}،\n\nلائسنس {{ licence.expires_at }} کو ختم ہو جائے گا (باقی دن: {{ licence.days_left }})۔\n\nاس سے پہلے تجدید کریں۔ ختم ہونے کے بعد رعایتی مدت ہوتی ہے، پھر صرف پڑھنے کا موڈ، جس میں لوگ اپنا ڈیٹا دیکھ اور ایکسپورٹ کر سکتے ہیں۔ تفصیل کے لیے ایڈمن › لائسنس کھولیں۔',
  'notification_template.licence.expiry_warning.in_app':
    'لائسنس {{ licence.expires_at }} کو ختم ہو جائے گا (باقی دن: {{ licence.days_left }})۔ اس سے پہلے تجدید کریں۔',
  'notification_template.licence.expiry_warning.subject':
    'لائسنس {{ licence.expires_at }} کو ختم ہو جائے گا',
  'notification_template.licence.limit_warning.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ licence.limit }}: {{ licence.total }} میں سے {{ licence.used }} استعمال ہو چکے۔ سب استعمال ہونے پر مزید شامل کرنا رد ہو جائے گا۔\n\nکچھ خالی کریں یا Extravis سے حد بڑھانے کو کہیں۔ تمام حدیں دیکھنے کے لیے ایڈمن › لائسنس کھولیں۔',
  'notification_template.licence.limit_warning.in_app':
    '{{ licence.limit }}: {{ licence.total }} میں سے {{ licence.used }} استعمال ہو چکے۔ سب استعمال ہونے پر مزید شامل کرنا رد ہو جائے گا۔',
  'notification_template.licence.limit_warning.subject':
    '{{ licence.limit }}: {{ licence.total }} میں سے {{ licence.used }} استعمال ہو چکے',
  'notification_template.mailbox.credential_expiring.body':
    'السلام علیکم {{ recipient.name }}،\n\nجو سیکرٹ یا سرٹیفکیٹ SupportX {{ record.title }} پڑھنے کے لیے استعمال کرتا ہے، وہ {{ mailbox.expires_at }} کو ختم ہو رہا ہے۔ اپنے Microsoft یا Google ایڈمن کنسول میں نیا بنائیں، پھر ایڈمن › میل میں درج کریں تاکہ میل آتی رہے۔',
  'notification_template.mailbox.credential_expiring.in_app':
    '{{ record.title }} کی ایپ کا سیکرٹ یا سرٹیفکیٹ {{ mailbox.expires_at }} کو ختم ہو رہا ہے',
  'notification_template.mailbox.credential_expiring.subject':
    'میل باکس {{ record.title }}: ایپ کی اسناد جلد ختم ہو رہی ہیں',
  'notification_template.mailbox.failing.body':
    'السلام علیکم {{ recipient.name }}،\n\nSupportX {{ record.title }} نہیں پڑھ سکتا: {{ mailbox.reason }}۔\n\nجب تک یہ ٹھیک نہ ہو، میل سرور پر انتظار کرتی ہے۔ میل باکس دیکھنے کے لیے ایڈمن › میل کھولیں۔',
  'notification_template.mailbox.failing.in_app':
    '{{ record.title }} نے کام کرنا بند کر دیا: {{ mailbox.reason }}',
  'notification_template.mailbox.failing.subject':
    'میل باکس {{ record.title }} نے کام کرنا بند کر دیا',
  'notification_template.mailbox.mail_held.body':
    'السلام علیکم {{ recipient.name }}،\n\nایک بھیجنے والے نے {{ record.title }} پر ایک گھنٹے میں 10 سے زیادہ پیغامات بھیجے، جوابات سمیت۔ SupportX ریکارڈ بنانے کے بجائے ان کی مزید میل روک لیتا ہے، اس لیے کچھ ضائع نہیں ہوتا اور کوئی لوپ نہیں چلتا۔\n\nایڈمن › میل کھولیں، روکے گئے پیغامات کا جائزہ لیں، اور انہیں دوبارہ داخل کریں یا رد کریں۔',
  'notification_template.mailbox.mail_held.in_app':
    '{{ record.title }} کی میل جائزے کے لیے روکی گئی: ایک بھیجنے والے نے ایک گھنٹے میں 10 سے زیادہ پیغامات بھیجے',
  'notification_template.mailbox.mail_held.subject':
    'میل باکس {{ record.title }}: میل جائزے کے لیے روکی گئی',
  'notification_template.outgoing_mail.not_sent.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ mail.count }} ای میلز کبھی نہیں بھیجی گئیں کیونکہ جانے والی میل 7 دن میں سیٹ اپ نہیں ہوئی۔ سب سے پرانی {{ mail.oldest_at }} کی تھی۔ یہ دیر سے نہیں بھیجی جائیں گی۔ جانے والی میل سیٹ اپ کرنے کے لیے ایڈمن › میل کھولیں۔',
  'notification_template.outgoing_mail.not_sent.in_app':
    '{{ mail.count }} ای میلز کبھی نہیں بھیجی گئیں: جانے والی میل 7 دن میں سیٹ اپ نہیں ہوئی (سب سے پرانی {{ mail.oldest_at }} کی)۔ میل سیٹ اپ کریں تاکہ اگلی ای میلز جائیں۔',
  'notification_template.outgoing_mail.not_sent.subject':
    '{{ mail.count }} ای میلز کبھی نہیں بھیجی گئیں',
  'notification_template.problem.assigned.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" اب {{ assignee.name }} کو تفویض ہے۔\n\nترجیح: {{ record.priority }}\nحالت: {{ record.status }}',
  'notification_template.problem.assigned.in_app':
    '{{ record.display_id }} {{ assignee.name }} کو تفویض: {{ record.title }}',
  'notification_template.problem.assigned.subject':
    '{{ assignee.name }} کو تفویض: {{ record.display_id }} {{ record.title }}',
  'notification_template.problem.closed.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" بند کر دیا گیا۔',
  'notification_template.problem.closed.in_app': '{{ record.display_id }} بند ہو گیا',
  'notification_template.problem.closed.subject': 'بند: {{ record.display_id }} {{ record.title }}',
  'notification_template.problem.created_in_group.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" آپ کے گروپ میں بنایا گیا۔',
  'notification_template.problem.created_in_group.in_app':
    'نیا مسئلہ: {{ record.display_id }} {{ record.title }}',
  'notification_template.problem.created_in_group.subject':
    'آپ کے گروپ میں نیا مسئلہ: {{ record.display_id }} {{ record.title }}',
  'notification_template.problem.investigator_added.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ actor.name }} نے آپ کو {{ record.display_id }} "{{ record.title }}" پر تفتیش کار کے طور پر شامل کیا۔ آپ اس کے کام اور ورک لاگ دیکھ سکتے ہیں۔',
  'notification_template.problem.investigator_added.in_app':
    'آپ {{ record.display_id }} کی تفتیش کر رہے ہیں: {{ record.title }}',
  'notification_template.problem.investigator_added.subject':
    'آپ {{ record.display_id }} {{ record.title }} کی تفتیش کر رہے ہیں',
  'notification_template.problem.known_error.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" اب ایک معلوم خرابی ہے۔ اس کا عارضی حل آپ کے واقعات پر لگایا جا سکتا ہے۔',
  'notification_template.problem.known_error.in_app':
    '{{ record.display_id }} معلوم خرابی ہے: اس کا عارضی حل لگائیں',
  'notification_template.problem.known_error.subject':
    'معلوم خرابی: {{ record.display_id }} {{ record.title }}',
  'notification_template.problem.mentioned.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ conversation.author }} نے {{ record.display_id }} "{{ record.title }}" پر آپ کا ذکر کیا:\n\n{{ conversation.excerpt }}',
  'notification_template.problem.mentioned.in_app':
    '{{ conversation.author }} نے {{ record.display_id }} پر آپ کا ذکر کیا',
  'notification_template.problem.mentioned.subject':
    '{{ conversation.author }} نے {{ record.display_id }} {{ record.title }} پر آپ کا ذکر کیا',
  'notification_template.problem.note.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ conversation.author }} نے {{ record.display_id }} "{{ record.title }}" پر لکھا:\n\n{{ conversation.excerpt }}',
  'notification_template.problem.note.in_app':
    '{{ conversation.author }} نے {{ record.display_id }} پر لکھا',
  'notification_template.problem.note.subject':
    '{{ record.display_id }} {{ record.title }} پر نیا نوٹ',
  'notification_template.problem.resolved.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" حل ہو گیا۔ اس سے ہونے والے واقعات دیکھیں اور انہیں حل کریں۔',
  'notification_template.problem.resolved.in_app':
    '{{ record.display_id }} حل ہو گیا: {{ record.title }}',
  'notification_template.problem.resolved.subject':
    'حل ہوا: {{ record.display_id }} {{ record.title }}',
  'notification_template.problem.target_breached.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" اپنی {{ sla.target }} ہدف تاریخ سے آگے نکل گیا۔',
  'notification_template.problem.target_breached.in_app':
    '{{ record.display_id }} ہدف تاریخ سے آگے ہے',
  'notification_template.problem.target_breached.subject':
    'تاخیر شدہ: {{ record.display_id }} {{ record.title }}',
  'notification_template.problem.target_warning.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" اپنی {{ sla.target }} ہدف تاریخ کے قریب ہے۔',
  'notification_template.problem.target_warning.in_app':
    '{{ record.display_id }}: ہدف تاریخ قریب ہے',
  'notification_template.problem.target_warning.subject':
    'جلد واجب: {{ record.display_id }} {{ record.title }}',
  'notification_template.problem.updated_in_group.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ کے گروپ میں {{ record.display_id }} "{{ record.title }}" اپ ڈیٹ ہوا۔\n\nحالت: {{ record.status }}',
  'notification_template.problem.updated_in_group.in_app':
    'آپ کے گروپ میں اپ ڈیٹ: {{ record.display_id }} {{ record.title }}',
  'notification_template.problem.updated_in_group.subject':
    'آپ کے گروپ میں اپ ڈیٹ: {{ record.display_id }} {{ record.title }}',
  'notification_template.problem_repeat.detected.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ incident.count }} واقعات "{{ rule.name }}" سے ملتے ہیں ({{ category.name }}، {{ site.name }})۔ انہیں دیکھیں اور اگر ان کی وجہ ایک ہو تو مسئلہ بنائیں۔',
  'notification_template.problem_repeat.detected.in_app':
    '{{ incident.count }} ملتے جلتے واقعات: {{ rule.name }}',
  'notification_template.problem_repeat.detected.subject':
    '{{ incident.count }} ملتے جلتے واقعات: {{ rule.name }}',
  'notification_template.purchase_order.invoice_due.body':
    'السلام علیکم {{ recipient.name }}،\n\nپرچیز آرڈر {{ record.display_id }} "{{ record.title }}" کی انوائس {{ invoice.number }} کی ادائیگی {{ invoice.due_on }} کو ہے۔',
  'notification_template.purchase_order.invoice_due.in_app':
    'انوائس {{ invoice.number }} کی ادائیگی {{ invoice.days_left }} دن میں',
  'notification_template.purchase_order.invoice_due.subject':
    'انوائس کی ادائیگی: {{ record.display_id }} {{ record.title }}',
  'notification_template.release.public_reply.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ conversation.author }} نے {{ record.display_id }} "{{ record.title }}" پر جواب دیا:\n\n{{ conversation.excerpt }}',
  'notification_template.release.public_reply.in_app':
    '{{ conversation.author }} نے {{ record.display_id }} پر جواب دیا',
  'notification_template.release.public_reply.subject':
    '{{ record.display_id }} پر نیا جواب: {{ record.title }}',
  'notification_template.reminder.due.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" پر آپ کی یاد دہانی {{ reminder.at }} پر ہے:\n\n{{ reminder.note }}',
  'notification_template.reminder.due.in_app':
    '{{ reminder.at }} پر یاد دہانی: {{ reminder.note }}',
  'notification_template.reminder.due.subject':
    'یاد دہانی: {{ reminder.note }} ({{ record.display_id }})',
  'notification_template.report_schedule.recipients_skipped.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.title }} کا پچھلا رن کچھ وصول کنندگان کو نہیں بھیجا گیا، کیونکہ ان کے کردار رپورٹ میں استعمال ہونے والا ایک فیلڈ نہیں دکھاتے۔\n\nچھوڑے گئے لوگ: {{ skipped.count }}\nوہ فیلڈ جو وہ نہیں دیکھ سکتے: {{ fields.labels }}\n\nباقی سب کو رپورٹ مل گئی۔ سب کو شامل کرنے کے لیے یہ فیلڈ رپورٹ سے نکال دیں، یا کسی ایڈمنسٹریٹر سے ان کے کرداروں کی فیلڈ رسائی بدلنے کو کہیں۔',
  'notification_template.report_schedule.recipients_skipped.in_app':
    '{{ record.title }} نے کچھ لوگوں کو چھوڑ دیا (چھوڑے گئے لوگ: {{ skipped.count }})۔ وہ فیلڈ جو وہ نہیں دیکھ سکتے: {{ fields.labels }}',
  'notification_template.report_schedule.recipients_skipped.subject':
    '{{ record.title }} سب تک نہیں پہنچی',
  'notification_template.rule_step.assignee_unavailable.body':
    'السلام علیکم {{ recipient.name }}،\n\nایک قاعدے یا ایسکلیشن کو {{ record.display_id }} "{{ record.title }}" کو {{ unavailable.person }} کے سپرد کرنا تھا، جو {{ unavailable.reason }}۔ یہ کسی کو تفویض کیے بغیر گروپ میں چلا گیا۔ براہ کرم کسی کو تفویض کریں یا قاعدہ بدلیں۔',
  'notification_template.rule_step.assignee_unavailable.in_app':
    '{{ record.display_id }} کسی کو تفویض کیے بغیر اپنے گروپ میں چلا گیا: {{ unavailable.person }} {{ unavailable.reason }}',
  'notification_template.rule_step.assignee_unavailable.subject':
    'کسی کو تفویض نہیں: {{ record.display_id }} {{ record.title }}',
  'notification_template.security.locked_out.body':
    'السلام علیکم {{ recipient.name }}،\n\nغلط پاس ورڈ سے کئی بار سائن اِن کی کوشش کے بعد آپ کا اکاؤنٹ {{ notice.when }} پر مقفل ہو گیا ({{ notice.place }})۔\n\nآپ جلد از جلد {{ notice.opens_at }} کے بعد دوبارہ کوشش کر سکتے ہیں۔ مزید غلط پاس ورڈ آزمائے گئے تو انتظار بڑھ جائے گا۔\n\nاگر یہ آپ نہیں تھے تو کوئی آپ کا یوزر نیم جانتا ہو سکتا ہے۔ اندر آنے کے بعد اپنا پاس ورڈ بدلیں اور اپنا اکاؤنٹ دیکھیں: {{ record.link }}',
  'notification_template.security.locked_out.in_app':
    'ناکام سائن اِن کے بعد آپ کا اکاؤنٹ مقفل ہو گیا۔ جلد از جلد {{ notice.opens_at }} کے بعد دوبارہ کوشش کریں۔',
  'notification_template.security.locked_out.subject':
    'ناکام سائن اِن کے بعد آپ کا اکاؤنٹ مقفل ہو گیا',
  'notification_template.security.mfa_added.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ کے اکاؤنٹ میں {{ notice.when }} پر سائن اِن جانچ (تصدیقی ایپ، سکیورٹی کی یا ریکوری کوڈ) شامل کی گئی ({{ notice.place }})۔\n\nاگر یہ آپ تھے تو کچھ کرنے کی ضرورت نہیں۔ اگر نہیں تو فوراً اپنے منتظم کو بتائیں۔ آپ کا اکاؤنٹ: {{ record.link }}',
  'notification_template.security.mfa_added.in_app':
    'آپ کے اکاؤنٹ میں سائن اِن جانچ (MFA) شامل کی گئی ({{ notice.when }})',
  'notification_template.security.mfa_added.subject': 'آپ کے اکاؤنٹ میں سائن اِن جانچ شامل کی گئی',
  'notification_template.security.mfa_removed.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ کے اکاؤنٹ سے {{ notice.when }} پر سائن اِن جانچ (تصدیقی ایپ، سکیورٹی کی یا ریکوری کوڈ) ہٹا دی گئی ({{ notice.place }})۔\n\nاگر یہ آپ تھے تو کچھ کرنے کی ضرورت نہیں۔ اگر نہیں تو اپنا پاس ورڈ بدلیں اور فوراً اپنے منتظم کو بتائیں۔ آپ کا اکاؤنٹ: {{ record.link }}',
  'notification_template.security.mfa_removed.in_app':
    'آپ کے اکاؤنٹ سے سائن اِن جانچ (MFA) ہٹا دی گئی ({{ notice.when }})',
  'notification_template.security.mfa_removed.subject': 'آپ کے اکاؤنٹ سے سائن اِن جانچ ہٹا دی گئی',
  'notification_template.security.new_device.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ کے اکاؤنٹ میں ابھی ایسے براؤزر یا آلے سے سائن اِن ہوا جو آپ نے پہلے استعمال نہیں کیا:\n\n{{ notice.device }}\n{{ notice.place }}\n{{ notice.when }}\n\nاگر یہ آپ تھے تو کچھ کرنے کی ضرورت نہیں۔ اگر نہیں، تو اپنا پاس ورڈ بدلیں اور اپنے اکاؤنٹ میں "باقی ہر جگہ سے سائن آؤٹ کریں" استعمال کریں: {{ record.link }}',
  'notification_template.security.new_device.in_app':
    '{{ notice.device }} سے نیا سائن اِن ({{ notice.place }})',
  'notification_template.security.new_device.subject':
    'آپ کے اکاؤنٹ میں نیا سائن اِن: {{ notice.device }}',
  'notification_template.security.password_changed.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ کے اکاؤنٹ کا پاس ورڈ {{ notice.when }} پر بدلا گیا ({{ notice.place }})۔\n\nاگر یہ آپ تھے تو کچھ کرنے کی ضرورت نہیں۔ اگر نہیں تو فوراً سائن اِن صفحے سے پاس ورڈ ری سیٹ کریں اور اپنے منتظم کو بتائیں۔ آپ کا اکاؤنٹ: {{ record.link }}',
  'notification_template.security.password_changed.in_app':
    'آپ کا پاس ورڈ بدل دیا گیا ({{ notice.when }})',
  'notification_template.security.password_changed.subject': 'آپ کا پاس ورڈ بدل دیا گیا',
  'notification_template.service_account.needs_owner.body':
    'سلام {{ recipient.name }}،\nسروس اکاؤنٹ {{ record.title }} کے ذمہ دار شخص کو غیر فعال کر دیا گیا ہے۔ اکاؤنٹ کام کرتا رہے گا؛ براہِ کرم نیا مالک منتخب کریں۔ {{ record.link }}',
  'notification_template.service_account.needs_owner.in_app':
    '{{ record.title }} کو نئے مالک کی ضرورت ہے',
  'notification_template.service_account.needs_owner.subject':
    '{{ record.title }} کو نئے مالک کی ضرورت ہے',
  'notification_template.service_request.answers_needed.body':
    'السلام علیکم {{ recipient.name }}،\n\nہمیں آپ کی درخواست "{{ record.title }}" بطور {{ record.display_id }} موصول ہوئی۔ آگے بڑھنے سے پہلے براہِ کرم چند سوالات کے جواب دیں: {{ record.link }}',
  'notification_template.service_request.answers_needed.in_app':
    '{{ record.display_id }} کو آگے بڑھنے سے پہلے چند جوابات درکار ہیں',
  'notification_template.service_request.answers_needed.subject':
    'آپ کی درخواست {{ record.display_id }} کے لیے چند جوابات درکار ہیں',
  'notification_template.service_request.answers_needed_no_access.body':
    'السلام علیکم {{ recipient.name }}،\n\nہمیں آپ کی درخواست "{{ record.title }}" بطور {{ record.display_id }} موصول ہوئی۔ آگے بڑھنے سے پہلے اسے کچھ مزید تفصیلات درکار ہیں۔ آپ کا سروس ڈیسک آپ کے ساتھ انہیں مکمل کر سکتا ہے، یا آپ کو سیلف سروس پورٹل تک رسائی دے سکتا ہے تاکہ آپ خود جواب دے سکیں۔',
  'notification_template.service_request.answers_needed_no_access.in_app':
    '{{ record.display_id }} کو آگے بڑھنے سے پہلے چند جوابات درکار ہیں',
  'notification_template.service_request.answers_needed_no_access.subject':
    'آپ کی درخواست {{ record.display_id }} کے لیے چند جوابات درکار ہیں',
  'notification_template.service_request.approval_decided_by_mail.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" پر آپ کی منظوری کا فیصلہ اس کی ای میل کے جواب سے ہوا۔ اگر آپ نے یہ جواب نہیں بھیجا تو ابھی اپنے سروس ڈیسک کو بتائیں۔',
  'notification_template.service_request.approval_decided_by_mail.in_app':
    'آپ کے ای میل جواب نے {{ record.display_id }} پر آپ کی منظوری کا فیصلہ کیا',
  'notification_template.service_request.approval_decided_by_mail.subject':
    'آپ کے ای میل جواب نے {{ record.display_id }} پر منظوری کا فیصلہ کیا',
  'notification_template.service_request.approval_fallback.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} «{{ record.title }}» کا کوئی فعال منظوری دہندہ نہیں، اس لیے یہ منظوری کے منتظم کا منتظر ہے۔',
  'notification_template.service_request.approval_fallback.in_app':
    '{{ record.display_id }} کا کوئی فعال منظوری دہندہ نہیں، یہ منظوری کے منتظم کا منتظر ہے: {{ record.title }}',
  'notification_template.service_request.approval_fallback.subject':
    'منظوری منتظر: {{ record.display_id }} {{ record.title }}',
  'notification_template.service_request.approval_requested.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ requester.name }} نے {{ record.display_id }} «{{ record.title }}» کی درخواست کی ہے، اور یہ آپ کی منظوری کی منتظر ہے۔\n\n{{ service_request.answers }}\n\nمنظور یا مسترد کریں: {{ approval_link }}\n\n{{ approval_note }}',
  'notification_template.service_request.approval_requested.in_app':
    '{{ record.display_id }} آپ کی منظوری کا منتظر ہے: {{ record.title }}',
  'notification_template.service_request.approval_requested.subject':
    'آپ کی منظوری: {{ record.display_id }} {{ record.title }}',
  'notification_template.service_request.approval_restarted.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کا ایک جواب بدل گیا، اس لیے اس کی منظوری دوبارہ شروع ہوئی۔ آپ کی پچھلی منظوری اور اس کا لنک اب شمار نہیں؛ اگر آپ منظوری دہندہ ہیں تو آپ سے دوبارہ پوچھا جائے گا۔',
  'notification_template.service_request.approval_restarted.in_app':
    'تبدیلی کے بعد {{ record.display_id }} کی منظوری دوبارہ شروع ہوئی',
  'notification_template.service_request.approval_restarted.subject':
    'منظوری دوبارہ شروع: {{ record.display_id }} {{ record.title }}',
  'notification_template.service_request.approved.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ کی درخواست {{ record.display_id }} «{{ record.title }}» منظور ہو گئی۔ ہم اب اس پر کام کر رہے ہیں۔',
  'notification_template.service_request.approved.in_app':
    '{{ record.display_id }} منظور ہو گئی: {{ record.title }}',
  'notification_template.service_request.approved.subject':
    'منظور: {{ record.display_id }} {{ record.title }}',
  'notification_template.service_request.clarification_answered.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" پر آپ کے سوال کا جواب آ گیا ہے۔ جواب پڑھنے اور فیصلہ کرنے کے لیے درخواست کھولیں۔',
  'notification_template.service_request.clarification_answered.in_app':
    '{{ record.display_id }} پر آپ کے سوال کا جواب آ گیا',
  'notification_template.service_request.clarification_answered.subject':
    'جواب آ گیا: {{ record.display_id }} {{ record.title }}',
  'notification_template.service_request.fulfilled.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ کی درخواست {{ record.display_id }} «{{ record.title }}» مکمل ہو گئی۔ براہ کرم تصدیق کریں کہ آپ کو مل گئی، یا بتائیں اگر کچھ رہ گیا ہو۔',
  'notification_template.service_request.fulfilled.in_app':
    '{{ record.display_id }} مکمل ہو گئی: {{ record.title }}',
  'notification_template.service_request.fulfilled.subject':
    'مکمل: {{ record.display_id }} {{ record.title }}',
  'notification_template.service_request.public_reply.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ conversation.author }} نے {{ record.display_id }} "{{ record.title }}" پر جواب دیا:\n\n{{ conversation.excerpt }}',
  'notification_template.service_request.public_reply.in_app':
    '{{ conversation.author }} نے {{ record.display_id }} پر جواب دیا',
  'notification_template.service_request.public_reply.subject':
    '{{ record.display_id }} پر نیا جواب: {{ record.title }}',
  'notification_template.service_request.ready_to_fulfil.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} «{{ record.title }}» کے سب کام ہو گئے، مگر یہ کسی کو تفویض نہیں۔ اپنے گروپ کے کسی فرد کو تفویض کریں تاکہ وہ اسے مکمل کرے۔',
  'notification_template.service_request.ready_to_fulfil.in_app':
    '{{ record.display_id }} تکمیل کے لیے تیار ہے: کسی کو تفویض کریں',
  'notification_template.service_request.ready_to_fulfil.subject':
    'تکمیل کے لیے تیار: {{ record.display_id }} {{ record.title }}',
  'notification_template.service_request.received.body':
    'السلام علیکم {{ recipient.name }}،\n\nہمیں آپ کی درخواست «{{ record.title }}» موصول ہوئی اور اسے {{ record.display_id }} کے طور پر درج کر لیا گیا۔ ہم آپ کو باخبر رکھیں گے۔\n\n{{ service_request.answers }}',
  'notification_template.service_request.received.in_app':
    '{{ record.display_id }} موصول ہوئی: {{ record.title }}',
  'notification_template.service_request.received.subject':
    'آپ کی درخواست {{ record.display_id }} موصول ہوئی: {{ record.title }}',
  'notification_template.service_request.rejected.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ کی درخواست {{ record.display_id }} «{{ record.title }}» منظور نہیں ہوئی۔{% if approval.comment %}\n\nمنظوری دینے والے نے کہا: {{ approval.comment }}{% endif %}',
  'notification_template.service_request.rejected.in_app':
    '{{ record.display_id }} منظور نہیں ہوئی: {{ record.title }}',
  'notification_template.service_request.rejected.subject':
    'نامنظور: {{ record.display_id }} {{ record.title }}',
  'notification_template.service_request.withdrawn.body':
    'السلام علیکم {{ recipient.name }}،\n\nآپ کی درخواست {{ record.display_id }} «{{ record.title }}» واپس لے لی گئی۔ اس پر مزید کچھ نہیں ہوگا۔',
  'notification_template.service_request.withdrawn.in_app':
    '{{ record.display_id }} واپس لی گئی: {{ record.title }}',
  'notification_template.service_request.withdrawn.subject':
    'واپس لی گئی: {{ record.display_id }} {{ record.title }}',
  'notification_template.service_request.workflow_waiting.body':
    'ہیلو {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" کا ورک فلو {{ wait.kind }}۔ یہ دیکھنے کے لیے کہ اسے کیا چاہیے، درخواست کھولیں۔',
  'notification_template.service_request.workflow_waiting.in_app':
    '{{ record.display_id }}: {{ wait.kind }}',
  'notification_template.service_request.workflow_waiting.subject':
    'انتظار میں: {{ record.display_id }} {{ record.title }}',
  'notification_template.sign_in_secret.expiring.body':
    'السلام علیکم {{ recipient.name }}،\n\nسنگل سائن آن "{{ record.title }}" کی {{ notice.item }} {{ notice.left }} ({{ notice.expires }})۔ ختم ہونے پر لوگ اس کے ذریعے سائن اِن نہیں کر سکیں گے۔ شناخت فراہم کنندہ سے اس کی تجدید کریں اور سائن اِن اور سیکیورٹی میں اپ ڈیٹ کریں: {{ record.link }}',
  'notification_template.sign_in_secret.expiring.in_app':
    '{{ record.title }}: {{ notice.item }} {{ notice.left }} ({{ notice.expires }})',
  'notification_template.sign_in_secret.expiring.subject':
    'سنگل سائن آن {{ record.title }}: {{ notice.item }} {{ notice.left }}',
  'notification_template.software_licence.expiry_due.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.title }} کا سافٹ ویئر لائسنس {{ record.display_id }} {{ software_licence.expires_on }} کو، {{ software_licence.days_left }} میں ختم ہو رہا ہے۔ اس کی تجدید کریں یا اسے ختم ہونے دیں۔',
  'notification_template.software_licence.expiry_due.in_app':
    'لائسنس {{ software_licence.days_left }} میں ختم: {{ record.title }}',
  'notification_template.software_licence.expiry_due.subject':
    'لائسنس {{ software_licence.days_left }} میں ختم: {{ record.display_id }} {{ record.title }}',
  'notification_template.support_grant.ended.body':
    'سلام {{ recipient.name }}،\n\n{{ record.title }} کی Extravis سپورٹ رسائی ختم ہو گئی ہے اور ان کا اکاؤنٹ ہٹایا جا رہا ہے۔ دیکھیں اس دوران کیا کیا گیا: {{ record.link }}',
  'notification_template.support_grant.ended.in_app':
    '{{ record.title }} کی سپورٹ رسائی ختم ہو گئی',
  'notification_template.support_grant.ended.subject': 'وینڈر سپورٹ ختم: {{ record.title }}',
  'notification_template.support_grant.extended.body':
    'سلام {{ recipient.name }}،\n\n{{ record.title }} کی Extravis سپورٹ رسائی میں توسیع کی گئی۔ ختم ہونے کا نیا وقت دیکھیں: {{ record.link }}',
  'notification_template.support_grant.extended.in_app':
    '{{ record.title }} کی سپورٹ رسائی میں توسیع کی گئی',
  'notification_template.support_grant.extended.subject':
    'وینڈر سپورٹ میں توسیع: {{ record.title }}',
  'notification_template.support_grant.first_used.body':
    'سلام {{ recipient.name }}،\n\n{{ record.title }} نے پہلی بار اپنی Extravis سپورٹ رسائی سے سائن اِن کیا ہے۔ ان کے کام آڈٹ لاگ میں Extravis سپورٹ کے نام سے ہیں: {{ record.link }}',
  'notification_template.support_grant.first_used.in_app':
    '{{ record.title }} نے پہلی بار اپنی سپورٹ رسائی سے سائن اِن کیا',
  'notification_template.support_grant.first_used.subject':
    'سپورٹ انجینئر نے سائن اِن کیا: {{ record.title }}',
  'notification_template.support_grant.granted.body':
    'سلام {{ recipient.name }}،\n\n{{ record.title }} کو Extravis سپورٹ کی عارضی رسائی دی گئی۔ دیکھیں کس نے دی، کیوں اور کب تک: {{ record.link }}',
  'notification_template.support_grant.granted.in_app':
    'Extravis سپورٹ رسائی {{ record.title }} کو دی گئی',
  'notification_template.support_grant.granted.subject': 'وینڈر سپورٹ دی گئی: {{ record.title }}',
  'notification_template.support_grant.removal_stuck.body':
    'سلام {{ recipient.name }}،\n\n{{ record.title }} کی رسائی ایک دن سے زیادہ پہلے ختم ہو گئی، لیکن ان کا سائن اِن اکاؤنٹ ابھی تک ہٹایا نہیں جا سکا۔ یہ استعمال نہیں ہو سکتا، اور SupportX کوشش جاری رکھتا ہے۔ اگر یہ جاری رہے تو جانچیں کہ سائن اِن سروس دستیاب ہے: {{ record.link }}',
  'notification_template.support_grant.removal_stuck.in_app':
    '{{ record.title }} کا سپورٹ اکاؤنٹ رسائی ختم ہونے کے ایک دن بعد بھی نہیں ہٹایا گیا',
  'notification_template.support_grant.removal_stuck.subject':
    'سپورٹ اکاؤنٹ نہیں ہٹایا گیا: {{ record.title }}',
  'notification_template.task.assigned.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" پر کام "{{ task.title }}" اب آپ کا ہے۔',
  'notification_template.task.assigned.in_app':
    '{{ record.display_id }} پر {{ task.title }} اب آپ کا ہے',
  'notification_template.task.assigned.subject':
    'آپ کے لیے کام: {{ task.title }} ({{ record.display_id }})',
  'notification_template.task.overdue.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" پر آپ کے کام "{{ task.title }}" کا وقت {{ task.due_at }} تھا اور یہ ابھی کھلا ہے۔',
  'notification_template.task.overdue.in_app': '{{ task.title }} کا وقت {{ task.due_at }} تھا',
  'notification_template.task.overdue.subject':
    'تاخیر شدہ: {{ task.title }} ({{ record.display_id }})',
  'notification_template.task.starts_soon.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.display_id }} "{{ record.title }}" پر آپ کا کام "{{ task.title }}" {{ task.starts_at }} پر شروع ہوگا۔',
  'notification_template.task.starts_soon.in_app':
    '{{ task.title }} {{ task.starts_at }} پر شروع ہوگا',
  'notification_template.task.starts_soon.subject':
    'جلد شروع: {{ task.title }} ({{ record.display_id }})',
  'notification_template.vendor_document.expiring.body':
    'السلام علیکم {{ recipient.name }}،\n\n{{ record.title }} کا {{ vendor_document.type }}{% if vendor_document.reference %} ({{ vendor_document.reference }}){% endif %} {{ vendor_document.expires_on }} کو ختم ہو رہا ہے۔ باقی دن: {{ vendor_document.days_left }}۔\n\nوینڈر سے اس کی تجدید کروائیں اور نئی دستاویز شامل کریں: {{ record.link }}',
  'notification_template.vendor_document.expiring.in_app':
    '{{ record.title }} کا {{ vendor_document.type }} {{ vendor_document.expires_on }} کو ختم ہو رہا ہے (باقی دن: {{ vendor_document.days_left }})',
  'notification_template.vendor_document.expiring.subject':
    '{{ record.title }} کا {{ vendor_document.type }} {{ vendor_document.expires_on }} کو ختم ہو رہا ہے',
  'notification_template.verified_domain.lapsed.body':
    'السلام علیکم {{ recipient.name }}،\n\nSupportX تین دن تک {{ record.title }} کا تصدیقی ریکارڈ نہیں ڈھونڈ سکا، اس لیے یہ ڈومین اب تصدیق شدہ نہیں اور اس کے سائن اِن اب آپ کے سنگل سائن آن پر نہیں بھیجے جاتے۔ ریکارڈ دوبارہ شائع کریں اور سائن اِن اور سکیورٹی میں اسے جانچیں: {{ record.link }}',
  'notification_template.verified_domain.lapsed.in_app':
    '{{ record.title }} اب تصدیق شدہ نہیں: اس کی سائن اِن روٹنگ رک گئی ہے',
  'notification_template.verified_domain.lapsed.subject':
    'ڈومین {{ record.title }} اب تصدیق شدہ نہیں رہا',
  'notification_template.work_item_view.unshared.body':
    'السلام علیکم {{ recipient.name }}،\nآپ کا محفوظ منظر {{ record.title }} {{ view.field }} پر فلٹر کرتا ہے، جسے وہ کچھ لوگ نہیں دیکھ سکتے جن کے ساتھ آپ نے اسے شیئر کیا۔ اب یہ صرف آپ کے لیے ہے؛ اور کچھ نہیں بدلا۔ اسے دوبارہ شیئر کرنے کے لیے وہ شرط ہٹائیں اور چنیں کہ کون دیکھے۔ {{ record.link }}',
  'notification_template.work_item_view.unshared.in_app':
    '{{ record.title }} اب نجی ہے: یہ {{ view.field }} پر فلٹر کرتا ہے',
  'notification_template.work_item_view.unshared.subject':
    'آپ کا منظر {{ record.title }} اب نجی ہے',
  'notification_value.unnamed_requester': 'درخواست گزار',
  'notification_variable.acknowledgement.comment': 'تصدیق › تبصرہ',
  'notification_variable.actor.name': 'تبدیل کنندہ › نام',
  'notification_variable.approval.comment': 'منظوری دینے والے کا تبصرہ',
  'notification_variable.approval_link': 'منظوری › لنک',
  'notification_variable.approval_note': 'منظوری › لنک نوٹ',
  'notification_variable.article.comment': 'مضمون › قاری کا تبصرہ',
  'notification_variable.article.expires_on': 'مضمون › میعاد ختم ہونے کی تاریخ',
  'notification_variable.article.reason': 'مضمون › وجہ',
  'notification_variable.article.review_on': 'مضمون › جائزے کی تاریخ',
  'notification_variable.assignee.name': 'تکنیکی ماہر › نام',
  'notification_variable.break_glass.person': 'ہنگامی منتظم › نام',
  'notification_variable.category.name': 'زمرہ',
  'notification_variable.change.from_status': 'تبدیلی › سابقہ حالت',
  'notification_variable.connector.name': 'کنیکٹر › نام',
  'notification_variable.connector.reason': 'کنیکٹر › وجہ',
  'notification_variable.contract.days_left': 'معاہدہ › باقی دن',
  'notification_variable.contract.ends_on': 'معاہدہ › اختتام',
  'notification_variable.contract.vendor': 'معاہدہ › فروش کنندہ',
  'notification_variable.contract_line.description': 'معاہدے کی سطر › تفصیل',
  'notification_variable.contract_line.percent': 'معاہدے کی سطر › استعمال شدہ فیصد',
  'notification_variable.conversation.author': 'جواب یا نوٹ › مصنف',
  'notification_variable.conversation.excerpt': 'جواب یا نوٹ › متن',
  'notification_variable.custom_field.direction': 'اپنی مرضی کا خانہ › کیا چل رہا تھا',
  'notification_variable.custom_field.name': 'اپنی مرضی کا خانہ › نام',
  'notification_variable.delegation.delegate': 'نائب',
  'notification_variable.delegation.delegator': 'تفویض کرنے والا منظوری دہندہ',
  'notification_variable.delegation.ends_at': 'تفویض کا اختتام',
  'notification_variable.delegation.starts_at': 'تفویض کا آغاز',
  'notification_variable.holder.name': 'حامل › نام',
  'notification_variable.holdings.assets': 'ہولڈنگز › اثاثے',
  'notification_variable.holdings.count': 'ہولڈنگز › تعداد',
  'notification_variable.incident.count': 'واقعات کی تعداد',
  'notification_variable.invoice.days_left': 'انوائس › باقی دن',
  'notification_variable.invoice.due_on': 'انوائس › ادائیگی کی تاریخ',
  'notification_variable.invoice.number': 'انوائس › نمبر',
  'notification_variable.licence.days_left': 'لائسنس › باقی دن',
  'notification_variable.licence.expires_at': 'لائسنس › ختم ہونے کی تاریخ',
  'notification_variable.licence.limit': 'لائسنس › حد',
  'notification_variable.licence.total': 'لائسنس › اجازت',
  'notification_variable.licence.used': 'لائسنس › استعمال شدہ',
  'notification_variable.mail.count': 'میل › نہ بھیجی گئی ای میلز',
  'notification_variable.mail.oldest_at': 'میل › سب سے پرانی',
  'notification_variable.mailbox.address': 'میل باکس › پتہ',
  'notification_variable.mailbox.expires_at': 'میل باکس › اسناد کی میعاد',
  'notification_variable.mailbox.reason': 'میل باکس › وجہ',
  'notification_variable.notice.body': 'پیغام › متن',
  'notification_variable.notice.subject': 'پیغام › موضوع',
  'notification_variable.recipient.name': 'وصول کنندہ › نام',
  'notification_variable.record.display_id': 'ریکارڈ › شناخت',
  'notification_variable.record.link': 'ریکارڈ › لنک',
  'notification_variable.record.priority': 'ریکارڈ › ترجیح',
  'notification_variable.record.status': 'ریکارڈ › حالت',
  'notification_variable.record.title': 'ریکارڈ › موضوع',
  'notification_variable.reminder.at': 'یاد دہانی کا وقت',
  'notification_variable.reminder.note': 'یاد دہانی کا نوٹ',
  'notification_variable.reminders.expiry_soon': 'یاد دہانیاں › جلد ختم ہونے والی میعادیں',
  'notification_variable.reminders.review_soon': 'یاد دہانیاں › قریب آتے جائزے',
  'notification_variable.report_schedule.fields': 'شیڈول › وہ فیلڈ جو وہ نہیں دیکھ سکتے',
  'notification_variable.report_schedule.name': 'شیڈول › نام',
  'notification_variable.report_schedule.skipped_count': 'شیڈول › چھوڑے گئے لوگ',
  'notification_variable.requester.name': 'درخواست گزار › نام',
  'notification_variable.rule.area': 'اصول › ریکارڈ کی قسم',
  'notification_variable.rule.failures': 'اصول › ناکامیاں',
  'notification_variable.rule.name': 'اصول',
  'notification_variable.rule.window_minutes': 'اصول › منٹ کے اندر',
  'notification_variable.saved_view.field': 'محفوظ منظر › وہ فیلڈ جس پر فلٹر ہے',
  'notification_variable.saved_view.name': 'محفوظ منظر › نام',
  'notification_variable.security.device': 'سائن اِن › براؤزر اور آلہ',
  'notification_variable.security.opens_at': 'قفل › دوبارہ کوشش کا جلد از جلد وقت',
  'notification_variable.security.place': 'سائن اِن › تقریبی مقام',
  'notification_variable.security.when': 'سائن اِن › وقت',
  'notification_variable.service_account.name': 'سروس اکاؤنٹ › نام',
  'notification_variable.service_request.answers': 'درخواست › جوابات',
  'notification_variable.sign_in_secret.expires': 'سنگل سائن آن › ختم ہونے کی تاریخ',
  'notification_variable.sign_in_secret.item': 'سنگل سائن آن › کیا ختم ہو رہا ہے',
  'notification_variable.sign_in_secret.left': 'سنگل سائن آن › باقی وقت',
  'notification_variable.sign_in_secret.provider': 'سنگل سائن آن › نام',
  'notification_variable.site.name': 'مقام',
  'notification_variable.sla.target': 'ایس ایل اے › ہدف',
  'notification_variable.software_licence.days_left': 'لائسنس › باقی دن',
  'notification_variable.software_licence.expires_on': 'لائسنس › اختتام',
  'notification_variable.stock.minimum': 'اسٹاک › کم از کم',
  'notification_variable.stock.quantity': 'اسٹاک › مقدار',
  'notification_variable.support_grant.engineer': 'وینڈر سپورٹ › انجینئر',
  'notification_variable.task.due_at': 'کام کا مقررہ وقت',
  'notification_variable.task.starts_at': 'کام کا طے شدہ آغاز',
  'notification_variable.task.title': 'کام کا عنوان',
  'notification_variable.unavailable.person': 'غیر تفویض › فرد',
  'notification_variable.unavailable.reason': 'غیر تفویض › وجہ',
  'notification_variable.vendor_document.days_left': 'دستاویز › باقی دن',
  'notification_variable.vendor_document.expires_on': 'دستاویز › میعاد ختم ہونے کی تاریخ',
  'notification_variable.vendor_document.reference': 'دستاویز › حوالہ',
  'notification_variable.vendor_document.type': 'دستاویز › قسم',
  'notification_variable.verified_domain.domain': 'ڈومین › نام',
  'notification_variable.wait.kind': 'ورک فلو › کس کا انتظار ہے',
  'notification_variable.warranty.ends_on': 'وارنٹی › ختم ہونے کی تاریخ',
  'notification_variable.window.start': 'وقت کا آغاز',
  'notifications.banner.no_mail_one':
    '{{count}} ای میل انتظار میں ہے کیونکہ باہر جانے والی میل سیٹ نہیں ہے۔ ایپ میں اطلاعات جاری ہیں؛ میل چلنے پر ای میل بھیج دی جائے گی۔',
  'notifications.banner.no_mail_other':
    '{{count}} ای میلز انتظار میں ہیں کیونکہ باہر جانے والی میل سیٹ نہیں ہے۔ ایپ میں اطلاعات جاری ہیں؛ میل چلنے پر ای میلز بھیج دی جائیں گی۔',
  'notifications.banner.sending_one': 'انتظار میں موجود {{count}} ای میل اب بھیجی جا رہی ہے۔',
  'notifications.banner.sending_other': 'انتظار میں موجود {{count}} ای میلز اب بھیجی جا رہی ہیں۔',
  'notifications.banner.title': 'ای میل اطلاعات انتظار میں ہیں',
  'notifications.do_not_disturb': 'پریشان نہ کریں',
  'notifications.empty': 'ابھی کوئی اطلاع نہیں۔',
  'notifications.more': 'پرانی دکھائیں',
  'notifications.open_one': 'اطلاعات، {{count}} نہ پڑھی ہوئی',
  'notifications.open_other': 'اطلاعات، {{count}} نہ پڑھی ہوئی',
  'notifications.read_all': 'سب کو پڑھا ہوا نشان زد کریں',
  'notifications.title': 'اطلاعات',
};

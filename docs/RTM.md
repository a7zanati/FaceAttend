# مصفوفة تتبع المتطلبات (RTM) — v1.2

الأولوية: M = إلزامي، S = مهم، C = اختياري. الحالة: ✔ منفذ ومختبر آليًا، ◐ منفذ ويحتاج اختبار ميداني.

| المتطلب | الأولوية | التنفيذ | الاختبار | الحالة |
|---|---|---|---|---|
| FR-01..02 تسجيل/تعديل الأشخاص والمجموعات | M | core/persons.py, ui/pages/persons.py | smoke UI | ✔ |
| FR-03..04 التقاط 3–5 صور + فحص الجودة | M | core/enroll.py, biometrics.quality | test_vision | ◐ |
| FR-05 كشف التكرار عند التسجيل | M | persons.check_duplicate | test_core | ✔ |
| FR-06 استيراد Excel/CSV مع الصور | S | persons.import_file | docs/sample_import.csv | ◐ |
| FR-07 موافقة صريحة/قُصّر/بديل يدوي | M | persons.save | test_core consent | ✔ |
| FR-08..11 التعرف 1:N + هامش + تصويت | M | biometrics, pipeline | test_core margin, test_vision real face | ◐ |
| FR-12..17 قواعد الحضور (تأخير، تكرار، أقل بقاء، انصراف، مجموعة) | M | core/attendance.py | test_core attendance | ✔ |
| FR-18..20 الجلسات والجداول وإغلاقها | M | attendance.materialize/auto_close_due | test_core | ✔ |
| FR-21..26 التقارير والتصدير PDF/Excel/CSV والتعديل اليدوي بسبب | M | core/reports.py, ui/pages/reports.py | test_core reports | ✔ |
| FR-27..32 الإعدادات | M | ui/pages/settings.py | smoke UI | ✔ |
| SEC-01 كشف الحيوية السلبي | M | core/pad.py | test_vision spoof F1/F2 | ◐ |
| SEC-02 كشف الشاشات | S | pad.device_border / moire_score | — | ◐ |
| SEC-03 تحدٍّ نشط | M | pipeline challenge | — | ◐ |
| SEC-04 تماسك 3D | S | pad.planar_residual | test_vision | ◐ |
| SEC-05 قرار متعدد الإطارات | M | pipeline voting | test_vision | ✔ |
| SEC-06 كاميرات وهمية/حقن | M | core/pad.py (CameraGuard, FeedGuard) | test_vision | ✔ |
| SEC-07..08 تسجيل الأحداث والتصعيد والقفل | M | core/security.py | test_core escalation | ✔ |
| SEC-09 تشفير القوالب AES-256-GCM | M | core/crypto.py | test_core crypto | ✔ |
| SEC-10 سلامة النماذج والإعدادات | M | integrity.py, settings_store.py | test_core | ✔ |
| SEC-11 سجل تدقيق مقاوم للعبث | M | core/audit.py | test_core audit tamper | ✔ |
| SEC-12 الاحتفاظ والحذف | M | purge_* | test_core retention | ✔ |
| LC-01..07 الترخيص | M | licensing.py, license_generator.py | test_core license | ✔ |
| NFR الأداء والدقة | M | — | tools/evaluate.py على بيانات حقيقية | ◐ |
| NFR النسخ الاحتياطي والاستعادة على جهاز جديد | M | backup.py | test_core backup | ✔ |

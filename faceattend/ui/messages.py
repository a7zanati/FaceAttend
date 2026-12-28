from ..i18n import T

ERRORS = {
    "invalid": ("اسم المستخدم أو كلمة المرور غير صحيحة", "Invalid username or password"),
    "locked": ("الحساب مقفل مؤقتًا بعد محاولات فاشلة متكررة (15 دقيقة)", "Account temporarily locked (15 minutes)"),
    "inactive": ("الحساب معطّل", "Account disabled"),
    "contains_username": ("كلمة المرور لا يجب أن تحتوي اسم المستخدم", "Password must not contain the username"),
    "too_simple": ("كلمة المرور يجب أن تجمع حروفًا وأرقامًا/رموزًا", "Password must mix letters and digits/symbols"),
    "last_admin": ("لا يمكن تعطيل أو تغيير دور آخر مدير للنظام", "Cannot disable/demote the last administrator"),
    "empty_username": ("اسم المستخدم مطلوب", "Username required"),
    "name_code_required": ("الاسم والرقم التعريفي مطلوبان", "Name and ID are required"),
    "consent_required": ("يجب تسجيل موافقة الشخص على معالجة بيانات وجهه (قانون 151 لسنة 2020) أو اختيار التسجيل اليدوي",
                         "Consent is required (Law 151/2020) or choose manual (no biometrics)"),
    "guardian_required": ("الشخص قاصر: يجب إدخال اسم ولي الأمر الموافق", "Minor: guardian consent required"),
    "code_exists": ("الرقم التعريفي مستخدم لشخص آخر", "ID already used by another person"),
    "invalid_signature": ("ملف الترخيص غير موقّع أو معدَّل", "License file is not signed or was modified"),
    "hwid_mismatch": ("الترخيص صادر لجهاز آخر", "License was issued for another machine"),
    "wrong_password": ("كلمة مرور الاستعادة غير صحيحة", "Wrong recovery password"),
    "not_a_backup": ("الملف ليس نسخة احتياطية صالحة", "Not a valid backup file"),
    "no_backup_password": ("حدد كلمة مرور الاستعادة للنسخ الاحتياطي أولًا", "Set a backup recovery password first"),
    "reason_required": ("السبب مطلوب", "Reason is required"),
}


def err_text(e) -> str:
    s = str(e)
    if s.startswith("min_length:"):
        n = s.split(":")[1]
        return T(f"كلمة المرور يجب ألا تقل عن {n} أحرف", f"Password must be at least {n} characters")
    ar, en = ERRORS.get(s, (s, s))
    return T(ar, en)


BYPASS_MSG = ("تم اكتشاف محاولة تخطٍّ للنظام (انتحال وجه بصورة أو شاشة أو فيديو). لم يُسجَّل حضور، وتم تسجيل المحاولة وإبلاغ المسؤول.",
              "System bypass attempt detected (face spoofing with a photo, screen or video). No attendance was recorded; the attempt was logged and reported.")

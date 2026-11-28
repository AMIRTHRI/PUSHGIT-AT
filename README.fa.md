# PUSHGIT-AT

**اتوماسیون هوشمند پوش، بیلد و ریلیز گیت‌هاب — همه در یک منوی رنگی ترمینال.**

برنامه‌نویس : AMIR TAHERI · کانال تلگرام : OrcaNet_Ir

یک پوشه یا فایل ZIP را روی گیت‌هاب پوش کنید، اپلیکیشن اندروید را روی GitHub Actions (با هر نسخه یا
flavor) بیلد کنید، APK را در Release منتشر کنید، ریپازیتوری‌ها را مدیریت کنید و بگذارید **Doctor**
داخلی مشکلات را تشخیص بدهد و رفع کند.

## ویژگی‌ها

- **پوش هوشمند** — پوشه یا ZIP (پیدا کردن خودکار ZIPها در Download، اکسترکت امن، حذف پوشه ریشه اضافه،
  پشتیبانی از ZIP رمزدار). اگر ریپازیتوری وجود نداشته باشد ساخته می‌شود.
- **پیشرفت زنده** — پروگرس‌بار واقعی از خروجی `git push`، لاگ رنگی با زمان و ذخیره در فایل.
- **بررسی قبل از پوش** — تشخیص نوع پروژه، ساخت `.gitignore`، مدیریت فایل‌های بزرگ (ignore یا Git LFS)،
  اسکن توکن و keystore، و اصلاح خودکار دسترسی اجرایی `gradlew` (ZIPهای گوشی آن را از دست می‌دهند).
- **عیب‌یابی خودکار** — رد شدن push، تاریخچه‌های نامرتبط، توکن نامعتبر، نبود scope به نام `workflow`،
  فایل بالای ۱۰۰ مگابایت، `index.lock`، اتصال ناپایدار، push protection و موارد دیگر.
- **ساخت workflow اندروید** — حالت debug / release / both، flavor، ماژول، امضای خودکار APK از طریق
  Secrets، انتشار Release و بیلد با تگ.
- **پایپ‌لاین بیلد** — اجرای چند نسخه همزمان، مشاهده زنده، دانلود خروجی‌ها و انتشار Release. اگر بیلد
  شکست بخورد، لاگ‌ها دانلود و تحلیل می‌شوند.
- **مدیریت ریپازیتوری** — ساخت، ویرایش، حذف، شاخه‌ها، محافظت، Release، اجراها و Secrets.
- **پشتیبانی از پروکسی**؛ تنظیمات با دسترسی `0600` ذخیره می‌شود و توکن هرگز در `.git/config` نوشته نمی‌شود.

## نصب

```bash
pip install -r requirements.txt     # اختیاری: pip install pynacl  (برای Secrets)
python pushgit_at.py
```

ترموکس (اندروید):

```bash
pkg install python git
termux-setup-storage                # دسترسی به پوشه Download
pip install -r requirements.txt
python pushgit_at.py
```

بار اول: **Settings ← GitHub Access Token**. توکن classic را از
https://github.com/settings/tokens بسازید و scopeهای **repo** و **workflow** را فعال کنید
(**delete_repo** فقط برای حذف ریپازیتوری).

## استفاده

منوی تعاملی: `python pushgit_at.py`

حالت غیرتعاملی (برای اسکریپت‌ها و سایر برنامه‌نویس‌ها):

```bash
python pushgit_at.py --push ./my-project --repo my-project --private -m "first commit" -y
python pushgit_at.py --zip ~/storage/downloads/app.zip --repo MyApp -y
python pushgit_at.py --doctor ./my-project
python pushgit_at.py --bootstrap            # ساخت کل پوشه پروژه
```

## روند معمول برای پروژه اندروید

۱. **[2] Push a ZIP** — اکسترکت، بررسی، ساخت ریپو و پوش.
۲. **[13] Build → Watch → Release** — انتخاب نسخه‌ها (debug/release و flavor)، مشاهده بیلد،
   دانلود APK و انتشار در Release.
۳. برای APK امضاشده: یک‌بار **[17] Actions secrets ← keystore** را اجرا کنید.

## لایسنس

MIT — فایل `LICENSE` را ببینید.

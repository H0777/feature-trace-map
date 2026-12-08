<div dir="rtl" lang="ar">

# خارطة تتبّع الميزات

[English](README.md) · [مثال الحجز](examples/booking/) · [ملفات الشعار](docs/brand/)

<picture>
  <source media="(max-width: 640px)" srcset="docs/brand/trace-f-cover-compact.svg">
  <img src="docs/brand/trace-f-cover.svg" alt="شعار خطّ التتبّع وبجانبه استدعاء من مثال الحجز: دالة تأكيد الحجز تستدعي دالة الإشعار.">
</picture>

**إذا غيّرنا `src/notices.py`، شنو نراجع؟** في مثال الحجز تظهر ثلاث ميزات، وكل وحدة لسبب مختلف:

- **ابدأ بإرسال الإشعار (`notice-delivery`).** [سجلّ الميزة](examples/booking/FEATURES.md) يذكر الملف المتغيّر بالاسم.
- **بعدها راجع تأكيد الحجز (`confirm-booking`).** دالة [<code dir="ltr">confirm_booking()</code>](examples/booking/src/booking.py#L3-L4) تستدعي <code dir="ltr">send_notice()</code> الموجودة في هذا الملف.
- **خلِّ التذكير (`reminder-plan`) منفصل.** ارتباطه بالحجز موجود في خارطة المنتج فقط. هو ضمن الخطة، مو دالة ثانية تستدعي الإشعار.

## جرّب الخارطة وحدها

تحفظ **Living Feature Map** قرارات المنتج والروابط بين الميزات وتاريخ تعديلها في ملف Markdown واحد. أضف **Feature Atlas** فقط إذا تريد تتبّع هذه السجلات داخل الكود. لتجربة الخارطة وحدها يكفي Python 3.9 أو أحدث، من دون حزم إضافية. شغّل المثال من جذر هذا المستودع:

<div dir="ltr">

```sh
python3 examples/demo.py
```

</div>

في قسم `incoming` راح تشوف `visit-reminder` تحت <code dir="ltr">@BOOKING</code> وتحت <code dir="ltr">@NOTICES</code>: سواء بدأت من الحجز أو الإشعارات، تلقى التذكير المخطّط له. يطبع المثال الخارطة مع الرسم وسجل التعديلات من مشروع مؤقت، وما يغيّر ملفات مشروعك. تقدر بعدها [تستخدم الخارطة في مشروعك](#استخدم-الخارطة-في-مشروعك)، أو تشغّل اختبارات الخارطة نفسها بالأمر <code dir="ltr">python3 scripts/test_map.py</code>.

## تتبّع الميزة إلى الكود، أو ابدأ من الملف

أداة **Feature Atlas** اختيارية. اتبع [خطوات الإعداد](feature-atlas/references/usage-ar.md) على جهاز Mac بمعالج Apple Silicon. تحتاج نسخة CPython 3.14 الاعتيادية مع GIL، وليس `3.14t`. بعد الإعداد شغّل هذه الأوامر من جذر هذا المستودع:

<div dir="ltr">

```sh
ATLAS=./feature-atlas/bin/feature-atlas
DEMO=examples/booking

"$ATLAS" trace --root "$DEMO" --feature confirm-booking --scope src \
  --bindings feature-atlas-symbols.json
"$ATLAS" impact --root "$DEMO" --file src/notices.py --scope src
```

</div>

يحصر <code dir="ltr">--scope src</code> فحص الكود بمجلد `src` داخل مثال الحجز. تقرأ الأداة هذه الملفات من دون ما تشغّلها.

- يأخذ `trace` معرّف الميزة `confirm-booking` ويتبع سجلّها إلى `src/booking.py`. يحدّد [ملف الربط](examples/booking/feature-atlas-symbols.json) الدالة <code dir="ltr">confirm_booking()</code> في السطر 3. من دون هذا الربط، يدلّك السجل على الملف، مو على دالة بعينها.
- يبدأ `impact` من الملف المتغيّر. في [هذه الحقول الأربعة من ناتج الأمر](docs/booking-impact.json)، يظهر إرسال الإشعار في `direct_features` لأن سجلّه يذكر الملف، وتأكيد الحجز في `one_hop_features` بسبب الاستدعاء، والتذكير في `product_dependents` لأنه مرتبط بالحجز في الخطة فقط. قيمة `acceptance_proven` هي `false`: [دالة الإشعار في المثال](examples/booking/src/notices.py) ترجع `True` وما ترسل أي إشعار.

### اقرأ التقرير محلياً

يطبع `trace` و`impact` النتيجة بصيغة JSON على المخرج القياسي (`stdout`). الخيار <code dir="ltr">--format html</code> يطبع صفحة HTML بلا سكربتات على المخرج نفسه، ولا ينشئ ملفاً تلقائياً. لعرض **أثر ملف الإشعار**، شغّل هذا الأمر في نفس نافذة الطرفية:

<div dir="ltr">

```sh
"$ATLAS" impact --root "$DEMO" --file src/notices.py --scope src --format html
```

</div>

أضف <code dir="ltr">&gt; impact.html</code> فقط إذا تقصد إنشاء الملف أو استبدال محتواه. الصورة أدناه لتقرير **تتبّع ميزة تأكيد الحجز**، مو لتقرير أثر الملف. حتى تشوف نفس التقرير، أضف <code dir="ltr">--format html</code> إلى أمر `trace` أعلاه.

![تقرير تتبّع تأكيد الحجز: الملف src/booking.py، ورابط إلى إرسال الإشعار، ورابط وارد من التذكير المخطّط له](docs/report-preview.png)

### أسئلة ثانية وقت المراجعة

- **شنو تغيّر في هذا الفرع؟** يقارن <code dir="ltr">impact --diff BASE..HEAD</code> بين نسختين محفوظتين محلياً في Git، ويبحث عن أثر الملفات المتغيّرة في رسم الكود **الحالي**. حدّد جذر مستودع Git ونطاق مصدر يطابق `HEAD`. الرسم ما يسترجع استدعاءات ملف محذوف من نسخة أقدم.
- **عندي تقرير اختبارات، شلون أستخدمه؟** يستورد <code dir="ltr">--test-results</code> تقريراً يطابق نسخة المشروع ونطاق الفحص. حتى لو كانت النتيجة `passed`، فهذا ما ورد في التقرير؛ Atlas ما شغّل الاختبار ولا تحقّق منه.
- **ما عندي خارطة بعد.** يقدر `index` يفهرس ملفات الكود اللي تحدّدها من دون خارطة. أمّا `search` و`trace` من دون <code dir="ltr">--scope</code> فيقرآن الخارطة فقط.

اختَر ملفات أو مجلدات المصدر المسموح لك بفحصها فقط. إذا ما ظهر استدعاء، فهذا ما ينفي احتمال التأثّر. تغيير ملف واحد يعيد فهرسة النطاق كله. تشغيل Atlas على أجهزة Mac بمعالج Intel أو على Linux وWindows غير متحقّق منه، و[قالب CI اليدوي](feature-atlas/ci/manual-validation.yml) غير مفعّل. في [دليل Atlas](feature-atlas/references/usage-ar.md) تفاصيل حدود الفحص وربط الميزة بدالة محدّدة ورسوم Mermaid.

## استخدم الخارطة في مشروعك

من جذر مستودع الأدوات، احفظ مسار برنامج الخارطة قبل ما تنتقل إلى مشروعك:

<div dir="ltr">

```sh
MAP_TOOL="$(pwd -P)/scripts/map.py"
```

</div>

بنفس نافذة الطرفية، انتقل إلى **جذر المشروع الذي يملك الخارطة**. اختَر معرّفاً ثابتاً للمشروع ومساراً واحداً للخارطة. مثلاً، إذا كان المعرّف `demo` والمسار `docs/feature-map.md`:

<div dir="ltr">

```sh
python3 "$MAP_TOOL" read --project demo --map docs/feature-map.md
```

</div>

الأمر `read` ما ينشئ ملفاً. إذا كانت الخارطة مهيّأة، يفحصها `check` ويعرض رقم المراجعة وسجلات الميزات والروابط الواردة (`incoming`). شوف أيضاً [دليل بدء خارطة مشروع](references/start-ar.md).

<details>
<summary>للمخوّل بالكتابة فقط: تهيئة الخارطة وتسجيل قرار</summary>

أنشئ المجلد الذي سيحتوي الخارطة أولاً إذا ما كان موجوداً. راجع ناتج `read` واضبط `TOKEN` على قيمة `token` نفسها، مو على رقم المراجعة. في أداة الخارطة وحدها، اضبط `TOKEN=missing` **فقط إذا أظهر `read` أن الملف غير موجود**. إذا عندك ملف Markdown موجود، يضيف `init` القسم الخاص بالخارطة ويحافظ على النص والرسوم الأصلية عند استعمال رمز النسخة التي قرأتها.

<div dir="ltr">

```sh
python3 "$MAP_TOOL" init --project demo --map docs/feature-map.md --expect "$TOKEN"
python3 "$MAP_TOOL" read --project demo --map docs/feature-map.md
```

</div>

خذ قيمة `token` من القراءة الجديدة وحدّث `TOKEN` قبل الكتابة التالية. المثال يسجّل ملاحظات إصدار مخطّطاً لها تخص المشروع كله (<code dir="ltr">@project</code>). إذا كان القرار يخص ميزة بعينها، اربطه بمعرّف ميزة موجودة أو بعقدة معرّفة في الرسم الأصلي.

<div dir="ltr">

```sh
python3 "$MAP_TOOL" apply --project demo --map docs/feature-map.md --expect "$TOKEN" <<'JSON'
{"id":"release-notes","title":"ملاحظات إصدار المشروع","links":["@project"],"status":"planned"}
JSON
python3 "$MAP_TOOL" check --project demo --map docs/feature-map.md
```

</div>

يستبدل `apply` سجلّ الميزة كاملاً، فاحتفظ بالروابط التي تريد بقاءها. إذا كان السجل مطابقاً، ما تضاف مراجعة جديدة. حالة `source` تتطلّب مسار `source` نسبياً لملف موجود. هذا يسجّل الملف الذي فحصته، مو إثبات أن الميزة تعمل. لا تسجّل أسراراً أو بيانات شخصية لأن القيم القديمة تبقى في التاريخ.

</details>

يستخدم Atlas صيغة Markdown نفسها، لكن **رموز الكتابة مختلفة**. تحتاج أوامر `init` و`apply` و`sync` إلى <code dir="ltr">--writer-approved --expect TOKEN</code> مع رمز حديث من `read` في Atlas لنفس نسخة المشروع ومعرّفه ومسار الخارطة. لا تمرّر رمز أداة الخارطة ولا `missing`، حتى لو الخارطة جديدة.

احفظ الخارطة في Git مع التغيير الذي تصفه. خلّوا شخصاً واحداً مسؤولاً عن الكتابة، واقرؤوا الخارطة من جديد إذا صار تعارض. القفل ينسّق الكتابة على نظام ملفات واحد، مو بين جهازين. إذا اختلفت نسختان، احتفظوا بالاثنتين وقارنوا السجلات قبل إعادة تطبيق التغيير. لا تمسحوا قفل كاتب آخر ولا تعدّلوا التاريخ الذي ولّدته الأداة.

الأدوات ما تراقب الملفات بالخلفية، وما ترفع تغييرات أو تنشر تطبيقات. الأمثلة تجريبية، وماكو ترخيص مفتوح المصدر منفصل في هذا المستودع.

</div>

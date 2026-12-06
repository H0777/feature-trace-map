# Feature Atlas: من الميزة إلى الكود وبالعكس

[English](../README.md) · [مثال الحجز](../../examples/booking/) · [دليل الخارطة](../../README.ar.md)

إذا سؤالك «شنو قررنا؟»، ملف Markdown هو المرجع. إذا سؤالك «وين الكود المرتبط بهذا القرار؟» أو «شنو ممكن يتأثر إذا غيّرنا ملفاً؟»، استخدم `trace` أو `impact`. الأداة تقرأ المصدر المحدد وما تشغّله. لا الرسم ولا وجود دالة بالملف يغنيان عن اختبار السلوك.

## التثبيت

تحليل المصدر في هذه النسخة مخصص لـ **macOS على Apple Silicon مع CPython 3.14**. خارطة الميزات الأصلية تبقى متاحة بـPython 3.9+ ومن دون هذه الحزم. من جذر نسخة موثوقة من هذا المستودع، وليس من التطبيق المراد فحصه:

```sh
python3.14 -m venv feature-atlas/venv
feature-atlas/venv/bin/python -Im pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: --no-deps --require-hashes -r feature-atlas/requirements-macos-arm64.lock
ATLAS="$(pwd -P)/feature-atlas/bin/feature-atlas"
DEMO="$(pwd -P)/examples/booking"
```

التنزيل يحتاج إنترنت مرة واحدة؛ التحليل نفسه محلي. استخدم بناء Python الاعتيادي (GIL)، وليس `3.14t`. الحزم مخصّصة للجزء البنيوي فقط، وليست تثبيت كل وظائف Graphify. لذلك قد يُظهر `pip check` تبعيات غير مثبّتة لحزمة Graphify الكاملة؛ للتحقق من Atlas شغّل اختبارات المستودع. احتفظ بالمستودع كاملاً: Atlas يستخدم `scripts/map.py` الأصلي برابط نسبي. إذا نقلت المستودع، أعد إنشاء البيئة الافتراضية.

## جرّب مثال الحجز بلا كتابة

```sh
"$ATLAS" check --root "$DEMO"
"$ATLAS" search --root "$DEMO" --query 'تأكيد' --scope src
"$ATLAS" trace --root "$DEMO" --feature confirm-booking --scope src --mermaid
"$ATLAS" impact --root "$DEMO" --file src/notices.py --scope src
"$ATLAS" trace --root "$DEMO" --feature confirm-booking --scope src --bindings feature-atlas-symbols.json --format html
```

`check` يعرض المشروع `atlas-demo` والمراجعة `3`. في `trace` تشوف `confirm_booking()` في `src/booking.py:3` تستدعي `send_notice()` في `src/notices.py:1`. أما `impact` فيجاوب بثلاث طبقات:

| النتيجة | ليش ظهرت؟ |
| --- | --- |
| `notice-delivery` مباشرة | سجل الميزة يسمّي `src/notices.py`. |
| `confirm-booking` على بُعد علاقة كود | دالة الحجز تستدعي دالة الإشعار. |
| `reminder-plan` تابعة بالمنتج فقط | مقترح مرتبط بالحجز؛ ما عنده دليل تنفيذ. |

ماكو إشعار حقيقي ينرسل في المثال. يبقى `acceptance_proven: false`. الرسم الاختياري يرجع داخل `result.mermaid` في JSON، وما ينكتب ملف داخل المشروع.

## تغييرات Git والرموز الدقيقة

في **نسخة Git مأذونة جذرها هو `--root` نفسه**، استعمل `impact --root DIR --scope src --diff BASE..HEAD`. يقرأ فرق commitين محليين، وما يجيب شيئاً من الشبكة ولا ينفذ المصدر. يقارن بايتات ملفات النطاق المحدد مع شجرة `HEAD` ببصمة محلية، من دون `git status` أو مرشحات Git؛ أي اختلاف يُرفض. لا تغيّر الملفات أثناء الاستعلام لأن التحقق المتكرر ما يخلّي العملية ذرّية. الملفات خارج النطاق تُعدّ فقط وما تنعرض أسماؤها؛ تابع `excluded_changed_path_count` و`omitted_file_count`. عند حذف ملف أو إعادة تسميته، الرسم الحالي ما يحتوي تاريخ علاقاته القديمة، وقد ترفض الخارطة الأصلية قراءة سجلٍ يشير لملف محذوف. الأثر هنا احتمال لا إثبات تشغيل.

الربط الأدق اختياري وبملف JSON منفصل عن الخارطة؛ [مثال الرموز](../../examples/booking/feature-atlas-symbols.json) يحدد `feature` و`file` و`label` و`kind` و`line`. مرّره بـ`--bindings feature-atlas-symbols.json` إلى `trace` أو `impact` مع `--scope`. إذا ما طابق الرمز بدقة، تظهر `symbol_not_found_in_scope` ولا تتحول النتيجة بصمت إلى كل رموز الملف. للاستعلام العكسي: `impact --root "$DEMO" --file src/booking.py --symbol 'confirm_booking()' --line 3 --scope src --bindings feature-atlas-symbols.json`. تغيير ملف كامل لا يثبت أي دالة منه تغير سلوكها.

## دليل الاختبار والتقرير

`--test-results relative/report.json` خيار صريح لـ`trace` و`impact` فقط مع `--scope`. ملف التقرير JSON محلي واحد محدود؛ يأخذ `version: 1` و`scope_fingerprint` و`checkout_id` المطابقين لنتيجة `index` الحديثة على نفس النسخة والنطاق، وقائمة `runs` كل عنصر فيها `feature`, `test`, `status` (`passed` أو `failed` أو `skipped`), `file`. الأداة **ما تشغّل الاختبارات ولا تتحقق من صدق التقرير**؛ حتى إذا مكتوب `passed` يبقى `acceptance_proven: false`. نتائج `impact --diff` تحسب الملفات المتغيرة المختارة كلها حتى لو `--limit` أخفى بعض صفوف العرض. `--limit` يختصر عرض الأثر، **لكن `test_evidence.features` يعرض كل نتائج التقرير ذات الصلة (حدّ التقرير 500 نتيجة)** حتى ما ينخفي فشل؛ والمرشح غير المربوط برمز يبقى احتمالًا، مو ربطًا دقيقًا. النتائج الصفرية والـskipped تظهر مستقلة ولا تعني نجاح كل الاختبارات. لا تضع بيانات حساسة بأسماء الاختبارات أو تشارك التقرير من دون مراجعة.

JSON هو إخراج stdout الافتراضي؛ `--format html` لـ`trace` و`impact` يعرض HTML محليًا مع ترميز النصوص ومنع السكربتات، ولا يكتب ملفًا تلقائياً. [قالب CI الاختياري](../ci/manual-validation.yml) غير مفعل، ولا يُنسخ إلى `.github/workflows/` إلا بقرار المالك، ويختبر fixtures اصطناعية فقط على منصة macOS المحددة.

## على مشروعك

- حدّد **جذر نسخة فعلية بلا روابط رمزية** بـ`--root`، ثم اختر ملفات أو مجلدات الكود المأذونة بـ`--scope` (قابل للتكرار). لا تفهرس مجلد المستخدم أو بيانات العملاء أو الرفع أو النسخ الاحتياطية. استخدم مشغّل الأداة الموثوق، مو برنامجاً يقدمه المشروع المفحوص.
- `index` يشتغل من دون إنشاء خارطة. للاستعلام عن خارطة موجودة، مرّر `--project ID --map relative/file.md`. أو اتفق مع الفريق على ملف `feature-atlas.json` في جذر المشروع، مثلاً `{"version":1,"project":"demo","map":"FEATURES.md"}`. `search` و`trace` بلا `--scope` لا يفحصان الكود؛ هذا مو دليل على عدم وجوده.
- `--limit` يحدد عدد نتائج الأثر المعروضة؛ لا يقتطع `test_evidence.features` المستوردة كما هو موضح أعلاه. الكاش المحلي في `~/.cache/feature-atlas/v1/` يعيد استخدام الفهرس إذا لم تتغيّر مدخلاته. البرامج التي تعمل بنفس حساب الجهاز تتشارك صلاحيات ذلك الحساب. قد تبقى نسخة مصدر مؤقتة خاصة بعد انقطاع العملية حتى أول استعلام لنفس المشروع والنطاق.
- `graph.rebuild_strategy` يوضح `verified_cache_reuse` أو `full_scope`. **الفهرسة التفاضلية للملفات ما اننفذت بعد**؛ تغيير ملف واحد يعيد استخراج النطاق كله للمحافظة على علاقات الملفات. الاختبار الاصطناعي يقارن الناتج بإعادة بناء مستقلة، وليس ادعاء تسريع. Linux وWindows غير متحققين بهالإصدار، فلا نعلن دعمهم.
- يدعم التحليل Python وJavaScript/TypeScript وGo وRust وSwift وKotlin. تحليل Dart بنيوي بالتعابير النمطية، مو Dart AST. احتفظ بتحذيرات المحلل سواء بُني الفهرس الآن أو أُعيد استعماله. الحد 64 نطاقاً و1,000 ملف، و1 MiB للملف و16 MiB للمجموع؛ إذا تجاوزتها اختر نطاقاً أصغر.

## للكاتب المخوّل فقط

قبل `init` أو `apply` أو `sync`، اقرأ الـMarkdown ونتيجة `read` لنفس المشروع والنسخة ومسار الخارطة. استعمل قيمة `token` الجديدة مع `--writer-approved --expect TOKEN`. هذا الخيار يقرّ بأن عندك صلاحية مسبقة، ما يمنحها. لا تستخدم `missing` أو `map_digest` أو رمز أداة الخريطة الأصلية بدل رمز Atlas.

`apply` يحفظ سجل المنتج فقط. `sync` يأخذ سجلاً كاملاً على stdin؛ حافظ على الروابط المطلوبة. إذا حالته `source`، مرّر نطاقاً يتضمن ملف الدليل. إذا ظهر `scope_changed_after_write`، فالخارطة انحفظت وتحققت الأداة منها لكن دليل الكود لم يتأكد بعدها: تأكد من المجلد وأعد `trace`، **لا تكرر الكتابة**. لا تستخدم `apply` لتجاوز فشل التحليل ولا تمسح قفل كاتب آخر. افحص المراجعة النهائية بـ`check`.

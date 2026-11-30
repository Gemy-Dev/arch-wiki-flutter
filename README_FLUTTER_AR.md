# arch-wiki — نسخة Flutter

النسخة دي معدّلة من arch-wiki عشان تشتغل مع مشاريع Flutter، أيًّا كان الـ state management
(BLoC / Cubit، Riverpod، Provider، GetX، MobX، Stacked، أو setState عادي)، وأيًّا كان الباك إند
(Supabase أو Firebase أو REST API).

## بتعمل إيه؟

بتقرا كود المشروع، ومن غير ما تشغّله، بتطلع 3 ملفات في `docs/architecture/`:

| الملف | لمين | فيه إيه |
|---|---|---|
| `ARCHITECTURE.md` | الـ AI (Claude / Cursor / Antigravity) | ملخص المشروع كله في صفحة: الـ stack، الـ features، الشاشات، الـ state، الـ repositories، الجداول والصلاحيات |
| `architecture.json` | الأدوات | كل التفاصيل، ومع كل حاجة اسم الملف ورقم السطر |
| `architecture.html` | إنت والعميل | صفحة تفاعلية تفتحها في المتصفح |

الصفحة التفاعلية فيها:
- **Overview**: أرقام المشروع، والـ stack، ورسمة بتوضح كل feature بتكلم أنهي جداول أو collections.
- **Features**: لكل feature رسمة من الشاشة للـ state للـ repository للباك إند، وزرار "Copy AI review prompt" تديه للـ AI يراجع الـ feature دي.
- **Screens & navigation**: كل الشاشات والـ routes، ورسمة بتوضح كل شاشة بتودّي على أنهي شاشة.
- **State management**: كل Bloc / Cubit / Notifier / Provider / Controller، والـ events أو الـ methods بتاعته، وأنهي شاشات بتستخدمه.
- **Data layer**: الـ repositories والـ services والـ models، وجدول "مين بيكلم الباك إند". لو شاشة بتكلم Supabase مباشرة من غير repository، هتلاقيها متعلّمة.
- **Backend**:
  - Supabase: الجداول والأعمدة، والـ RLS شغال ولا لأ، والـ policies، والـ RPC، والـ triggers، والـ buckets، والـ Edge Functions.
  - Firebase: الـ collections، والـ rules، والـ Cloud Functions.
- **Security review**: مراجعة أمان أوتوماتيك (تحت تفاصيلها).

## مراجعة الأمان بتمسك إيه

- مفتاح `service_role` بتاع Supabase أو مفتاح Stripe السري جوه التطبيق.
- جدول الـ RLS بتاعه مقفول (أي حد معاه الـ anon key يقرا ويكتب فيه).
- policy شرطها `true`، يعني مفتوحة للكل.
- function معمولة `SECURITY DEFINER`، يعني بتتخطى الـ RLS.
- Edge Function مش بتتأكد مين اللي بيكلمها.
- bucket عام.
- Firestore rules مفتوحة، أو لسه على test mode، أو collection بتستخدمها في الكود ومالهاش rule.
- جدول بتستخدمه في الكود ومش موجود في الـ migrations (يعني اتعمل من الداشبورد ومش متسجّل).

## التسطيب

محتاج Python 3.9 أو أحدث، وDart SDK (اختياري لكنه مطلوب لتفعيل AST بدل fallback الـ Regex)، وNode.js لو هتستخدم الـ installer.

**الطريقة الأولى (أوتوماتيك):** من جوه فولدر الـ repo ده:
```bash
node bin/install.js
```
ده بيركّب الـ skill في Claude Code وفي Antigravity.

**الطريقة التانية (يدوي) لـ Claude Code:**
```bash
mkdir -p ~/.claude/skills/arch-wiki/templates
cp SKILL.md ~/.claude/skills/arch-wiki/
cp templates/*.py ~/.claude/skills/arch-wiki/templates/
cp -R templates/dart_ast_analyzer ~/.claude/skills/arch-wiki/templates/
```

## الاستخدام

افتح مشروع Flutter في Claude Code وقوله:
> Run the arch-wiki skill on this project

أو شغّلها بنفسك من غير AI:
```bash
mkdir -p docs/architecture
cp ~/.claude/skills/arch-wiki/templates/{build_html,flutter_scan,flutter_html}.py docs/architecture/
python docs/architecture/build_html.py --sync
```
وبعدها افتح `docs/architecture/architecture.html` في المتصفح.

كل ما تضيف شاشة أو feature أو جدول، شغّل نفس الأمر تاني يحدّث الخريطة.

**نصيحة:** حط السطر ده في `CLAUDE.md` بتاع المشروع:
```
Before changing code, read docs/architecture/ARCHITECTURE.md. After adding a screen, state holder, repository, route, table/collection or rule, run: python docs/architecture/build_html.py --sync
```
كده أي جلسة جديدة مع الـ AI هتبدأ وهي فاهمة المشروع من ملف واحد.

## حاجات لازم تعرفها

- ملفات Dart بتتقرأ باستخدام Dart Analyzer AST لما يكون Dart SDK متاح؛ استخراج الـ classes والـ enums والـ imports والـ navigation والـ DI/Providers بيعتمد على AST. لو Dart SDK أو analyzer dependencies مش متاحين، الأداة بتستخدم Regex fallback وبتوضح ده في `meta.dartParser`. باقي الملفات زي SQL وملفات الـ manifests ليها parsers مناسبة لطبيعتها. اعتبر النتائج خريطة، مش حكم نهائي.
- بتتعرف على الشاشات من الاسم (`Screen` / `Page` / `View`) أو من `@RoutePage` أو لو الـ widget فيها `Scaffold`.
- لو المشروع فيه local packages (`path:` في الـ pubspec)، بتتقري هي كمان، وكل package بتظهر كـ feature لوحدها.
- علشان تشوف جداول Supabase والـ RLS، لازم الـ migrations تكون موجودة في `supabase/migrations`. لو عامل الجداول من الداشبورد، شغّل `supabase db pull` الأول.
- علشان تشوف Firestore rules، لازم `firestore.rules` يكون موجود في المشروع (`firebase init firestore`).
- لو عندك monorepo فيه باك إند Node.js وتطبيق Flutter، الـ Flutter mode بيشتغل أوتوماتيك. ولو عايز الـ scanner بتاع الباك إند الأصلي، ضيف `--backend`.

## الاختبارات

```bash
python -m pytest tests
```
فيه 3 مشاريع تجريبية في `tests/fixtures/`:
- Supabase + BLoC + go_router
- Firebase + Riverpod + auto_route
- GetX + REST

والأداة اتجربت كمان على أمثلة حقيقية: أمثلة bloc الرسمية، وأمثلة riverpod، ومثال Supabase الرسمي، وتطبيق immich (622 ملف Dart في ثانية ونص تقريبًا).

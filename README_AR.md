# arch-wiki 🏛️ — الدليل بالعربي

> أداة بتقرا كود مشروعك وتطلّع منه **خريطة معمارية** (Architecture) جاهزة: صفحة HTML تفتحها في المتصفح، وملف `ARCHITECTURE.md` يقراه الـ AI. من غير ما تكتب التوثيق بإيدك، ومن غير ما الـ AI يلف على مئات الملفات كل مرة.

النسخة دي معدّلة من مشروع [arch-wiki](https://github.com/ahmedemad3/arch-wiki) الأصلي (اللي كان للـ backend بس) وبقت بتشتغل مع **Flutter** بأي state management وأي backend.

---

## الفكرة بسيطة

تخيّل إن كل ما تفتح مشروع جديد (أو مشروع قديم نسيته)، بتقعد ساعة تفهم: فين الشاشات؟ مين بيكلم الداتابيز؟ الجداول إيه؟ الـ RLS مقفول ولا لأ؟

والـ AI نفس الموضوع. كل جلسة جديدة بيضيّع وقت وفلوس (tokens) في قراية ملفات عشان يفهم المشروع.

الأداة دي بتعمل الفهم ده **مرة واحدة**، وتكتبه في ملفات صغيرة ومنظمة:

```
كود المشروع  ──►  الأداة بتقراه  ──►  3 ملفات في docs/architecture/
```

| الملف | لمين | فيه إيه |
|---|---|---|
| `ARCHITECTURE.md` | الـ AI | ملخص المشروع كله في صفحة واحدة |
| `architecture.json` | الأدوات والـ AI | كل التفاصيل، ومع كل حاجة اسم الملف ورقم السطر |
| `architecture.html` | إنت والعميل | صفحة تفاعلية فيها رسومات وجداول |

الـ AI بيقرا `ARCHITECTURE.md` بس، وبيروح للملف المظبوط على طول بدل ما يدوّر.

---

## بتشتغل مع إيه؟

**Flutter** (بيتعرّف عليه لوحده من `pubspec.yaml`):

| الجزء | المدعوم |
|---|---|
| State management | BLoC / Cubit، Riverpod (العادي وبالـ `@riverpod` generator)، Provider / ChangeNotifier، GetX، MobX، Stacked، ValueNotifier، وsetState عادي |
| Backend | Supabase، Firebase، أو REST API (dio / http / retrofit) |
| Routing | go_router (حتى لو متداخل)، auto_route، GetX، `routes` map، `onGenerateRoute` |
| Architecture | Clean Architecture (features / data / domain / presentation)، أو أي تقسيم تاني |

**Backend تقليدي** (زي النسخة الأصلية): Express وNestJS وFastAPI وDjango وLaravel وSpring وGo. لو المشروع Flutter، الأداة بتشتغل في وضع Flutter أوتوماتيك. ولو عايز وضع الـ backend الأصلي ضيف `--backend`.

---

## الصفحة التفاعلية فيها إيه؟

- **Overview**: أرقام المشروع (كام شاشة، كام state، كام جدول...)، والـ stack، ورسمة بتوضح كل feature بتكلم أنهي جداول.
- **Features**: لكل feature رسمة من الشاشة للـ state للـ repository للباك إند. وفيها زرار **Copy AI review prompt** بينسخ لك prompt جاهز تديه للـ AI يراجع الـ feature دي.
- **Screens & navigation**: كل الشاشات والـ routes، ورسمة بتوضح كل شاشة بتودّي على أنهي شاشة.
- **State management**: كل Bloc / Cubit / Notifier / Provider / Controller، والـ events أو الـ methods بتاعته، وأنهي شاشات بتستخدمه.
- **Data layer**: الـ repositories والـ use cases والـ models. وفيها جدول "مين بيكلم الباك إند". لو شاشة بتكلم Supabase مباشرة من غير repository، هتلاقيها متعلّمة (دي مخالفة للـ Clean Architecture).
- **Backend**:
  - Supabase: الجداول والأعمدة، والـ RLS شغال ولا لأ، والـ policies، والـ RPC، والـ triggers، والـ buckets، والـ Edge Functions.
  - Firebase: الـ collections، والـ rules، والـ Cloud Functions.
- **Security review**: مراجعة أمان أوتوماتيك (تحت تفاصيلها).
- **Packages**: الـ packages اللي في `pubspec.yaml` مقسّمة حسب وظيفتها.
- **AI context**: نفس محتوى `ARCHITECTURE.md` عشان تنسخه.

---

## مراجعة الأمان بتمسك إيه؟

دي أكتر حاجة هتفيدك قبل ما تسلّم لعميل:

- مفتاح `service_role` بتاع Supabase، أو أي مفتاح سري (زي Stripe)، جوه كود التطبيق.
- جدول الـ RLS بتاعه مقفول، يعني أي حد معاه الـ anon key يقرا ويكتب فيه.
- policy شرطها `true`، يعني مفتوحة للكل.
- function معمولة `SECURITY DEFINER`، يعني بتتخطى الـ RLS.
- Edge Function مش بتتأكد مين اللي بيكلمها.
- bucket عام.
- Firestore rules مفتوحة، أو لسه على test mode، أو collection بتستخدمها في الكود ومالهاش rule.
- جدول بتستخدمه في الكود ومش موجود في الـ migrations (يعني اتعمل من الداشبورد ومش متسجّل).

---

## التسطيب

**المطلوب:** Python 3.9 أو أحدث، و Node.js لو هتستخدم الـ installer.

**الطريقة الأولى (أوتوماتيك):** فك الـ zip، وشغّل من جوه الفولدر:

```bash
node bin/install.js
```

ده بيركّب الـ skill في Claude Code وفي Antigravity.

**الطريقة التانية (يدوي) لـ Claude Code:**

```bash
mkdir -p ~/.claude/skills/arch-wiki/templates
cp SKILL.md ~/.claude/skills/arch-wiki/
cp templates/*.py ~/.claude/skills/arch-wiki/templates/
```

**لو بتستخدم Cursor:** انسخ `SKILL.md` في `.cursor/rules/arch-wiki.md` جوه المشروع.
**لو بتستخدم أي أداة تانية:** اديها ملف `SKILL.md` وقولها تتبعه.

---

## الاستخدام

### مع الـ AI (الأسهل)

افتح مشروع Flutter في Claude Code وقوله:

> Run the arch-wiki skill on this project

وبعد أي تعديل (شاشة جديدة، feature، جدول):

> Run arch-wiki to sync the architecture docs

### من غير AI (بنفسك)

```bash
mkdir -p docs/architecture
cp ~/.claude/skills/arch-wiki/templates/{build_html,flutter_scan,flutter_html}.py docs/architecture/
python docs/architecture/build_html.py --sync
```

وافتح `docs/architecture/architecture.html` في المتصفح.

### أوامر مفيدة

```bash
python docs/architecture/build_html.py --sync      # يحدّث الخريطة (وضع Flutter أوتوماتيك)
python docs/architecture/build_html.py --flutter   # يجبره على وضع Flutter (مفيد في monorepo)
python docs/architecture/build_html.py --backend   # يجبره على وضع الـ backend الأصلي
```

### نصيحة مهمة

حط السطرين دول في `CLAUDE.md` بتاع المشروع:

```
Before changing code, read docs/architecture/ARCHITECTURE.md.
After adding a screen, state holder, repository, route, table/collection or rule, run: python docs/architecture/build_html.py --sync
```

كده أي جلسة جديدة مع الـ AI هتبدأ وهي فاهمة المشروع من ملف واحد، من غير ما تشرح له.

---

## مثال على الاستفادة (Clean Architecture + BLoC + Supabase)

لو مشروعك بالشكل ده:

```
lib/features/orders/
  data/        ← repositories + models (بيكلموا Supabase)
  domain/      ← entities + use cases
  presentation/← screens + bloc
```

الأداة هتطلّع لك feature اسمها `orders` ورسمتها:

```
OrdersScreen  ──►  OrdersBloc  ──►  OrdersRepository  ──►  جدول orders (RLS: شغال، 3 policies)
```

ولو في شاشة بتنده على `Supabase.instance.client.from('orders')` مباشرة بدل الـ repository، هتتعلّم في صفحة Data layer.

---

## حاجات لازم تعرفها

- الأداة بتقرا الكود بالـ regex، مش بتشغّل الـ Dart analyzer. يعني دقيقة جدًا في الحالات العادية، لكن ممكن تفوّت حاجة مكتوبة بطريقة غريبة. **اعتبرها خريطة مش حكم نهائي.**
- بتتعرف على الشاشات من الاسم (`Screen` / `Page` / `View`)، أو من `@RoutePage`، أو لو الـ widget فيها `Scaffold`.
- لو المشروع فيه local packages (`path:` في الـ pubspec)، بتتقري هي كمان، وكل package بتظهر كـ feature لوحدها.
- **Supabase:** علشان تشوف الجداول والـ RLS لازم الـ migrations تكون في `supabase/migrations`. لو الجداول معمولة من الداشبورد، شغّل الأول: `supabase db pull`.
- **Firebase:** علشان تشوف الـ rules لازم `firestore.rules` يكون في المشروع (`firebase init firestore`).
- الـ Cloud Functions بتتقري لو في `functions/` (Node/TypeScript أو Python).

---

## الاختبارات

```bash
python -m pytest tests
```

النتيجة: 41 اختبار ناجح (37 للنسخة الأصلية، و4 لوضع Flutter). فيه 3 مشاريع تجريبية في `tests/fixtures/`:

- Supabase + BLoC + go_router
- Firebase + Riverpod + auto_route
- GetX + REST (dio)

والأداة اتجربت كمان على مشاريع حقيقية: أمثلة bloc الرسمية، وأمثلة riverpod، ومثال Supabase الرسمي، وتطبيق immich (622 ملف Dart في ثانية ونص تقريبًا).

---

## هيكل الملفات

```
arch-wiki/
├── SKILL.md                 ← تعليمات الـ AI
├── README.md                ← الدليل بالإنجليزي
├── README_AR.md             ← الدليل ده
├── bin/install.js           ← الـ installer
├── templates/
│   ├── build_html.py        ← نقطة التشغيل (بيختار الوضع تلقائي)
│   ├── flutter_scan.py      ← قارئ كود Flutter
│   └── flutter_html.py      ← بيطلّع الصفحة والـ Markdown والـ JSON
└── tests/                   ← الاختبارات والمشاريع التجريبية
```

---

## الترخيص والمصدر

الأداة الأصلية من تأليف Ahmed Emad، وده fork بيضيف وضع Flutter فوقها. الترخيص هو نفس ترخيص المشروع الأصلي.

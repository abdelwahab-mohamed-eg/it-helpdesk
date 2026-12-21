# IT Helpdesk & Asset Manager

نظام دعم فني صغير تستضيفه بنفسك: الموظفون يفتحون تذاكر، والفنيون يعالجونها بمواعيد
SLA، وكل جهاز في المكتب مسجّل كعهدة على موظف. مبني بـ Flask و SQLite، بواجهة عربية
من اليمين للشمال، ومن غير أي خدمة خارجية: يشتغل على سيرفر 2 جيجا، والنسخة الاحتياطية
ملف واحد.

A small self-hosted IT helpdesk and asset manager: tickets with SLA deadlines,
assets assigned to employees, an Arabic right-to-left interface, Flask + SQLite,
no external services. Arabic first below, [English section](#english) after it.

![لوحة المتابعة](static/screenshots/dashboard.png)

## بالعربي

### إيه اللي بيعمله

- **تذاكر** — موضوع ووصف وتصنيف وأولوية وحالة (جديدة ← جاري التنفيذ ← بانتظار ←
  تم الحل ← مغلقة)، الفني المسؤول والموظف اللي بلّغ، وكل تذكرة فيها تعليقات.
- **صفحة طلب من غير تسجيل دخول** (`/request`) — الموظف يكتب اسمه وقسمه والمشكلة،
  والتذكرة تدخل الطابور. تعمل على الشبكة الداخلية حتى لو الإنترنت مقطوع، وفيها
  اختصار لسطح المكتب في `deploy/shortcut/`.
- **متابعة SLA** — وقت الاستحقاق بيتحدد من الأولوية وقت الإنشاء (عاجل 4 ساعات،
  عالي 8، متوسط 24، منخفض 72)، والمتأخر بيظهر في القايمة وبيتحسب في لوحة المتابعة.
- **الأجهزة والعهد** — لابتوبات وطابعات وأجهزة شبكة وشاشات وتليفونات: النوع
  والسيريال والموقع والحالة وتاريخ الشراء، والموظف المسؤول عن الجهاز. إضافة وتعديل
  وحذف وبحث وفلترة.
- **الهاردات** — صفحة لكل هاردات الأجهزة: كام هارد، وكام SSD وكام HDD، والسعة
  الإجمالية والمتاح، وصف لكل هارد بالجهاز والموظف والموديل والأقسام اللي جواه.
- **تصدير السجل** — زرار Excel بكل الحقول (وفيه صفحة لكل الهاردات)، وزرار تاني
  يفتح نفس السجل تقرير A4 للطباعة أو الحفظ PDF، والاتنين بيحترموا الفلاتر.
- **سجل الصيانة** — لكل جهاز سجل بكل اللي اتعمل فيه: التاريخ ونوع الشغل (إصلاح،
  استبدال قطعة، تركيب، فحص)، والوصف والقطعة والتكلفة بالجنيه ومين عمل الشغل، ولو
  فيه تذكرة مفتوحة للجهاز تقدر تربطها بالسطر. فوق السجل عدد السطور وإجمالي التكلفة،
  وفي هيدر الجهاز آخر تاريخ صيانة والإجمالي.
- **حركة الأجهزة** — كل جهاز بيسجل رحلته: التاريخ، من فين وفين، ليه (نقل بين
  الفروع، إرسال للصيانة، رجع للفرع، أخرى)، ومين سجلها. الحركة بتحدّث مكان الجهاز
  وحائزه لوحده.
- **استلام العهدة** — لما الموظف يرجّع الجهاز: التاريخ، مين رجّعه، المكان اللي رجع
  فيه، وحالته (سليم / به عيب / تالف). الجهاز بيتشال من العهدة، حالته تبقى في المخزن،
  مكانه يتحدّث، ويتسجل سطر حركة وسطر في سجل النشاط. وللأدمن **تراجع** يرجّع كل حاجة
  زي ما كانت قبل الاستلام.
- **الملف الشخصي** — الاسم والمسمى والتليفون والصورة وكلمة المرور لكل مستخدم،
  والصورة بتظهر في القائمة وفي سجل النشاط وعلى التذاكر.
- **المستخدمون** — للأدمن: إضافة فني، تعديل بياناته، تعيين كلمة مرور، وإيقاف حساب
  من غير ما يتشال تاريخه.
- **سجل النشاط** — للأدمن: مين عدّل إيه وامتى، على الأجهزة والموظفين والتذاكر
  والعهد والصيانة والحركة، بالحقول اللي اتغيرت. بيتفلتر بالتاريخ والشخص والنوع.
- **بحث سريع** — خانة بحث في الهيدر في كل الصفحات: كود جهاز أو سيريال أو اسم
  موظف أو رقم تذكرة، والنتايج بتيجي مجموعة بالنوع، وتتنقل بالكيبورد بس.
- **الموظفون** — بيانات كل موظف والأجهزة والتذاكر بتاعته، واستيراد قايمة الموظفين
  كاملة من Excel أو CSV، بمعاينة قبل أي حفظ.
- **بحث الموظف** — أي مكان تختار فيه موظف بقى خانة بحث بالاسم أو القسم، وتشتغل
  بالكيبورد.
- **لوحة متابعة** — فوق خالص أرقام سريعة: تذاكر مفتوحة، متأخرة عن SLA، أجهزة في
  الصيانة، وعهد لسه متسلّمتش. وتحتها التذاكر حسب الحالة والأولوية، الأجهزة حسب
  الحالة، شغل كل فني، المتأخر عن SLA، وآخر التحديثات.
- **تنبيه تذكرة جديدة** — أول ما موظف يفتح تذكرة من صفحة الطلبات، بيظهر رقم أحمر
  جنب «التذاكر» في القائمة، ولو ظبطت بوت تيليجرام بيوصلك تنبيه على موبايلك كمان.
- **صلاحيتين** — `admin` لإدارة الأجهزة والموظفين، و`technician` للتذاكر.

### المتطلبات

- Python 3.10 أو أحدث، أو Docker. سيرفر 2 جيجا رام و20 جيجا مساحة كفاية.
- متصفح حديث. مفيش إنترنت مطلوب ومفيش قاعدة بيانات خارجية.

### التشغيل السريع ببيانات تجريبية

```bash
pip install -r requirements.txt
python seed.py
python app.py          # http://127.0.0.1:5000
```

حسابات التجربة: `admin` / `admin123`، `technician` / `tech123`،
`technician2` / `tech123`.

بيانات التجربة كلها مولّدة ووهمية: 70 موظف و60 جهاز و40 تذكرة، والأسماء والأقسام
والمدن والإيميلات كلها خيالية.

### التشغيل الحقيقي بـ Docker

```bash
sudo apt install -y docker.io docker-compose-plugin
cd /opt/it-helpdesk
docker compose up -d --build
docker compose logs helpdesk | grep -A2 "Admin account"
```

- قاعدة البيانات في `./data/helpdesk.db` على السيرفر، والنسخ الاحتياطية في
  `./backups`.
- أول تشغيل بيعمل قاعدة فاضية (من غير بيانات تجريبية) وبيطبع باسورد الأدمن مرة
  واحدة في اللوج.
- التحديث: تسحب الملفات الجديدة وتعمل `docker compose up -d --build` تاني.

بدون Docker: `deploy/linux/install.sh` مع ملف systemd و cron في نفس المجلد،
والتفاصيل في `deploy/linux/README.md`. على ويندوز سيرفر:
`powershell -ExecutionPolicy Bypass -File .\deploy\windows\install.ps1`.

### أول دخول

1. خد باسورد الأدمن من اللوج أول مرة، ودخل باسم `admin`.
2. غيّره: `python manage_users.py --reset-password admin`
3. أضف الفنيين: `python manage_users.py --add <user> --role technician --name "<الاسم>"`
4. الصفحة اللي توزعها على الموظفين: `http://<عنوان-السيرفر>:8080/request`

دليل المسؤول بالعربي كامل في [`docs/admin-guide-ar.md`](docs/admin-guide-ar.md).

### وكيل تسجيل الأجهزة (ويندوز)

`deploy/agent/IT-Asset-Report.bat` ملف واحد بيتحط على أي جهاز ويندوز: دبل كليك
بيبعت بيانات الجهاز للسيرفر ويسجّله كعهدة أو يحدّث بياناته، من غير تثبيت ومن غير
صلاحيات أدمن ومن غير إنترنت.

1. هات التوكن من السيرفر:
   `docker exec it-helpdesk python manage_agent_token.py --show`
2. افتح الملف بـ Notepad، وحط التوكن في سطر `set "ASSET_TOKEN="`، واحفظ.
3. غيّر سطر `set "ASSET_SERVER=http://YOUR-SERVER:8080"` لعنوان سيرفرك.
4. شغّله بالدبل كليك، أو وزّعه على الأجهزة بـ GPO ببارامتر `/quiet`.

الملف بييجي بعنوان سيرفر مبدئي (`YOUR-SERVER`) وتوكن فاضي، لازم تظبطهم قبل
التوزيع. الدليل المصور: [`deploy/agent/asset-report-guide-ar.pdf`](deploy/agent/asset-report-guide-ar.pdf).

### اللوجو والاسم على التقارير

إقرار العهدة وتقرير الأجهزة وتقرير الهاردات بيطلعوا بلوجو الشركة واسم المسؤول،
وبيتظبطوا من صفحة **إعدادات التقارير** (للأدمن بس) في القائمة الجانبية:

- ارفع اللوجو (PNG أو JPG أو GIF أو WebP أو SVG، وأقصى حجم 512 كيلوبايت).
  الأبعاد بتتحفظ زي ما هي، فالصورة مش بتتمط.
- اكتب الاسم اللي يطلع في آخر التقرير («أعدّه: …») وسطر اختياري تحته.
- في الصفحة معاينة لشكل الهيدر قبل الحفظ، وزرار لشيل اللوجو.

اللوجو والاسم بيتخزنوا على السيرفر بس: الاسم في قاعدة البيانات، والصورة في مجلد
`branding` جنب قاعدة البيانات. مش جزء من كود المشروع ومش بيتنقل مع أي نسخة منه،
فأي حد بينزّل المشروع من GitHub بيطلّع التقارير بالشكل الافتراضي من غير لوجو ولا اسم.
وقت النسخ الاحتياطي، خد بالك إن مجلد `branding` لازم يروح مع قاعدة البيانات.

### تنبيه التذاكر الجديدة

في القائمة الجانبية **الإشعارات** (للأدمن بس). التنبيه بيتبعت على تيليجرام،
ومحتاج حاجتين بس:

1. **توكن البوت** — من <span class="mono">@BotFather</span> في تيليجرام: `/newbot`،
   وهياخد منك اسم، وبعدها بيبعتلك التوكن.
2. **معرّف المحادثة (chat id)** — ابعت للبوت أي رسالة، وبعدها افتح
   `api.telegram.org/bot<TOKEN>/getUpdates` وهتلاقي `chat.id`.
3. علّم على «شغّل التنبيهات» واضغط حفظ، وبعدها «أرسل رسالة تجريبية» للتأكد.

الرسالة فيها رقم التذكرة وموضوعها، واسم الموظف وقسمه، والجهاز، ووقت الاستحقاق.
لو البيانات مش مظبوطة أو النت مقطوع عن السيرفر، مفيش حاجة بتتعطل: التذكرة بتتسجل
عادي والتنبيه بيتبعت لما تظبطه. البيانات بتتخزن في قاعدة البيانات على سيرفرك،
والتوكن مش بيظهر تاني بعد الحفظ.

السيرفر لازم يقدر يخرج على `api.telegram.org` بورت 443 عشان التنبيه يشتغل؛
باقي النظام مش محتاج إنترنت.

### سجل الصيانة

من صفحة الجهاز، قسم **سجل الصيانة**:

- **أضف سطر:** التاريخ (النهاردة افتراضيًا)، نوع الشغل، عملت إيه، القطعة اللي اتغيرت
  (اختياري)، التكلفة بالجنيه (اختياري، والصفر مقبول)، ومين عمل الشغل (اسمك افتراضيًا).
  لو فيه تذكرة مفتوحة للجهاز هتلاقيها في القائمة تربطها بالسطر.
- **السجل:** الأحدث فوق، وكل سطر فيه النوع والتاريخ والتكلفة والقطعة ومين عمل الشغل،
  ولو مربوط بتذكرة بيبقى رقمها لينك.
- **التعديل والحذف للأدمن بس**، زي باقي بيانات الجهاز.
- **الأرقام:** عدد السطور وإجمالي التكلفة فوق السجل، وآخر تاريخ صيانة والإجمالي في
  هيدر صفحة الجهاز.
- السجل مش بيطلع في تقرير الأجهزة ولا في ملف الإكسل: مكانه صفحة الجهاز.

### حركة الأجهزة

تحت سجل الصيانة، قسم **حركة الأجهزة**:

- **سجّل حركة:** التاريخ (النهاردة افتراضيًا)، السبب، «من» (بيتكتب لوحده من حالة
  الجهاز الحالية وتقدر تعدله)، «إلى فرع» و«إلى موظف» وملاحظة اختيارية.
- الحركة بتحدّث **مكان الجهاز وحائزه** في نفس اللحظة. لو اخترت موظف من غير فرع،
  بيتسجل على فرع الموظف. ولو الجهاز راح ورشة أو مخزن، اختار «بدون حائز».
- السجل بيوري الأحدث فوق، وكل سطر فيه السبب والتاريخ ومن ← إلى والملاحظة ومين سجلها.
- **التعديل والحذف للأدمن بس.** تعديل آخر حركة بيصحح بيانات الجهاز كمان، والسطور
  القديمة بتتعدل في السجل بس.

### استلام العهدة

تحت حركة الأجهزة، قسم **استلام العهدة** (وزرار فوق في صفحة الجهاز بينقلك عليه):

- **تاريخ الاستلام** (النهاردة افتراضيًا)، **مين رجّع الجهاز** (صاحب العهدة مختار
  عليه، أو اكتب اسم حد مش في القائمة)، **الجهاز رجع فين** (المخزن الرئيسي افتراضيًا)،
  **حالة الجهاز** (سليم / به عيب / تالف)، وملاحظة اختيارية.
- بعد التأكيد: الجهاز بيتشال من العهدة، حالته تبقى **في المخزن**، مكانه يتحدّث للمكان
  اللي رجع فيه، ويتسجل سطر حركة **رجع للفرع** وسطر في **سجل النشاط**.
- فوق صفحة الجهاز شريط أخضر بيقول إن العهدة اتستلمت، وامتى، ومن مين، والجهاز فين.
- **تراجع** (أدمن بس) بيرجع حالة الجهاز ومكانه وحائزه وتاريخ التسليم زي ما كانوا قبل
  الاستلام، وبيعلّم سطر الحركة «ملغية»، ويسجل مين تراجع. السطور مابتتمسحش.
- التراجع على **آخر استلام** بس، والاستلام اللي اتلغى بيفضل في السجل معلّم «اتلغى»
  بمين وامتى.
- تسجيل الاستلام متاح لأي حد داخل بحسابه (زي حركة الأجهزة والصيانة)؛ التراجع للأدمن بس.
- الزرار والقسم بيظهروا للجهاز اللي في عهدة حد بس. الجهاز اللي في المخزن مفيش حاجة
  تتستلم منه.
- بيانات الجهاز التانية (السيريال، تاريخ الشراء، الملاحظات، المواصفات) مابتتغيرش.

### سجل النشاط

صفحة للأدمن بس، من القائمة الجانبية:

- كل إضافة أو تعديل أو حذف على جهاز أو موظف أو تذكرة أو عهدة أو استلام عهدة أو سطر
  صيانة أو حركة بيتسجل لوحده: الوقت، مين عملها، العملية، نوع السجل، واسم السجل أو
  كوده، والحقول اللي اتغيرت (أسماء الحقول بس، مش القيم القديمة والجديدة).
- الأنواع اللي تفلتر بيها: مستخدم، جهاز، موظف، تذكرة، عهدة، **استلام عهدة**، صيانة،
  حركة. والعمليات: إضافة، تعديل، حذف، و**تراجع**، اللي بيتكتب لما أدمن يلغي استلام عهدة.
- الفلترة بالتاريخ من/إلى، وبالشخص، وبالنوع.
- السطر بيفضل موجود حتى لو السجل نفسه اتحذف، لأن الاسم محفوظ في السطر.
- الصفحة للقراءة بس: مفيش تعديل ولا حذف منها.
- التكلفة: سطر واحد بيتكتب مع نفس التغيير، مفيش أي حسابات على الصفحات العادية.

### البحث السريع

في هيدر كل صفحة، خانة **بحث سريع**:

- اكتب كود جهاز أو سيريال أو اسم جهاز، أو اسم موظف أو قسمه أو رقمه الوظيفي، أو رقم
  تذكرة (HD-1041) أو جزء من موضوعها.
- النتايج بتظهر تحت الخانة على طول، مجموعة: أجهزة، موظفون، تذاكر. دوس على أي نتيجة
  تفتحها.
- **بالكيبورد بس:** اكتب، وبعدين ↓ و↑ للتنقل، Enter للفتح، Esc للقفل.
- البحث بيفهم العربي زي ما بتكتبه: «احمد» بتلاقي «أحمد»، و«صيانه» بتلاقي «صيانة».
- مفيش إعادة تحميل للصفحة، والبحث مش بيبطّئ الصفحات: بيشتغل لما تكتب بس.

### الملف الشخصي والمستخدمون

من بلوك الحساب تحت في القائمة الجانبية بتفتح **الملف الشخصي**:

- **بياناتي:** الاسم، المسمى الوظيفي، والتليفون. الاسم والمسمى بيظهروا في القائمة
  الجانبية (السطر الأول الاسم، والتاني المسمى أو الدور) وفي سجل النشاط.
- **صورتي:** ارفع صورة PNG أو JPG أو GIF أو WebP لحد ٢ ميجابايت، أو شيلها. الصورة
  بتتخزن على السيرفر جنب قاعدة البيانات، مش في الكود، وبتظهر في القائمة الجانبية
  وفي سجل النشاط وجنب اسم الفني على التذكرة.
- **كلمة المرور:** الحالية والجديدة وتأكيدها، ٨ حروف على الأقل، والقيم مش بتتسجل
  في أي لوج.

و**المستخدمون** (للأدمن): تضيف فني، تعدّل اسمه ومسماه وتليفونه ودوره، تعيّن له كلمة
مرور، وتوقف حسابه. الحساب الموقوف مش بيدخل، لكن تذاكره وسطور سجل النشاط بتاعته
بتفضل زي ما هي. مش ممكن توقف حسابك انت، ولا توقف أو تنزّل آخر مدير نظام.

### النسخ الاحتياطي والاسترجاع

- **نسخة كل يوم الساعة ٢:٣٠ صباحًا** بمؤقت systemd، وبتلحق نفسها لو الجهاز كان
  مقفول. اللي بيتعمل: نسخة متسقة من قاعدة البيانات + مجلد البيانات (لوجو التقارير
  وصور المستخدمين) في أرشيف واحد بتاريخ في `backups/`، وبيتحفظ آخر ١٤ أرشيف.
- **الأرشيف بيتكتب باسم مؤقت الأول** ويتغيّر اسمه بعد ما يتأكد إنه سليم، فمستحيل
  يفضل أرشيف ناقص. كل حاجة بتتسجل في `backups/backup.log`، وأي فشل بيرجع بكود خطأ.
- **فحص نسخة من غير أي خطر:** `bash scripts/restore.sh --verify <archive>` بيفك
  الأرشيف في مجلد مؤقت، ويتأكد إن قاعدة البيانات سليمة (`integrity_check`) ويكتب
  عدد السطور في كل جدول، وما بيلمسش البيانات الحية.
- **الاسترجاع الحقيقي:** `sudo bash scripts/restore.sh <archive>` بيسأل للتأكيد،
  بياخد نسخة أمان من الوضع الحالي الأول، بيوقف الحاوية، بيرجع قاعدة البيانات ومجلد
  البيانات، وبيشغل الحاوية تاني.

### نسخة خارج السيرفر (Google Drive)

بعد النسخة المحلية، `scripts/upload-drive.sh` بياخد أحدث أرشيف ويرفعه على Google
Drive في مجلد `it-helpdesk-backups`، وبيخلي آخر ١٤ نسخة على الدرايف برضه. لو
الأرشيف موجود بالفعل مش بيترفع تاني، ولو rclone أو الريموت مش متظبط بيكتب في اللوج
ويكمل من غير خطأ، فالنسخة المحلية عمرها ما تفشل بسبب الدرايف.

- التثبيت: `sudo apt install -y rclone`
- الربط مرة واحدة بحساب Google: `sudo rclone config create gdrive drive config_is_local=false`
  (التفاصيل والخطوات الكاملة تحت في نسخة الـ README الإنجليزي، ومحتاجة متصفح على جهازك).
- التجربة: `sudo bash scripts/upload-drive.sh`
- المؤقت اليومي بيشغّل الرفع بعد النسخة في نفس المهمة، مش مؤقت تاني.

### الصور

| تسجيل الدخول | التذاكر |
| --- | --- |
| ![Login](static/screenshots/login.png) | ![Tickets](static/screenshots/tickets.png) |

| تفاصيل تذكرة | الأجهزة والعهد |
| --- | --- |
| ![Ticket](static/screenshots/ticket-detail.png) | ![Assets](static/screenshots/assets.png) |

| صفحة الطلب بدون دخول | تأكيد الطلب |
| --- | --- |
| ![Request](static/screenshots/request.png) | ![Done](static/screenshots/request-done.png) |

### الاختبارات

```bash
pip install -r requirements-dev.txt
pytest -q
```

### الرخصة

MIT — راجع [LICENSE](LICENSE).

---

## English

A small, self-hosted helpdesk for an IT department. Employees report problems as
tickets, technicians work them against an SLA, and every laptop, printer and
switch in the office is tracked as an asset that can be assigned to a person.

Flask + SQLite, an Arabic-first right-to-left interface, and no external
services: it runs on a 2 GB VM and backs up as a single file.


### What it does

- **Tickets** — subject, description, category, priority, status
  (new → in progress → waiting → resolved → closed), assigned technician and the
  employee who reported the problem. Every ticket has a comment thread.
- **Public request page** — `/request` needs no account: an employee types a
  name, a department and the problem, and the ticket lands in the queue as
  `new`. It lives on the LAN, so it works with the internet down; a Windows
  shortcut for the employees' desktops is in `deploy/shortcut/`.
- **SLA tracking** — the due time is derived from the priority when the ticket is
  created (urgent 4h, high 8h, medium 24h, low 72h). Open tickets past their due
  time are flagged in the list and counted on the dashboard.
- **Assets (الأجهزة والعهد)** — computers, printers, network devices, monitors and
  phones with type, serial number, location, status, purchase date, notes, and
  the employee they are assigned to. Add, edit, delete, search and filter.
- **Disks (الهاردات)** — a page for the whole fleet's storage: how many disks,
  how many SSD and how many HDD, total capacity and total free, then one row per
  physical disk with its device, holder, model, media type, capacity and the
  partitions inside it. Filterable by device type, employee and media type.
- **Register export** — one button on the device list writes an Excel file with
  every field the app holds (one row per device, plus a sheet of disk volumes),
  and another opens the same register as an A4 landscape report for printing or
  saving as PDF. Both follow the filters on the list. The workbook carries a
  third sheet, كل الهاردات, with one row per physical disk in the fleet, and the
  disks page has its own printable report.
- **Employees** — name, department, job title, email, phone, staff number and
  branch, plus a page per person showing the assets they hold and the tickets
  they opened. A whole staff list can be imported from an Excel or CSV file:
  download the template, fill it, upload it, and check the preview before
  anything is written.
- **Dashboard** — open tickets by status and by priority, assets by status,
  tickets per technician, tickets breaching their SLA, and the latest activity.
- **Two roles** — `admin` manages assets and employees; `technician` works
  tickets. Both can create tickets and comment.
- **Searchable employee picker** — everywhere a person is chosen (assigning a
  device, the device form, a ticket's requester, the disks filter) the dropdown
  is replaced by a box you type in, matching the name and the department. It is
  a small vanilla script that leaves the select in place, so the form, its
  validation and the no-JavaScript page behave as before.
- **Arabic-first UI** — right-to-left layout with English technical labels
  (SLA, Asset Tag, Serial). Layout adapts down to a phone.

### Screenshots

| Login | Tickets |
| --- | --- |
| ![Login](static/screenshots/login.png) | ![Ticket list](static/screenshots/tickets.png) |

| Ticket detail | Assets |
| --- | --- |
| ![Ticket detail](static/screenshots/ticket-detail.png) | ![Assets](static/screenshots/assets.png) |

![Dashboard on a phone](static/screenshots/dashboard-mobile.png)

| Public request page (no login) | Ticket created from it |
| --- | --- |
| ![Request page](static/screenshots/request.png) | ![Confirmation](static/screenshots/request-done.png) |

### Quick start (demo)

Three commands, no configuration. This loads the demo dataset (70 employees,
60 assets, 40 tickets) so you can click around:

```bash
pip install -r requirements.txt
python seed.py
python app.py          # http://127.0.0.1:5000
```

Demo accounts:

| Username | Password | Role |
| --- | --- | --- |
| `admin` | `admin123` | admin |
| `technician` | `tech123` | technician |
| `technician2` | `tech123` | technician |

For a real deployment the database starts **empty** (no demo data) — see below.

### Deploy it for real

#### Linux with Docker Compose (recommended)

On a small Ubuntu VM (2 vCPU, 2 GB RAM, 20 GB disk is plenty):

```bash
sudo apt install -y docker.io docker-compose-plugin
cd /opt/it-helpdesk                 # the project copied to the VM
docker compose up -d --build
docker compose logs helpdesk | grep -A2 "Admin account"
```

- Database: `./data/helpdesk.db` on the host; backups: `./backups`.
- `restart: unless-stopped` brings the app back after a reboot.
- First boot creates an empty database and prints the admin password once.
- Upgrade: copy the new files, `docker compose up -d --build`.

Nightly backup from the host crontab (see `deploy/linux/backup.cron`):

```cron
15 2 * * * cd /opt/it-helpdesk && docker compose exec -T helpdesk python backup_db.py >> /var/log/helpdesk-backup.log 2>&1
```

Bare metal instead of Docker: `deploy/linux/install.sh`, plus the systemd unit
and cron file in `deploy/linux/`. Details in `deploy/linux/README.md`.

#### Windows Server

From an elevated PowerShell, in the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\windows\install.ps1
```

That checks Python (installs it with winget if missing), creates `.venv`,
installs the requirements, writes `config.ini`, creates an empty database with
the first admin, opens the firewall port, installs the service with
[WinSW](https://github.com/winsw/winsw) (automatic start, restart on crash) and
registers the nightly backup task. If the WinSW download is blocked,
`register-startup-task.ps1` starts the app at boot through Task Scheduler with
nothing to download. Details in `deploy/windows/README.md`.

#### Server settings

`config.ini` (copied from `config.ini.example`):

```ini
[server]
host = 0.0.0.0     ; reachable from the LAN
port = 8080

[app]
database = helpdesk.db
secret_key =        ; empty = generated once into secret.key
```

Environment variables `IT_HELPDESK_HOST`, `IT_HELPDESK_PORT`, `IT_HELPDESK_DB`
and `SECRET_KEY` override the file. The app is served by **waitress** through
`serve.py`; the Flask development server in `app.py` is only for coding.

#### Employee self-service page

`/request` is open without a login, so anyone on the office network can open a
ticket. It asks for a name, a department and the problem; phone, asset tag and
category are optional. When it is done it shows the ticket number to quote later.

- The typed name is matched against the employee list, ignoring case and extra
  spaces. One match links the ticket to that person. No match still creates the
  ticket, and the typed name and department stay on it, marked as not in the
  employee list. Two people with the same name are left unlinked rather than
  guessed at.
- A hidden field catches form-filling bots, and an address may submit five
  requests an hour. Both fail quietly, and neither needs the internet or a
  captcha.
- The page and the server are both on the LAN, so it keeps working when the
  internet is down. Nothing on it is stored in the browser.

For the desktop icon, copy `deploy/shortcut/IT-Support-Request.url` to
`C:\Users\Public\Desktop` on each PC: the Public desktop shows it to every
account that signs in on that machine. `deploy/shortcut/shortcut-guide-ar.pdf`
is the one-page Arabic guide for whoever does the copying, and the server
address sits inside the `.url` file.

#### Automatic device registration (asset agent)

`deploy/agent/IT-Asset-Report.bat` is one file to put on a Windows PC. A double
click collects the machine's own details - name, BIOS serial, manufacturer,
model, chassis type, CPU, RAM, system disk, Windows version, IPv4 address, MAC
address and the user signed in - and posts them to `POST /api/asset/report`,
which registers the PC as an asset or refreshes the one it already has.

- The endpoint takes a shared token instead of a login session, so the same file
  works from a GPO start-up script with nobody signed in. The token is created
  on the first start and kept in the database, not in a config file:

      docker exec it-helpdesk python manage_agent_token.py --show
      docker exec it-helpdesk python manage_agent_token.py --rotate

- A PC is matched on its serial number (ignoring case, spaces and punctuation),
  then on its machine name, then on an asset tag or name someone typed as the
  machine name. The first report creates the asset with the machine name as the
  asset tag, status "in use", and the type guessed from the chassis number.
- A report only writes hardware fields. The employee it is assigned to, its
  location, status, notes, tag and name stay exactly as a person left them, and
  a serial or type typed by hand is not replaced by the BIOS value.
- No serial, or a placeholder such as "To be filled by O.E.M.", falls back to
  the machine name, so two assembled PCs never merge into one asset.
- Every fixed volume is reported, not just C: the letter, the label, the file
  system, the total size, the free space and the physical disk it sits on, so a
  PC with a second disk shows the whole machine. The device page lists them
  with the totals across the machine, in GB or TB. A report replaces the list,
  so a disk that was pulled out disappears; a device that has not re-run the
  newer script keeps whatever it already had and still shows its single size.
- The `.bat` embeds its PowerShell, needs no installation, no admin rights and
  no internet, and prints the result in Arabic with an English line underneath.
  `deploy/agent/asset-report-guide-ar.pdf` is the one-page Arabic guide: where
  the token comes from, how to paste it in, how to run the file, how to change
  the server address, and how to push it out with a GPO (`/quiet`).

The hardware block is on the asset page (`/assets/<id>`), which the asset list
links to, and it also shows the last report time so a machine that stopped
reporting is easy to spot.

#### New-ticket alert

**الإشعارات** in the sidebar (admin only) sends a Telegram message when a ticket
arrives from the public request page, and a red count appears next to «التذاكر»
in the sidebar for everyone signed in.

Two values, both pasted into that page: the bot token from
[@BotFather](https://t.me/BotFather) (`/newbot`), and the chat id (send the bot
a message, then read `chat.id` from
`api.telegram.org/bot<TOKEN>/getUpdates`). Tick «شغّل التنبيهات», save, then use
«أرسل رسالة تجريبية» to check it.

The message carries the ticket reference, its subject, the employee and
department, the device and the due time. With nothing configured, or with the
server unable to reach `api.telegram.org`, nothing is sent and nothing breaks:
the ticket is still stored, and the alert is best effort in a background thread
so the request page never waits. The token lives in the database on the server
and is never printed back into a page. The rest of the app needs no internet;
only this alert does.

### Maintenance log

Every device page carries a **سجل الصيانة** section: a repair log with the date,
the kind of work (إصلاح / استبدال قطعة / تركيب / فحص), what was done, the part
that was replaced, the cost in EGP (optional, and zero is a real number) and who
did the work - your own name by default, so a technician can log a repair in
under a minute from a phone.

The newest entry sits on top, the section header shows how many entries there
are and what they cost in total, and the page header carries the last
maintenance date and the running total. If a ticket is open for that device it
can be attached to the entry and becomes a link.

Anyone signed in can add an entry; editing and deleting are admin-only, like the
rest of the device record. The log deliberately does not appear in the device
report or the workbook: the device page is its home.

### Device movement

Below the maintenance log sits **حركة الأجهزة**: where each device has been. An
entry keeps the date, why it moved (branch transfer, sent for repair, returned,
other), a snapshot of both ends ("from" and "to"), an optional note and who
recorded it.

Recording a movement moves the device: its branch and the person holding it are
updated in the same step, so the asset record never drifts from the log. A move
to an employee with no branch typed lands in that employee's branch, and
"بدون حائز" takes the device off its holder for a trip to a workshop.

Adding is open to anyone signed in; editing and deleting are admin-only. Only
the newest entry describes where the device is now, so only that one moves the
device again when it is corrected; older lines are history.

### Device return (استلام العهدة)

When an employee brings the device back, the device page carries a **استلام
العهدة** button in the topbar (it appears only while the device is assigned to
someone) that jumps to the return panel.

The fields are the date it came back (today by default), who brought it (the
holder is pre-selected, or type a name for a driver or a storekeeper who is not
on the employee list), where it landed (المخزن الرئيسي by default, with the
locations already used offered as you type), the condition it came back in
(سليم / به عيب / تالف) and an optional note.

Confirming it does the four things that are only true together: the device
leaves its holder, its status becomes في المخزن, its own location becomes the
place it came back to, and a «رجع للفرع» line lands in the movement log with the
condition and the note in it. The activity log gets an استلام عهدة line. The
page then says so at the top - a green strip with the status, the date, who
brought it, where it is now and the condition - the custody panel gains a «آخر
استلام» line, and the return is listed with its undo.

Recording a return is open to anyone signed in, like the other device forms.
**تراجع** is admin-only: it puts back the status, location, holder, delivery
date and handover state exactly as they were snapshotted before the return,
marks the return undone with who did it and when, and writes a تراجع line in the
activity log. The movement line the return wrote stays in the log marked
«ملغية»: history is never rewritten, and the line stops describing where the
device is. Only the newest open return can be undone - the ones before it were
already replaced by it.

A device in the store has nobody holding it, so there is nothing to take back:
the form is hidden and the route refuses it. Assign it to a person, or record a
movement, to move it on from there.

### Activity log

An admin-only, read-only page listing who changed what: devices, employees,
tickets, handovers, device returns, maintenance entries and movements, with the
action (created, edited, deleted, and تراجع when an admin undoes a return), the
record's name or code and the names of the fields that changed - never a
before/after dump. It filters by date range, person and record type, and a line
outlives the record it describes.

Each change writes exactly one row in the same transaction as the change
itself, so a change can never land without its line, and no normal page pays
for the log beyond that single insert.

### Quick search

A single search box in the header of every page. It finds a device by its code,
serial or name, an employee by name, department or staff number, and a ticket by
its number or subject, and shows the matches grouped under those three headings.

It runs as you type, a keystroke at a time: one capped query per table, served as
JSON from `/api/search`, rendered under the box without reloading the page. The
arrow keys, Enter and Esc drive it, so it works without a mouse, and Arabic
matches the way people type it - «احمد» finds «أحمد», «صيانه» finds «صيانة».

### Profile and users

The account block at the bottom of the sidebar opens the signed-in person's
profile: name, job title and phone, a profile photo, and a password change. The
sidebar shows the name on the first line and the job title (or the role) on the
second, and the photo appears there, in the activity log and beside the
technician's name on a ticket.

A photo is checked by its bytes (PNG, JPG, GIF or WebP, up to 2 MB), stored in an
`avatars` folder beside the database - never in the repository - and served only
to signed-in users.

Password changes ask for the current password, require at least eight
characters, and log the field name only: no password ever reaches the activity
log, a flash message or a log line.

Admins get a users page: add a technician, edit their name, title, phone and
role, set a password for someone locked out, and stop an account without
deleting anything it owns. A stopped account cannot sign in and its open session
is dropped, while its tickets and activity lines stay. The app refuses to stop
or demote the last admin, and nobody can stop their own account.

### Backup and restore

`scripts/backup.sh` writes one timestamped archive into `backups/` holding a
consistent snapshot of the database (taken with SQLite's backup API, not a raw
file copy) and the data directory - the report logo and profile photos - and
keeps the newest 14. The archive is written under a temporary name and renamed
only after it is complete and readable, so an interrupted run never leaves a
half-written file behind. Every run appends to `backups/backup.log`, and a
failure exits non-zero with the reason in the log.

`scripts/install-backup-timer.sh` installs a systemd service and timer for 02:30
daily (`Persistent=true`, so a VM that was off catches up), enables it, and
prints the schedule. Running it again rewrites the same two files.

`scripts/restore.sh --verify <archive>` extracts the archive into a throwaway
folder and proves it: SQLite's integrity check, the table row counts, the data
files. It changes nothing and needs no root - the safe check on a live server.
`sudo scripts/restore.sh <archive>` is the real thing: it asks for confirmation,
keeps a safety archive of the current state first, stops the container, puts the
database and data directory back, and starts the container again.

### Off-server copy (Google Drive)

`scripts/upload-drive.sh` takes the newest archive, uploads it to the
`it-helpdesk-backups` folder on the rclone remote `gdrive`, and prunes the Drive
folder to the newest 14 - the same retention as the local folder. An archive
already on the Drive is not uploaded again, and if rclone or the remote is not
configured the script logs that and exits 0, so a missing Drive setup never
turns a good nightly backup into a failed job. It runs from the same systemd
timer as the backup, as an `ExecStartPost`, so there is only one schedule.

The remote is set up once, as root, because the timer runs as root:

```bash
sudo apt install -y rclone
sudo rclone config create gdrive drive client_id=YOUR_ID client_secret=YOUR_SECRET \
    scope=drive.file config_is_local=false config_token='{"access_token":...}'
```

`scope=drive.file` means rclone can only see the files it created itself - the
backups - and never the rest of the Drive. The client id and the token come from
a Google Cloud OAuth client of your own (rclone's shared one is being retired
during 2026); the token is produced on a machine with a browser by
`rclone authorize "drive" CLIENT_ID CLIENT_SECRET` and pasted in. Publish the
OAuth app rather than leaving it in Testing, or Google expires the token after
seven days.

### Report branding (logo and signature)

The handover receipt, the device register and the disks report print a company
logo and a signature line. Both are set on the server, from **إعدادات التقارير**
in the sidebar (admin only):

- Upload a logo (PNG, JPG, GIF, WebP or SVG, up to 512 KB). Its aspect ratio is
  kept, so a wide or a tall mark never stretches.
- Type the name printed at the foot of the report ("أعدّه: …") and an optional
  line under it.
- The page previews the header before you save, and the logo can be removed.

Nothing about a particular workplace is in this repository: the two lines live
in the database and the image in a `branding` folder beside the database file,
which git ignores. A fresh clone prints the plain default header with no logo
and no name. When you back up, copy the `branding` folder with the database.

### Handing a device over (إقرار عهدة)

Each device page (`/assets/<id>`) shows the employee it belongs to, the delivery
date and the handover state (`مستلم` / `لم يتم التسليم`). An admin picks the
employee from the employee records, sets the date and saves; the same three
fields are on the asset edit form. Marking a device as received dates it today
unless a date was typed, and choosing "not assigned" clears the handover.

`/assets/<id>/receipt` is the printable receipt: A4, Arabic, with the device and
employee data from the database, the handover date, the declaration text and two
signature lines. Nothing on it is written into the template - every value comes
from the record - and it will not print for a device with no employee.

A report from the agent never touches these fields, so the assignment and the
receipt survive every hardware refresh. A device the agent registers arrives
unassigned, and a database from an earlier version gets the two new columns with
every existing device marked `لم يتم التسليم`.

#### Starting with real data

1. Create the two technician accounts:
   `python manage_users.py --add <user> --role technician --name "<full name>"`.
2. Fill the two CSV files (models in `samples/`):
   - employees: `full_name, department, email, phone`
   - assets: `asset_tag, name, type, serial, employee_email, location, status, purchase_date, notes`
3. Check first, then import:

```bash
python import_csv.py --employees employees.csv --assets assets.csv --dry-run
python import_csv.py --employees employees.csv --assets assets.csv
```

Re-importing the same file updates rows (employees match on email, assets on
asset tag) instead of duplicating them. Bad rows are reported by line number and
skipped.

#### Coming from GLPI

GLPI exports ids, not names (`locations_id = 3`, `users_id = 12`), so pass the
matching dropdown exports and the ids get translated:

```bash
python import_glpi.py \
  --users glpi_users.csv \
  --computers glpi_computers.csv --printers glpi_printers.csv --network glpi_network.csv \
  --tickets glpi_tickets.csv \
  --locations glpi_locations.csv --states glpi_states.csv \
  --groups glpi_groups.csv --type-map glpi_types.csv \
  --user-map glpi_users.csv
```

What it reads from a GLPI export:

| GLPI column | Becomes |
| --- | --- |
| `name` (user), `firstname` + `realname` | employee full name |
| `email`, `phone` | employee email and phone |
| `groups_id` (with `--groups`) | employee department |
| `otherserial` (inventory number) | asset tag |
| `serial` | asset serial |
| `users_id` / `contact` (with `--user-map`) | the employee the asset is assigned to |
| `locations_id` (with `--locations`) | asset location |
| `states_id` (with `--states`) | asset status (in use / stock / repair / retired, English or French names) |
| `computertypes_id`, `printertypes_id`, … (with `--type-map`) | asset type (Notebook → laptop, switch/router → network, …) |
| `buy_date` | purchase date |
| `comment` | notes (HTML stripped; manufacturer and GLPI id appended) |
| `name` (ticket), `content`, `date`, `closedate` | closed history ticket with subject, text and dates |

If a column name does not match, the importer says which columns it expected and
what it found, and refuses the file rather than importing the wrong thing. Fix it
by renaming the header in the CSV or by passing the right lookup export.
Everything is matched (employees on email, assets on inventory number, then
serial, then name + type, tickets on subject + date), so re-running is safe.

**Old tickets:** either leave them archived in GLPI, or export them and import
them with `--tickets` — they land as closed tickets with their original dates,
subject, text and requester, so the dashboard stays honest about the open queue.

#### Backups and restore

`python backup_db.py` writes `backups/helpdesk-YYYYMMDD-HHMMSS.db` using
SQLite's backup API (safe while the app is running) and keeps the newest 30.
Restore: stop the service or container, copy the chosen backup over
`helpdesk.db`, start it again.

#### Administrator guide (Arabic)

`docs/admin-guide-ar.md` covers both platforms in Egyptian Arabic: creating the
Ubuntu VM on ESXi, Docker and systemd installs, the Windows Server install,
first login, technician accounts, CSV import, backups and restore, the firewall,
running alongside GLPI, and troubleshooting.

### How the SLA works

| Priority | Label | Due within |
| --- | --- | --- |
| urgent | عاجل | 4 hours |
| high | عالي | 8 hours |
| medium | متوسط | 24 hours |
| low | منخفض | 72 hours |

The due time is stored on the ticket (`sla_due_at`) at creation, so it does not
move when the ticket is edited. Changing the priority recalculates it from the
creation time. A ticket counts as breaching when it is still open and
`sla_due_at` is in the past; closing or resolving it clears the flag.

### Architecture

```
Browser ──> waitress (serve.py) ──> Flask app ──> SQLite file
                                      │
                                      ├── Jinja templates (RTL, Bootstrap 5 RTL bundled)
                                      └── signed session cookie + werkzeug password hashes
```

- **`app.py`** — the application factory, routes and template filters, grouped by
  area: auth, dashboard, tickets, assets, employees.
- **`settings.py`** — host, port, database path and secret key from `config.ini`
  and the environment.
- **`serve.py`** — production entry point (waitress).
- **`db.py`** — the schema and the connection helpers. Queries are written by hand
  instead of using an ORM: the schema is five tables, and plain SQL keeps the data
  flow readable for anyone opening the repository.
- **`init_db.py` / `manage_users.py`** — create the empty database, the first
  admin, technician accounts, password resets.
- **`import_csv.py`** — CSV onboarding for employees and assets.
- **`backup_db.py`** — timestamped backups with retention.
- **`seed.py`** — deterministic demo data (fixed random seed), only when you ask
  for it.
- **`deploy/`** — the Windows kit (PowerShell) and the Linux kit (Docker Compose,
  systemd unit, cron, install script).

#### Data model

```
users        (id, username, full_name, password_hash, role, created_at)
employees    (id, full_name, department, email, phone, created_at)
assets       (id, asset_tag, name, type, serial, employee_id → employees,
              location, status, purchase_date, notes, created_at, updated_at,
              hostname, manufacturer, model, chassis_type, cpu, ram_gb, disk_gb,
              os_name, ip_address, mac_address, current_user, last_report_at,
              delivered_at, handover_state)
tickets      (id, ref, subject, description, category, priority, status,
              requester_id → employees, technician_id → users,
              created_at, updated_at, sla_due_at, resolved_at)
comments     (id, ticket_id → tickets, author_id → users, author_name, body, created_at)
asset_disks(id, asset_id → assets, disk_index, model, interface, media_type, size_gb,
            reported_at)   -- the physical disks, one row per drive
asset_volumes(id, asset_id → assets, letter, label, filesystem, size_gb, free_gb,
              disk_index, disk_model, reported_at)
asset_movements(id, asset_id → assets, moved_at, from_label, to_label, to_branch,
              to_employee_id → employees, reason, note, created_by → users,
              created_at, updated_at, reversed_at)
asset_returns(id, asset_id → assets, returned_at, returned_by,
              returned_by_employee_id → employees, location, condition, note,
              prev_status, prev_location, prev_employee_id, prev_delivered_at,
              prev_handover_state, movement_id → asset_movements,
              created_by → users, created_at, undone_at, undone_by → users,
              undone_by_name)
```

The `prev_*` columns on `asset_returns` are the snapshot an undo puts back;
`asset_movements.reversed_at` marks the line a return wrote once that return is
undone, so the line stays in the log without claiming to be where the device is.

Foreign keys are enforced (`PRAGMA foreign_keys = ON`). Deleting an employee
leaves their assets in place with no holder, and deleting a ticket removes its
comments.

#### Project layout

```
app.py                     routes, filters, app factory
settings.py                configuration (config.ini + environment)
serve.py                   waitress entry point
db.py                      schema + SQLite helpers
init_db.py                 empty database + first admin
manage_users.py            accounts (add, list, reset password)
manage_agent_token.py      print or rotate the asset agent's token
import_csv.py              CSV import for employees and assets
employee_import.py         Staff list import: template, .xlsx/.csv reader, preview
export.py                  Excel writer for the device register (stdlib zip + XML)
branding.py                report logo + signature line (stored on the server, never in git)
notify.py                  Telegram alert for a new public request (off until configured)
import_glpi.py             GLPI export importer (users, assets, tickets)
backup_db.py               timestamped backups, keeps the newest 30
seed.py                    demo data generator
config.ini.example         server settings template
docker-compose.yml         Linux deployment (host volumes, restart policy)
Dockerfile                 python:3.12-slim + waitress
docker-entrypoint.sh       creates the database on first boot, then serves
deploy/windows/            install.ps1, service (WinSW), startup task, backup task
deploy/linux/              install.sh, systemd unit, cron line, notes
deploy/shortcut/           desktop shortcut for the request page + Arabic guide
deploy/agent/              IT-Asset-Report.bat + its Arabic guide (asset agent)
docs/admin-guide-ar.md     Arabic administrator guide (both platforms)
samples/                   CSV models (plain import + a small GLPI export)
templates/                 one template per screen
static/css/style.css       layout, panels, status colours
static/vendor/             Bootstrap 5 RTL (css + js)
static/screenshots/        screenshots used in this README
scripts/capture_screenshots.py
tests/                     test_activity_log.py, test_app.py, test_asset_disks.py,
                           test_asset_export.py, test_asset_handover.py,
                           test_asset_maintenance.py, test_asset_movements.py,
                           test_asset_report.py, test_asset_report_columns.py,
                           test_asset_return.py, test_asset_volumes.py,
                           test_backup_scripts.py, test_employee_import.py,
                           test_employee_picker.py, test_glpi_import.py,
                           test_notifications.py, test_onboarding.py,
                           test_profile.py, test_public_request.py,
                           test_quick_search.py, test_report_branding.py,
                           test_upload_drive.py, test_users.py
```

### Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

343 tests: login and role checks, ticket creation and its SLA deadline, the
comment → close flow, asset creation and assignment, list filters, the device
return and its undo (holder, status and location on the way back, the movement
and activity lines it writes, a technician refused the undo, an older return not
undone over a newer one, the additive migration), the public request page
(employee matching, unknown names, honeypot, per-address limit, the additive
schema migration), the production scripts (empty database, admin
creation, password reset, CSV import idempotency, Arabic labels, bad rows, dry
run, backup retention) and the GLPI importer (id mapping, status and type
translation, tickets as closed history, re-run safety, refusing the wrong file).

To re-take the screenshots (start the app first):

```bash
python scripts/capture_screenshots.py --base http://127.0.0.1:5000
```

### Notes and limitations

- SQLite keeps the whole app in one file, which fits a small IT team (two or
  three technicians, ~70 employees). Many concurrent writers would call for
  PostgreSQL; nothing here pretends otherwise.
- Times are stored and displayed in the server's local time zone.
- No email or push notifications, no Active Directory integration: accounts are
  created with `manage_users.py`, and the dashboard is where you see what is
  overdue.
- No sync with GLPI: migration is a one-way CSV import, so pick one system as the
  source of truth for tickets.
- No password change inside the UI; use `manage_users.py --reset-password`.
- SLA hours run continuously, not against working hours.
- Set `SECRET_KEY` (or let the app keep one in `secret.key`) before deploying
  anywhere real.
- The demo data is generated from fixed lists: every name, department, branch,
  location, serial and email in it is fictional.
- `deploy/agent/IT-Asset-Report.bat` ships with `YOUR-SERVER` as the server address
  and an empty token. Fill both before handing it to anyone.

### License

MIT — see [LICENSE](LICENSE).

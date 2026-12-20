# دليل الأدمن — نظام الدعم الفني وإدارة العهد

الدليل ده مكتوب ليك إنت، اللي هتركّب النظام وتشغّله في الشركة. المسار الأساسي
هو **لينكس (Ubuntu VM على ESXi) بـ Docker**، وفي آخر الدليل مسار **Windows Server**
كبديل. كل الأوامر مكتوبة زي ما هي عشان تنسخها وتلزقها.

---

## 1. قبل ما تبدأ

- **جهاز واحد بس** بيشغّل النظام، ولازم يفضل شغّال 24 ساعة على الشبكة.
  VM صغيرة على الـ ESXi بتاعتك هي الحل الأنضف، وده اللي الدليل مبني عليه.
- **IP ثابت** للـ VM، عشان الرابط يفضل ثابت للزملاء.
- **البورت 8080** افتراضي. لو مستخدم في حاجة تانية، غيّره في `config.ini`
  وافتح البورت الجديد في الفايروول.
- الحجم المتوقع: **فنيين اتنين** و**حوالي 70 موظف**. الـ SQLite (ملف قاعدة بيانات
  واحد) كفاية جدًا للحجم ده، والكلام ده مش تقدير متفائل: النظام بيقفل على ملف واحد
  والكتابة بتبقى صف ورا صف. لو في المستقبل بقى فيه عشرات المستخدمين بيكتبوا في نفس
  اللحظة، ساعتها بس نفكر ننقل لـ PostgreSQL.
- الـ VM بحجم **2 vCPU / 2 GB RAM / 20 GB** زيادة عن اللازم للنظام ده؛ النظام نفسه
  بياخد أقل من 150 ميجا رام وهو شغال.

---

## 2. التسطيب على لينكس (Ubuntu VM على ESXi) — المسار الأساسي

### 2.1 إنشاء الـ VM على ESXi

من vSphere Client (أو الـ Host Client بتاع ESXi):

1. اختار الـ Host → **Create / Register VM** → **Create a new virtual machine**.
2. الاسم: مثلًا `it-helpdesk`، ونوع الـ Guest: **Linux** / **Ubuntu Linux (64-bit)**.
3. الـ Storage: نفس الداتاستور اللي عليه باقي الـ VMs.
4. الـ Hardware:
   - CPU: **2** (عدد الـ cores مش مهم، سوكيت واحد كفاية)
   - Memory: **2048 MB**
   - Hard disk: **20 GB** (Thin provision)
   - Network adapter: نفس الـ **VM Network** بتاع باقي السيرفرات
5. CD/DVD: **Datastore ISO file** واختار ISO بتاع **Ubuntu Server 24.04 LTS**
   (نزّله من موقع Ubuntu وحطه على الداتاستور الأول).
6. Finish → **Power on** → افتح الـ **Console**.

### 2.2 تسطيب Ubuntu وتجهيزه

داخل الـ Console:

1. اختار **Install Ubuntu Server** وكمّل بالإعدادات الافتراضية.
2. في خطوة الـ **Storage** خد الافتراضي (Use an entire disk)، وفي **Profile**
   اعمل يوزر مثلًا `helpdesk` وباسورد قوي.
3. في خطوة **SSH** علّم على **Install OpenSSH server** (مهم عشان تدخل عليه من
   جهازك بعد كده بـ SSH ومش تحتاج الـ Console).
4. بعد ما يخلص ويفتح، اعمل login وحدّث:

   ```bash
   sudo apt update && sudo apt upgrade -y
   sudo apt install -y curl
   ```

5. **IP ثابت:** إما تحجز IP للـ VM من الـ DHCP (أسهل وأأمن)، أو تظبطه من جوه
   Ubuntu في `/etc/netplan/50-cloud-init.yaml`. لو هتظبطه يدوي، الشكل ده (عدّل
   الأرقام على شبكتك: اسم الكارت، الـ IP، الـ Gateway، الـ DNS):

   ```yaml
   network:
     version: 2
     ethernets:
       ens160:
         dhcp4: false
         addresses: [192.168.1.50/24]
         routes:
           - to: default
             via: 192.168.1.1
         nameservers:
           addresses: [192.168.1.1, 8.8.8.8]
   ```

   وبعدين:

   ```bash
   sudo netplan apply
   ip a          # اتأكد إن الـ IP ظهر
   ```

> لو الشبكة عندك فيها DHCP reservation، استخدمها وسيب netplan على dhcp4 — أقل
> عرضة للغلط.

### 2.3 تسطيب Docker

```bash
sudo apt install -y docker.io docker-compose-plugin
sudo systemctl enable --now docker
sudo usermod -aG docker $USER
```

بعد `usermod` اعمل **logout و login** تاني (أو `newgrp docker`) عشان تشتغل من غير
`sudo`. اتأكد:

```bash
docker --version
docker compose version
```

### 2.4 نسخ المشروع وتشغيله

```bash
sudo mkdir -p /opt/it-helpdesk
sudo chown $USER:$USER /opt/it-helpdesk
# انسخ ملفات المشروع للفولدر ده (scp من جهازك، أو git clone)
cd /opt/it-helpdesk
ls        # لازم تشوف docker-compose.yml و app.py
docker compose up -d --build
```

أول مرة بياخد دقيقة أو دقيقتين (بيحمّل صورة Python ويثبّت المكتبات). بعدها:

```bash
docker compose ps          # الحالة لازم تكون Up (healthy)
docker compose logs -f     # اللوج
```

أول تشغيل بيعمل قاعدة بيانات فاضية + حساب أدمن، وبيطبع الباسورد **مرة واحدة**:

```bash
docker compose logs helpdesk | grep -A2 "Admin account"
```

اكتب الباسورد ده في مكان آمن قبل ما تقفل. لو ضاع، فيه حل في قسم 6.

> بيانات الديمو (70 موظف و60 جهاز و40 تذكرة) **مش بتتحمّل افتراضيًا**. لو عايزها
> للتجربة على VM تجريبية: شيل علامة التعليق عن `DEMO_DATA: "1"` في
> `docker-compose.yml` قبل أول `up`، أو شغّل `docker compose down -v` بعدين `up`
> تاني (ده بيمسح القاعدة).

### 2.5 الملفات المهمة

| المسار | إيه ده |
| --- | --- |
| `/opt/it-helpdesk/data/helpdesk.db` | قاعدة البيانات (ملف واحد) |
| `/opt/it-helpdesk/backups/` | النسخ الاحتياطية |
| `/opt/it-helpdesk/docker-compose.yml` | إعدادات التشغيل (البورت، الـ volumes، الديمو) |
| `/opt/it-helpdesk/config.ini` | البورت والـ host لو شغّلت من غير Docker |

### 2.6 الفايروول

**جوه الـ VM:**

```bash
sudo ufw allow OpenSSH
sudo ufw allow 8080/tcp
sudo ufw enable
sudo ufw status
```

**على الشبكة:** الـ ESXi نفسه مش بيفلتر ترافيك الـ VMs افتراضيًا، فالـ VM بتوصل
على نفس شبكة باقي السيرفرات. لو لسه مش بتفتح من الأجهزة التانية، راجع:

- الـ **Port Group** اللي الـ VM متوصلة عليه في ESXi (لازم يكون نفس شبكة الـ LAN).
- أي **firewall** أو **VLAN** بين الأجهزة والسيرفرات.
- إن الـ IP اللي بتكتبه في المتصفح هو IP الـ VM فعلًا (`ip a`).

### 2.7 الإدارة اليومية

```bash
cd /opt/it-helpdesk
docker compose ps                 # الحالة
docker compose logs -f            # اللوج مباشر
docker compose restart            # إعادة تشغيل
docker compose stop               # إيقاف
docker compose start              # تشغيل
docker compose down               # إيقاف ومسح الكونتينر (البيانات بتفضل في data/)
```

- `restart: unless-stopped` معناه إن الكونتينر بيرجع لوحده بعد أي reboot للـ VM،
  ويفضل واقف لو إنت وقفته بنفسك.
- بعد أي reboot للـ VM: `docker compose ps` ولو مش شغال، `docker compose up -d`.

### 2.8 بديل بدون Docker (systemd)

لو مش عايز Docker خالص:

```bash
sudo apt install -y python3 python3-venv
cd /opt/it-helpdesk
./deploy/linux/install.sh /opt/it-helpdesk

sudo useradd -r -s /usr/sbin/nologin helpdesk
sudo chown -R helpdesk:helpdesk /opt/it-helpdesk
sudo cp deploy/linux/it-helpdesk.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now it-helpdesk
sudo systemctl status it-helpdesk
```

- `Restart=always` في ملف الخدمة معناه إنها بترجع لوحدها، و`enable` معناها بتشتغل
  مع البوت.
- اللوج: `journalctl -u it-helpdesk -f`.

---

## 3. الوصول من أجهزة الشركة

- من الـ VM نفسها: `http://localhost:8080`
- من أي جهاز على الشبكة: `http://IP-الـ-VM:8080`

لو الصفحة مش بتفتح من بره ومفتوحة من جوه، المشكلة فايروول أو IP أو شبكة — راجع
قسم 2.6.

### صفحة طلب الدعم للموظفين (اختصار على سطح المكتب)

فيه صفحة عامة من غير تسجيل دخول: `http://IP-الـ-VM:8080/request`. الموظف بيكتب
اسمه وقسمه والمشكلة، والتذكرة بتنزل في النظام بحالة «جديد» برقم زي `HD-1041`
وبتبان للفنيين في التذاكر على طول.

- الاسم بيتطابق مع قائمة الموظفين من غير حساسية لحالة الحروف ولا المسافات. لو
  الاسم مش موجود في القائمة، التذكرة بتتعمل برضه والاسم اللي كتبه بيظهر على
  التذكرة بعلامة إنه مش مسجّل في الموظفين.
- الهاتف واسم الجهاز/رقم الأصل ونوع المشكلة اختياريين.
- فيه حد ٥ طلبات في الساعة من نفس الجهاز، وحقل مخفي بيوقف البوتات اللي بتملا
  الفورمات. الاتنين مش محتاجين إنترنت ولا كابتشا.
- الصفحة شغالة والنت فاصل، لأنها والسيرفر جوه شبكة الشركة.

تركيب الاختصار على أجهزة الموظفين: انسخ `deploy/shortcut/IT-Support-Request.url`
إلى `C:\Users\Public\Desktop` على كل جهاز. مجلد Public بيخلي الاختصار يظهر لكل
المستخدمين اللي بيدخلوا الجهاز. الشرح بالعربي في
`deploy/shortcut/shortcut-guide-ar.pdf`. لو السيرفر على عنوان مختلف، عدّل السطر
`URL=` جوه الملف قبل التوزيع.

### تسجيل بيانات الأجهزة تلقائيًا (ملف الأجنت)

ملف واحد على كل جهاز ويندوز: `deploy/agent/IT-Asset-Report.bat`. دبل كليك عليه
بيقرا بيانات الجهاز (اسم الجهاز، السيريال من الـ BIOS، الشركة والموديل، المعالج،
الرام، مساحة الهارد، نسخة ويندوز، الـ IP، الـ MAC، واليوزر اللي عامل لوجن)
ويبعتها للسيرفر، والسيرفر بيسجّل الجهاز في العهد أو بيحدّث السجل الموجود.

1. هات التوكن من السيرفر (مرة واحدة):

```
docker exec it-helpdesk python manage_agent_token.py --show
```

2. افتح `IT-Asset-Report.bat` بـ Notepad، وحط التوكن في السطر
   `set "ASSET_TOKEN="` واحفظ.
3. دبل كليك على الملف في الجهاز. هيقولك «تم تسجيل الجهاز على السيرفر» أول مرة،
   وبعد كده «الجهاز مسجّل قبل كده، تم تحديث بياناته».
4. لو عنوان السيرفر اتغير، عدّل السطر `set "ASSET_SERVER=..."` في أول الملف.
5. للـ GPO: حط الملف في فولدر مشترك (مثال `\\SERVER\NETLOGON\Tools`)، وفي
   Computer Configuration ← Windows Settings ← Scripts ← Startup أضفه ومعاه
   البارامتر `/quiet` (عشان ميستناش حد يدوس زرار).

مهم:

- التقرير بيكتب بيانات الجهاز بس. الموظف المسند، الموقع، الحالة، الملاحظات،
  كود الأصل والاسم — كلهم بيفضلوا زي ما كتبتهم بإيدك.
- نفس الجهاز لو شغّلت الملف عليه كل يوم: بيتحدّث مش بيتكرر.
- لو جهاز متسجل عندك يدويًا وعايز التقرير يحدّثه بدل ما يعمل سجل جديد: حط اسم
  الجهاز في خانة `Asset Tag` في السجل القديم (أو السيريال الصح في خانة
  `Serial`)، وامسح أي سجل جديد اتكرر، وشغّل الملف تاني.
- البيانات بتظهر في صفحة الجهاز: الأجهزة والعهد ← اضغط على اسم الجهاز، وهتلاقي
  معاها وقت آخر تقرير.
- الهاردات: التقرير بيجيب كل قرص ثابت على الجهاز (مش C: بس): الحرف والاسم ونظام
  الملفات والمساحة الكلية والمتاح والهارد الفيزيكال اللي القرص عليه. صفحة الجهاز
  بتعرضهم كلهم ومعاهم إجمالي المساحة وإجمالي المتاح، بـ GB أو TB.
- الأجهزة اللي اتقرت بالنسخة القديمة من الملف بتفضل شغالة زي ما هي، وبتعرض
  المساحة اللي عندها. عايز كل الهاردات تظهر؟ شغّل الملف الجديد عليها مرة واحدة.
- `--rotate` بدل `--show` بيغيّر التوكن، وبعدها كل الأجهزة محتاجة التوكن الجديد.
- الشرح المطبوع للموزّع: `deploy/agent/asset-report-guide-ar.pdf`.

### تسليم الجهاز لموظف وإقرار العهدة

- افتح صفحة الجهاز: الأجهزة والعهد ← اضغط على اسم الجهاز.
- في «ربط الجهاز بموظف»: اختار الموظف، وحط تاريخ التسليم، واختار «مستلم»، واضغط
  «حفظ العهدة». لو سبت التاريخ فاضي والحالة «مستلم»، بيتسجل بتاريخ النهارده.
- زرار «إقرار عهدة» بيفتح ورقة A4 جاهزة للطباعة: بيانات الجهاز والموظف، تاريخ
  التسليم، نص الإقرار، ومكان توقيعين (الموظف ومسؤول الدعم). كل البيانات بتتاخد
  من النظام، مفيش أي اسم متثبت في الصفحة.
- عايز تفك الربط؟ اختار «غير مسند» واحفظ — الحالة وتاريخ التسليم بيتشالوا معاه.
- الأجهزة اللي مش مربوطة بتظهر «غير مسند»، واللي مربوطة ولسه متسلمتش بتظهر في
  القائمة بعلامة «لم يتم التسليم».
- تقرير الأجنت مش بيلمس الموظف ولا تاريخ التسليم ولا الحالة، فلو الجهاز اتحدثت
  بياناته بعدين العهدة بتفضل زي ما هي.

---

## 4. أول دخول والحسابات

1. افتح `http://IP-الـ-VM:8080` وادخل بحساب `admin` والباسورد اللي ظهر في اللوج.
2. اعمل حسابين للفنيين:

   ```bash
   docker compose exec helpdesk python manage_users.py --add mohamed --role technician --name "محمد علي"
   docker compose exec helpdesk python manage_users.py --add ahmed --role technician --name "أحمد ..."
   ```

   (أو من غير Docker: `cd /opt/it-helpdesk && .venv/bin/python manage_users.py --add ...`)

3. تشوف كل الحسابات:

   ```bash
   docker compose exec helpdesk python manage_users.py --list
   ```

4. باسورد جديد لأي حساب:

   ```bash
   docker compose exec helpdesk python manage_users.py --reset-password mohamed
   ```

الفرق بين الصلاحيتين: **admin** بيدير الأجهزة والموظفين مع التذاكر، و**technician**
بيشتغل التذاكر بس (مافيش عنده زرار إضافة جهاز، ولو حاول يفتح صفحة الإضافة بيطلعله 403).

---

## 5. البدء ببيانات الشركة الحقيقية

النظام مش بيبدأ ببيانات ديمو، فده الترتيب اللي يخليك تدخل بيه البيانات:

### 5.1 الموظفين

1. هات كشف الموظفين من HR (Excel أو تصدير من Active Directory).
2. اعمل ملف CSV بأعمدة: `full_name, department, email, phone`
   (النموذج: `samples/employees.csv`).
3. الإيميل هو اللي بيتطابق عليه لو رفعت الملف تاني، فخليه موجود لكل موظف لو تقدر.

### استيراد الموظفين من ملف

لو عندك قائمة الموظفين في Excel، متكتبهمش واحد واحد:

1. من صفحة «الموظفون» دوس «استيراد موظفين».
2. نزّل القالب (`.xlsx` أو `.csv`) — فيه نفس الأعمدة اللي النظام بيحفظها.
3. املا الصفوف: **الاسم والقسم بس مطلوبين**، والباقي اختياري (المسمى الوظيفي،
   الإيميل، الهاتف، رقم الموظف، الفرع) وتقدر تكمله بعدين من صفحة الموظف.
4. ارفع الملف، وشوف المعاينة: مين هيتضاف، ومين موجود بالفعل، ومين مرفوض وليه.
5. اختار اللي موجود بالفعل: **تجاهلهم** زي ما هم، أو **حدّث بياناتهم** من الملف.
   في الحالتين عهد الأجهزة مش بتتغير.
6. دوس «أكّد الاستيراد»، وفي الآخر بيطلعلك ملخص: اتضافوا كام، واتحدّثوا كام،
   واتجاهلوا كام، ومرفوضين كام وليه.

حاجات مهمة:

- الأعمدة الزيادة بتتجاهل، وترتيب الأعمدة مش مهم — المهم اسم العمود، والنظام
  بيعرف العربي والإنجليزي.
- الأرقام العربية مقبولة في الهاتف ورقم الموظف.
- التكرار بيتكشف برقم الموظف الأول، وبعده الإيميل، وبعده الاسم.
- الملفات: Excel (`.xlsx`) أو CSV بترميز UTF-8 أو Windows Arabic.

### 5.2 الأجهزة والعهد

1. هات سجل العهد اللي عندك (اللي بتسجّل فيه تسليم الأجهزة للموظفين)، أو اتصدّر
   جرد الأجهزة من أي نظام عندك.
2. اعمل ملف CSV بأعمدة:
   `asset_tag, name, type, serial, employee_email, location, status, purchase_date, notes`
   (النموذج: `samples/assets.csv`).

| العمود | ملاحظات |
| --- | --- |
| `name`, `type` | مطلوبين للجهاز |
| `type` | ينفع عربي أو إنجليزي: `لابتوب`/`laptop`، `طابعة`/`printer`، `شاشة`/`monitor`، `جهاز شبكة`/`network`، `كمبيوتر مكتبي`/`desktop`، `هاتف IP`/`phone`، `UPS`/`ups` |
| `status` | `in_use` قيد الاستخدام، `in_stock` في المخزن، `repair` تحت الصيانة، `retired` مستبعد (لو فاضي بيتحط `in_stock`) |
| `employee_email` | إيميل الموظف اللي الجهاز معاه؛ لو مش موجود الجهاز بيتسجل بدون مسؤول |
| `asset_tag` | لو فاضي، النظام بيولّد كود زي `AST-0061` |
| `purchase_date` | `2026-03-15` أو `15/03/2026` |

### اللوجو والاسم على التقارير

من القائمة الجانبية: **إعدادات التقارير** (بتظهر للأدمن بس).

- **اللوجو:** ارفع صورة PNG بخلفية شفافة (أو JPG/GIF/WebP/SVG)، أقصى حجم 512
  كيلوبايت. الصورة بتتحفظ بنسبها زي ما هي.
- **الاسم على التقرير:** اللي بيطلع في آخر التقرير بعد «أعدّه:».
- **سطر تحت الاسم:** اختياري، زي «مسؤول الدعم الفني».
- في الصفحة معاينة لشكل الهيدر، وزرار **شيل اللوجو** لو عايز ترجع للشكل الافتراضي.

بيتطبق على: إقرار العهدة، تقرير الأجهزة والعهد، وتقرير الهاردات.

مكان التخزين: الاسم في قاعدة البيانات، والصورة في مجلد `branding` جنب قاعدة
البيانات (في Docker يعني `./data/branding` على السيرفر). المجلد ده مش جزء من كود
المشروع، وبيتجاهله git، فلما تاخد نسخة احتياطية خده مع قاعدة البيانات.

### اختيار الموظف بالبحث

في أي مكان بتختار فيه موظف (ربط جهاز بموظف، إضافة جهاز، فتح تذكرة لموظف، فلتر صفحة
الهاردات) مبقاش فيه قايمة بتنزل وتدوّر فيها. بقى فيه خانة بتكتب فيها:

- اكتب أي جزء من الاسم أو القسم، والنتايج بتتقلل وأنت بتكتب — «محمد» أو «المالية»
  الاتنين بيشتغلوا.
- الأسهم فوق وتحت للتنقل، Enter للاختيار، Esc للقفل.
- لو مفيش حد بالاسم اللي كتبته بيقولك «مفيش موظف بالاسم ده».
- علامة × بتفضّي الاختيار.

### الهاردات: كل هارد لوحده

صفحة الجهاز بقت بتعرض كل هارد فيزيكال لوحده: اسمه ونوعه (SSD أو HDD) وسعته
الحقيقية، وتحته الأقسام اللي جواه (C: و D: ...) بمساحة كل قسم والمتاح منه.
وفوقيهم سطر واحد فيه إجمالي سعة الهاردات والمتاح.

- المساحات زي ما ويندوز بيحسبها (1 GB = 1024 MB)، عشان كده الهارد اللي مكتوب
  عليه 500 GB بيظهر 465 GB — ده طبيعي، والفرق مش ضايع.
- نوع الهارد (SSD/HDD) بيجي من الويندوز نفسه. لو الجهاز مش عارف، بيتكتب
  «غير معروف» بدل التخمين.
- الجهاز اللي لسه مامشغّلش `IT-Asset-Report.bat` الجديد بيفضل يعرض أقسامه
  القديمة، بس من غير سعة الهارد ونوعه لحد ما تشغّله.

وفي السايدبار صفحة «الهاردات» بتجمع كل الهاردات في الشركة: عدد الهاردات، وعدد
SSD وعدد HDD، وإجمالي السعة والمتاح، وجدول بكل هارد وجهازِه والموظف اللي معاه.
فيها فلتر بالنوع والموظف ونوع الوسيط، وزرار تقرير للطباعة / PDF.

### تصدير تقرير بكل الأجهزة

من صفحة «الأجهزة والعهد» فيه زرارين جنب بعض في أعلى الصفحة:

| الزرار | بيعمل إيه |
| --- | --- |
| `تصدير Excel` | بينزّل ملف `.xlsx` فيه تلات شيتات: «الأجهزة» بصف لكل جهاز وكل البيانات اللي عندنا عنه، «الهاردات» بصف لكل هارد فيزيكال وتحته صفوف أقسامه، و«كل الهاردات» بصف لكل هارد في الشركة |
| `تقرير للطباعة / PDF` | بيفتح تقرير جاهز للطباعة مقاس A4 بالعرض، بنفس الأعمدة، ورأس الجدول بيتكرر في أول كل صفحة. من نافذة الطباعة اختار «Save as PDF» لو عايز نسخة ملف |

- التصدير بيمشي على الفلتر اللي في الصفحة: لو عامل بحث أو مختار نوع أو حالة،
  الملف بيطلع بالنتايج دي بس. من غير فلتر بيطلع كل الأجهزة.
- المساحات في الإكسل أرقام حقيقية بالجيجابايت (الوحدة في تنسيق الخانة)، فتقدر
  ترتّبها وتجمعها، وفي التقرير المطبوع بتظهر بـ GB أو TB زي صفحة الجهاز.

### 5.3 الاستيراد نفسه

1. انسخ الملفين على الـ VM، مثلًا في `/opt/it-helpdesk/import/`.
2. جرّب الأول من غير ما يكتب حاجة (`--dry-run`):

   ```bash
   cd /opt/it-helpdesk
   docker cp import/employees.csv it-helpdesk:/app/employees.csv
   docker cp import/assets.csv it-helpdesk:/app/assets.csv
   docker compose exec helpdesk python import_csv.py --employees employees.csv --assets assets.csv --dry-run
   ```

3. لو الأرقام منطقية (عدد الصفوف اللي هتتضاف)، شيل `--dry-run`:

   ```bash
   docker compose exec helpdesk python import_csv.py --employees employees.csv --assets assets.csv
   ```

4. افتح صفحة **الموظفون** و**الأجهزة** في النظام واتأكد من عيّنة (3–4 موظفين
   وأجهزتهم). أي صف فيه مشكلة بيظهر برقم السطر وسبب المشكلة، والباقي بيكمل.
5. لو رفعت نفس الملف تاني بعد تعديله، بيتحدّث مش بيتكرر (الموظف بالإيميل،
   والجهاز بـ `asset_tag`).

### 5.4 الترحيل من GLPI (لو قررت تستخدم النظام ده بدل GLPI)

GLPI بيصدّر **أرقام** مش أسماء: `locations_id = 3`، `users_id = 12`، `states_id = 1`.
عشان كده فيه سكربت مخصوص (`import_glpi.py`) بيفهم تصديرات GLPI ويترجم الأرقام
دي لأسماء، ويعمل الموظفين والأجهزة والتذاكر القديمة.

#### أ) الملفات اللي تصدّرها من GLPI

| الملف | من فين في GLPI |
| --- | --- |
| `glpi_users.csv` | Administration → Users → اختار الكل → Export (CSV) |
| `glpi_computers.csv` | Assets → Computers → اختار الكل → Export |
| `glpi_printers.csv` | Assets → Printers → Export |
| `glpi_network.csv` | Assets → Network devices → Export |
| `glpi_tickets.csv` | Assistance → Tickets → فلتر (مثلًا المغلقة) → Export |
| `glpi_locations.csv` | Setup → Dropdowns → Locations (لو مفيش زرار تصدير، اكتبه بإيدك: سطر `id,name` لكل موقع) |
| `glpi_states.csv` | Setup → Dropdowns → States (نفس الكلام) |
| `glpi_groups.csv` | Administration → Groups |
| `glpi_types.csv` | Setup → Dropdowns → Computer types (وأنواع الطابعات/الشبكة لو حابب) |

كل ملفات القوائم دي بسيطة جدًا: عمودين `id,name`. أمثلة جاهزة في
`samples/glpi/` — تقدر تفتحها وتشوف الشكل وتعمل زيها بالظبط.

#### ب) الأمر

```bash
cd /opt/it-helpdesk
docker compose cp glpi_users.csv helpdesk:/app/
docker compose cp glpi_computers.csv helpdesk:/app/
docker compose cp glpi_printers.csv helpdesk:/app/
docker compose cp glpi_network.csv helpdesk:/app/
docker compose cp glpi_tickets.csv helpdesk:/app/
docker compose cp glpi_locations.csv helpdesk:/app/
docker compose cp glpi_states.csv helpdesk:/app/
docker compose cp glpi_groups.csv helpdesk:/app/
docker compose cp glpi_types.csv helpdesk:/app/

docker compose exec helpdesk python import_glpi.py \
  --users glpi_users.csv \
  --computers glpi_computers.csv \
  --printers glpi_printers.csv \
  --network glpi_network.csv \
  --tickets glpi_tickets.csv \
  --locations glpi_locations.csv \
  --states glpi_states.csv \
  --groups glpi_groups.csv \
  --type-map glpi_types.csv \
  --user-map glpi_users.csv \
  --dry-run
```

شيل `--dry-run` لما الأرقام تعجبك.

#### ج) إزاي بيتحوّل

| عمود GLPI | يبقى إيه هنا |
| --- | --- |
| `firstname` + `realname` | اسم الموظف |
| `email`, `phone` | إيميل وتليفون الموظف |
| `groups_id` (مع `--groups`) | قسم الموظف |
| `otherserial` (رقم الجرد) | كود الجهاز Asset Tag |
| `serial` | السيريال |
| `users_id` / `contact` (مع `--user-map`) | الموظف اللي الجهاز معاه |
| `locations_id` (مع `--locations`) | مكان الجهاز |
| `states_id` (مع `--states`) | حالة الجهاز: In use → قيد الاستخدام، Stock → في المخزن، Under repair → تحت الصيانة، Retired → مستبعد |
| `computertypes_id` … (مع `--type-map`) | نوع الجهاز: Notebook → لابتوب، Desktop → كمبيوتر مكتبي، Switch/Router → جهاز شبكة |
| `buy_date` | تاريخ الشراء |
| `comment` | ملاحظات (النظام بيشيل HTML ويزود اسم المصنّع ورقم الجهاز في GLPI) |
| `name` + `content` + `date` + `closedate` (تذاكر) | تذكرة مقفولة بتاريخها ونصها ومقدّم الطلب |

#### د) لو اسم عمود مختلف

السكربت بيقولك الأعمدة اللي كان متوقعها واللي لقاها فعلًا، وبيرفض الملف بدل ما
يدخّل بيانات غلط:

```
foo.csv does not look like a GLPI Users export.
  expected at least 2 of: email, firstname, groups_id, is_active, ...
  found: id, name
  Fix: export again from GLPI with those columns, or rename the headers in the CSV.
```

الحل: إما تعيد التصدير من GLPI بالعمود الصح، أو تغيّر اسم العمود في الـ CSV
(مثلًا `user_email` → `email`).

#### هـ) التذاكر القديمة

اختر واحد من الاتنين:

1. **تسيبها في GLPI** كأرشيف (الأسهل)، وتستخدم النظام ده من أول يوم فيه بس.
2. **تصدّرها من GLPI وتستوردها** بـ `--tickets`: بتدخل كتذاكر **مقفولة** بتاريخها
   الأصلي وموضوعها ونصها ومقدّم الطلب، فمش بتزحم قائمة الشغّال. الأولوية بتتحط
   `low` افتراضيًا (تقدر تغيّرها بـ `--ticket-priority`)، والتصنيف `أخرى`.

اللي بيتستورد مرة ما بيتكررش: السكربت بيطابق الموضوع + تاريخ الإنشاء.

#### و) بعد الاستيراد

1. افتح صفحة **الموظفون** واتأكد إن العدد معقول.
2. افتح **الأجهزة** وشوف 3–4 أجهزة: النوع والحالة والمكان والموظف المسؤول.
3. افتح **لوحة المتابعة**: التذاكر القديمة لازم تكون مغلقة، فقائمة الشغّال تبدأ فاضية.
4. لو فيه صفوف ناقصة، صلّحها في الـ CSV واستورد تاني — بيتحدّث مش بيتكرر.

> **مافيش مزامنة أوتوماتيك بين النظامين.** الترحيل مرة واحدة، وبعدها النظام ده
> هو المصدر الوحيد. شغّل الاتنين مع بعض فترة قصيرة لو حابب تقارن، وبعد ما تتطمن
> اقفل GLPI أو سيبه أرشيف للقراءة بس.

---

## 6. الباك أب والاستعادة

### 6.1 الباك أب اليومي (cron)

على الـ VM:

```bash
sudo crontab -e
```

وحط السطر ده (بيفضل يشتغل كل يوم 2:15 صباحًا):

```cron
15 2 * * * cd /opt/it-helpdesk && docker compose exec -T helpdesk python backup_db.py >> /var/log/helpdesk-backup.log 2>&1
```

- كل نسخة اسمها فيه التاريخ والوقت: `helpdesk-20261220-021500.db`.
- النظام بيسيب **آخر 30 نسخة** ويمسح الأقدم لوحده.
- تتأكد إنه شغال: `tail -5 /var/log/helpdesk-backup.log` و `ls -lh /opt/it-helpdesk/backups`.

### 6.2 باك أب يدوي (قبل أي تغيير كبير)

```bash
cd /opt/it-helpdesk
docker compose exec helpdesk python backup_db.py
```

النسخ بيستخدم API بتاع SQLite، فآمن والنظام شغال.

### 6.3 الاستعادة

```bash
cd /opt/it-helpdesk
docker compose stop
cp backups/helpdesk-20261220-021500.db data/helpdesk.db
docker compose start
```

بعدها افتح النظام واتأكد إن التذاكر والأجهزة راجعة.

### 6.4 نسخة على جهاز تاني (مستحسن)

الباك أب على نفس الـ VM مش بيحميك من ضياع الداتاستور. انسخ فولدر `backups` كل فترة
على NAS أو على جهاز تاني:

```bash
rsync -av /opt/it-helpdesk/backups/ user@192.168.1.20:/backups/it-helpdesk/
```

---

## 7. التسطيب على Windows Server (بديل)

لو حبيت تشغّله على Windows Server بدل الـ Ubuntu VM:

1. انسخ فولدر المشروع على السيرفر، مثلًا `C:\ITHelpdesk`.
2. افتح **PowerShell كـ Administrator**.
3. شغّل:

   ```powershell
   cd C:\ITHelpdesk
   powershell -ExecutionPolicy Bypass -File .\deploy\windows\install.ps1
   ```

السكربت بيتأكد من Python (وينزّله بـ winget لو مش موجود)، يعمل `.venv`، ينزّل
المكتبات، يكتب `config.ini`، يعمل قاعدة بيانات فاضية + حساب أدمن، يفتح البورت في
الفايروول، يثبّت الخدمة `ITHelpdesk` (تشتغل أوتوماتيك مع البوت)، ويعمل مهمة الباك أب
اليومية الساعة 2:00.

الإدارة:

```powershell
Get-Service ITHelpdesk
Restart-Service ITHelpdesk
Stop-Service ITHelpdesk
```

لو تحميل WinSW (اللي بيحوّل التطبيق لخدمة) اتمنع من الشبكة، استخدم خطة Task
Scheduler بدلًا منه:

```powershell
.\deploy\windows\register-startup-task.ps1
```

- اللوجات في `C:\ITHelpdesk\logs\`.
- الباك أب في `C:\ITHelpdesk\backups\` (آخر 30 نسخة).
- باقي الخطوات (الحسابات، الاستيراد، الاستعادة) زي قسم 4 و5 و6، بس بمسارات ويندوز:
  `.\.venv\Scripts\python.exe` بدل `.venv/bin/python`.

---

## 8. لو نسيت باسورد الأدمن

```bash
# لينكس + Docker
docker compose exec helpdesk python init_db.py --reset-admin-password admin
```

```powershell
# ويندوز
.\.venv\Scripts\python.exe init_db.py --reset-admin-password admin
```

بيطبع باسورد جديد مرة واحدة.

---

## 9. تحديث النظام بعدين

1. خد باك أب يدوي (قسم 6.2).
2. انسخ ملفات المشروع الجديدة فوق القديمة (من غير `data/` و`backups/` و`config.ini`).
3. أعد البناء والتشغيل:

   ```bash
   cd /opt/it-helpdesk
   docker compose up -d --build
   ```

4. اتأكد إن الصفحة بتفتح وإن البيانات موجودة.

---

## 10. مشاكل شائعة

| المشكلة | الحل |
| --- | --- |
| الصفحة مش بتفتح من جهاز تاني | `ufw status` على الـ VM، والـ Port Group في ESXi، والـ IP الصح |
| `docker compose up` بيفشل | `docker compose logs` وشوف الرسالة؛ غالبًا البورت 8080 مستخدم: `sudo ss -lptn 'sport = :8080'` |
| الباسورد مش ظاهر في اللوج | `docker compose logs helpdesk \| grep -A3 "Admin account"`، أو اعمله من جديد بـ `init_db.py --reset-admin-password admin` |
| الاستيراد بيقول "missing column" | اسم العمود مكتوب غلط في الـ CSV — قارنه بالنماذج في `samples/` |
| نسيت أعمل مهمة الباك أب | قسم 6.1 (سطر cron)، أو `register-backup-task.ps1` على ويندوز |
| عايز بيانات ديمو للتجربة | `docker compose down -v` وبعدين شيل التعليق عن `DEMO_DATA: "1"` و`up` تاني — **بيمسح القاعدة** |
| بعد reboot الـ VM النظام واقف | `docker compose up -d`، واتأكد إن `restart: unless-stopped` موجود في الملف |

---

## 11. حدود النظام (بصراحة)

- مناسب لفريق IT صغير: **فنيين اتنين و70 موظف** على شبكة داخلية. الحجم ده مش مشكلة
  خالص مع SQLite.
- **مفيش إشعارات إيميل** ولا ربط بـ Active Directory: التذاكر بتتعمل من داخل النظام،
  والحسابات بتتعمل بأمر `manage_users.py`.
- **مفيش تعديل باسورد من داخل الواجهة**؛ الباسورد بيتغيّر بـ
  `manage_users.py --reset-password`.
- الـ SLA محسوب بالساعات من وقت إنشاء التذكرة، ومش محسوب على ساعات العمل الرسمية.
- **مفيش مزامنة أوتوماتيك مع GLPI** — الترحيل بيتم مرة واحدة بـ `import_glpi.py`
  (أو CSV عادي)، وبعدها النظام ده هو المصدر.
- النسخ الاحتياطي ملف واحد لكل نسخة، فلو القاعدة كبرت جدًا (مش متوقع في الحجم ده)
  ممكن نضغط النسخ أو ننقلها على مكان تاني.

---

الأوامر كلها موجودة كمان بالإنجليزي في `README.md` و`deploy/linux/README.md`
و`deploy/windows/README.md`.

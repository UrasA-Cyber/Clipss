# Clipss Pro

[![CI](https://github.com/UrasA-Cyber/Clipss/actions/workflows/ci.yml/badge.svg)](https://github.com/UrasA-Cyber/Clipss/actions/workflows/ci.yml)

Uzun videoyu **gerçekten** kliplere bölen, tamamen **kendi bilgisayarında** çalışan klip üretici.

Bağlantı yapıştır ya da dosya yükle → konuşma Whisper ile kelime kelime çözülür → en iyi anlar kanca/akış/değer/trend üzerinden puanlanır → FFmpeg ile altyazılı (istenirse altyazısız), sesi normalize edilmiş MP4 klipler üretilir. Varsayılan **12 klip**, en fazla **15**. Altyazı açıksa her klip için SRT; her iş için ZIP + transkript + sosyal metinler hazırlanır.

Demo verisi yoktur. Sonuç ekranındaki videolar diskteki gerçek dosyalardır.

![Clipss Pro arayüzü](docs/screenshot.jpg)

## Hızlı başlangıç

### Linux / macOS

```bash
git clone https://github.com/UrasA-Cyber/Clipss.git
cd Clipss
./run.sh
```

FFmpeg yoksa: `sudo apt install ffmpeg` (Debian/Ubuntu) veya `brew install ffmpeg` (macOS).

### Windows (PowerShell)

```powershell
git clone https://github.com/UrasA-Cyber/Clipss.git
cd Clipss
winget install --id Python.Python.3.12 -e
winget install --id Gyan.FFmpeg -e
```

Kurulumdan sonra **terminali kapatıp yeniden açın** (PATH güncellensin), sonra:

```powershell
.\run.ps1
```

PowerShell betiği engelliyorsa `run.bat` dosyasına çift tıklayın veya:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run.ps1
```

Tarayıcıda **http://127.0.0.1:8000** açılır. İlk çalıştırmada bağımlılıklar ve Whisper `small` modeli (~460 MB) bir kez indirilir; sonraki açılışlar saniyeler içinde başlar.

| Gereksinim | Not |
|---|---|
| Python 3.10+ | Windows'ta 3.12 önerilir; tüm paketlerin hazır wheel'i var |
| FFmpeg + ffprobe | Windows: `winget install Gyan.FFmpeg` (libass dahil) |
| 4+ çekirdek, 8 GB RAM | `small` model + 12 klip için önerilir |

Docker ile çalıştırmak için `docker compose up --build`.

> **Gizlilik:** Video, ses ve transkript cihazınızdan çıkmaz. Ücretli bir API zorunlu değildir; OpenAI anahtarı yalnızca isteğe bağlı yeniden sıralama içindir.

---

## 1. Ne var?

| Katman | Teknoloji | Görev |
|---|---|---|
| Arayüz | Vanilla HTML/CSS/JS | Form, canlı ilerleme, gerçek video oynatıcılar, sosyal metinler |
| API | FastAPI + Uvicorn | İş kuyruğu, dosya servisi, ZIP indirme |
| İndirme | yt-dlp | YouTube, TikTok, Instagram, X, Facebook, LinkedIn, Threads |
| Transkripsiyon | faster-whisper (CTranslate2) | Kelime zamanlı transkript, otomatik dil |
| Klip seçimi | Yerel sezgisel puanlama | Kanca, akış, değer, trend + ses enerjisi |
| Render | FFmpeg + libass | 9:16 / 16:9 / 1:1, ASS altyazı, loudnorm, H.264/AAC |
| Metin | Yerel şablonlar | X, LinkedIn ve bülten taslakları |

Ek olarak: kapak görseli (JPG), altyazı açıksa SRT, `transcript.txt`, `analysis.json`, `social.txt`, tümünü içeren `clipss.zip`.

---

## 2. Gereksinimler

- Linux, macOS veya **Windows 10/11** (Windows'ta PowerShell; WSL2 alternatif)
- Python **3.10+** (3.12–3.13 test edildi; Windows'ta 3.12 önerilir)
- **FFmpeg** (libass ve libx264 destekli)
- 4+ çekirdek CPU, 8 GB RAM önerilir
- Disk: kaynak videonun yaklaşık **0,4 katı** + model boyutu
- GPU zorunlu değil. CUDA varsa `CLIPSS_DEVICE=cuda` ile hızlanır.

FFmpeg kontrolü:

```bash
ffmpeg -version | head -1
ffmpeg -filters | grep -E "subtitles|ass"
```

Windows PowerShell karşılığı:

```powershell
ffmpeg -version | Select-Object -First 1
ffmpeg -hide_banner -filters | Select-String subtitles
```

---

## 3. Kurulum

```bash
cd Clipss        # zip'ten çıkardıysanız: cd Clipss

python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt

cp .env.example .env       # isteğe bağlı
./run.sh
```

`run.sh` sanal ortamı ve bağımlılıkları hazırlar, ardından sunucuyu başlatır:

```
http://127.0.0.1:8000
```

İlk analizde Whisper modeli indirilir (`small` ≈ 460 MB). Model `storage/models/` altında önbelleğe alınır; sonraki işlerde indirme olmaz.

Manuel çalıştırma:

```bash
cd backend
../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Windows (yerel kurulum)

Gerekenler:

```powershell
winget install --id Python.Python.3.12 -e
winget install --id Gyan.FFmpeg -e
```

Kurulumdan sonra **terminali kapatıp yeniden açın** (PATH güncellensin), sonra:

```powershell
cd Clipss
.\run.ps1
```

`run.ps1` sırasıyla Python sürümünü, FFmpeg/ffprobe varlığını ve libass desteğini kontrol eder; `.venv` yoksa oluşturur, bağımlılıkları kurar ve sunucuyu başlatır. Sonraki çalıştırmalarda hazır adımları atlar.

Takılırsan:

- `run.ps1 cannot be loaded because running scripts is disabled` → `Set-ExecutionPolicy -Scope Process Bypass` çalıştır ya da **`run.bat`** dosyasına çift tıkla.
- `ffmpeg bulunamadı` → terminali yeniden aç; `where.exe ffmpeg` ile yolu doğrula.
- `run.bat` aynı başlatıcıdır; sunucu kapanınca pencere açık kalır ki hata mesajını okuyabilesin.

Manuel PowerShell karşılığı:

```powershell
python -m venv .venv
.venv\Scripts\pip install -r backend\requirements.txt
Copy-Item .env.example .env    # isteğe bağlı
cd backend
..\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Çıktılar `storage\jobs\` altında, Whisper modeli `storage\models\` içinde tutulur. İlk kurulumda Windows Defender taraması açılışı birkaç saniye geciktirebilir.

### Docker

```bash
docker compose up --build
```

İlk açılışta Whisper modeli indirilir ve `clipss-data` hacminde tutulur. FFmpeg imajın içinde gelir. Port `8000`.

---

## 4. Kullanım

1. **Bağlantı yapıştır** veya **Dosya yükle** sekmesini seç.
2. Klip sayısını (1–15) ve istersen süre aralığını ayarla.
3. Çerçeve (9:16 / 16:9 / 1:1), altyazı (Pop / Kutulu / Sade / **Kapalı**), marka (Northside / Sunday / Atelier) ve yerleşim (bulanık zemin / kırp) seç.
4. **Çıkar** düğmesine bas. Dosya seçtiysen süre, tahmini işlem süresi ve elektrik maliyeti formda görünür.
5. Canlı ilerleme, aşama listesi ve işlem günlüğünü izle.
6. Sonuç ekranında:
   - her klibi tarayıcıda oynat,
   - MP4 (ve altyazı açıksa SRT) indir,
   - klibe tıkla → X / LinkedIn / Bülten metnini kopyala,
   - **ZIP indir** ile hepsini al.

Konuşma dili listesinde 35+ yaygın dil vardır; **Otomatik algıla** seçildiğinde Whisper videonun dilini kendisi bulur.

**Altyazı dili** ayrı bir seçenektir. `Kaynak dille aynı` bırakılırsa altyazı konuşulan dilde yazılır. Başka bir dil seçersen (ör. İngilizce video → Türkçe altyazı) altyazı cue'ları, klip başlığı ve sosyal metinler cihazında çalışan **NLLB-200** modeliyle çevrilir. Çeviri ilk seferde yaklaşık 620 MB model indirir, sonrasında tamamen çevrimdışıdır; ücretli API kullanmaz. Zamanlamalar korunur, klipler cümle ortasından bölünmez.

> Çeviri yalnızca metni değiştirir: klip seçimi, kesim noktaları ve ses orijinal videodan gelir.

İş kimliği tarayıcıda saklanır; sayfayı yenilesen bile devam eden iş kaldığı yerden gösterilir.

---

## 5. Ayarlar (`.env`)

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `CLIPSS_WHISPER_MODEL` | `small` | `tiny`, `base`, `small`, `medium`, `large-v3` |
| `CLIPSS_DEVICE` | `cpu` | `cpu` veya `cuda` |
| `CLIPSS_COMPUTE_TYPE` | `int8` | CPU: `int8`; GPU: `float16` |
| `CLIPSS_CPU_THREADS` | `0` | 0 = otomatik |
| `CLIPSS_MAX_CLIPS` | `15` | Üst sınır |
| `CLIPSS_DEFAULT_CLIPS` | `12` | Form varsayılanı |
| `CLIPSS_MAX_UPLOAD_MB` | `2048` | Yükleme sınırı |
| `CLIPSS_MAX_DURATION_SECONDS` | `10800` | 3 saat |
| `CLIPSS_RENDER_PRESET` | `veryfast` | x264 preset |
| `CLIPSS_RENDER_CRF` | `21` | Düşük = daha kaliteli/büyük |
| `CLIPSS_OUTPUT_SCALE` | `1.0` | `0.75` ile daha hızlı çıktı |
| `CLIPSS_KEEP_SOURCE` | `false` | Kaynağı iş sonrası sakla |
| `CLIPSS_COOKIES_FILE` | — | Giriş gerektiren videolar için çerez dosyası |
| `CLIPSS_OPENAI_API_KEY` | — | Opsiyonel LLM sıralaması |
| `CLIPSS_TRANSLATE_MODEL` | `JustFrederik/nllb-200-distilled-600M-ct2-int8` | Yerel altyazı çevirisi modeli (~620 MB, ilk seferde indirilir) |
| `CLIPSS_SERVER_COST_PER_HOUR_USD` | `0.24` | Maliyet hesabı için saat ücreti |

> **Hız / kalite dengesi:** `tiny` çok hızlı ama Türkçe'de hata yapar. `small` iyi bir varsayılan. `medium` belirgin şekilde daha iyi, yaklaşık 2,5× yavaş.

---

## 6. Klip seçimi nasıl çalışıyor?

1. Transkript kelime zamanlarına bölünür.
2. Adaylar **cümle başında** başlar ve **cümle sonunda** biter. Cümle sonu; nokta/soru/ünlem veya uzun bir duraklamadır. Virgülden sonraki kısa nefesler cümle sonu sayılmaz.
3. Transkript noktalama içermiyorsa, her 5 kelimede bir yedek başlangıç üretilir; bu parçalar yalnızca yeterli tam cümle yoksa kullanılır.
4. Her aday dört eksende puanlanır:
   - **Kanca** — soru, sayı, kuvvetli açılış kelimeleri, ilk cümle uzunluğu
   - **Akış** — süre, konuşma hızı, tamamlanmış cümle, enerji
   - **Değer** — öğretici kelimeler, sayılar, kelime çeşitliliği, kahkaha
   - **Trend** — ses enerjisi, dinamik aralık, ünlem/soru
5. Ses enerjisi 0,25 saniyelik pencerelerle WAV'dan hesaplanır (RMS + tepe + varyans).
6. Seçim sırası: **tam cümle → yalnızca sonu tam → yalnızca başı tam → parça**. Böylece istenen sayıyı doldurmak için cümle ortasından kesilmiş klip seçilmez.
7. Aynı konuşmanın tekrarı ve zaman çakışması ayıklanır.
8. Sonuçlar zamana göre sıralanır; ilk klip videonun başından olmak zorunda değildir. Her klipte `aligned.start` / `aligned.end` alanları cümlenin tam başlayıp bittiğini söyler.

İsteğe bağlı `CLIPSS_OPENAI_API_KEY` varsa en iyi 36 aday LLM'e gönderilir; başlık ve gerekçe de LLM'den gelir. Anahtar yoksa her şey yerelde kalır.

---

## 7. Maliyet

Yazılım maliyeti **0 ₺**: tüm bileşenler açık kaynak ve yerel.

Gerçek maliyet iki kalemden oluşur:

```
işlem süresi × sunucu saat ücreti  +  (varsa) LLM token ücreti
```

Örnek: 30 dakikalık video, 8 çekirdek CPU, `small` model → yaklaşık 20–45 dakika işlem (donanıma ve konuşma yoğunluğuna göre). `CLIPSS_SERVER_COST_PER_HOUR_USD=0.24` ile **≈ 0,08–0,18 $**. Sonuç ekranında gerçek işlem süresi ve hesaplanan maliyet gösterilir; dosya seçtiğinde formda ön tahmin de görünür.

İlk analizde model indirilir (`small` ≈ 460 MB). Yavaş bağlantıda ilk açılış uzun sürebilir; hızlı denemek için `CLIPSS_WHISPER_MODEL=tiny` (≈ 75 MB), kalite için `small` veya `medium` kullan.

Kendi bilgisayarında çalıştırıyorsan tek maliyet elektriktir (ekran kartı/CPU yükü). API, kredi, abonelik yok.

---

## 8. API

| Metot | Yol | Açıklama |
|---|---|---|
| `GET` | `/api/health` | FFmpeg, Whisper, yt-dlp ve LLM durumu |
| `GET` | `/api/config` | Varsayılanlar ve sınırlar |
| `POST` | `/api/jobs` | `multipart/form-data`: `file` **veya** `url` + `options` JSON |
| `GET` | `/api/jobs` | Son işler |
| `GET` | `/api/jobs/{id}` | Durum, aşama, ilerleme, loglar, sonuç |
| `POST` | `/api/jobs/{id}/cancel` | İptal isteği |
| `GET` | `/api/jobs/{id}/clips/{file}` | MP4 |
| `GET` | `/api/jobs/{id}/thumbs/{file}` | Kapak JPG |
| `GET` | `/api/jobs/{id}/subtitles/{file}` | SRT |
| `GET` | `/api/jobs/{id}/transcript` | Transkript |
| `GET` | `/api/jobs/{id}/download` | ZIP |
| `POST` | `/api/analyze` | Bloklayan kolaylık ucu (script/test) |

Örnek:

```bash
curl -X POST http://127.0.0.1:8000/api/jobs \
  -F "file=@bolum.mp4" \
  -F 'options={"clip_count":12,"min_duration":15,"max_duration":45,"aspect":"9:16","subtitle_style":"pop","brand":"northside","language":"auto","subtitle_language":"source"}'

curl http://127.0.0.1:8000/api/jobs/JOB_ID
curl -O http://127.0.0.1:8000/api/jobs/JOB_ID/download
```

`options` alanları: `clip_count`, `min_duration`, `max_duration`, `aspect`, `subtitle_style` (`pop`, `boxed`, `clean`, `none`), `brand`, `layout`, `language`, `subtitle_language`. `none` altyazıyı tamamen kapatır; MP4’e yazı yakılmaz ve SRT üretilmez. `subtitle_language` `source` (varsayılan, konuşulan dil) veya `tr`, `en`, `de` gibi bir hedef dildir; kaynaktan farklıysa altyazı yerel NLLB modeliyle çevrilir. Desteklenmeyen kodlar sessizce `source`a düşer.

---

## 9. Klasör yapısı

```
Clipss/
├── backend/
│   ├── app/
│   │   ├── main.py        # FastAPI uçları
│   │   ├── pipeline.py    # indir → ses → transkript → seçim → render → zip
│   │   ├── highlights.py  # aday üretimi ve puanlama
│   │   ├── subtitles.py   # ASS/SRT üretimi, Türkçe büyük harf
│   │   ├── social.py      # X / LinkedIn / bülten metinleri
│   │   ├── state.py       # kalıcı iş kayıtları
│   │   ├── stdio.py       # terminal kapansa da çalışan log akışı
│   │   └── config.py      # .env ayarları
│   ├── assets/fonts/      # Archivo Black + Manrope (OFL)
│   └── requirements.txt
├── frontend/
│   ├── index.html
│   └── assets/{styles.css,app.js,favicon.svg}
├── storage/               # işler, modeller, çıktılar (git'e girmez)
├── testdata/              # geliştirme testleri (pakete dahil değil)
├── docker-compose.yml
├── Dockerfile
├── .env.example
├── run.sh                 # Linux / macOS
├── run.ps1                # Windows (PowerShell)
├── run.bat                # Windows (çift tık)
└── README.md
```

Her iş `storage/jobs/<id>/` altında:

```
source/            # indirilen/yüklenen video (iş sonunda silinir)
work/audio.wav     # 16 kHz mono
clips/*.mp4|srt|jpg
transcript.txt
analysis.json
social.txt
exports/clipss.zip
job.json
```

---

## 10. Sorun giderme

**Whisper modeli yüklenemiyor**
```bash
.venv/bin/pip install -U faster-whisper av requests
```
İlk indirme için internet gerekir. Kurumsal proxy varsa `HTTPS_PROXY` ayarla.

**"Ses akışı bulunamadı"**
Video sessiz. Klip üretimi için konuşma gerekir.

**"Videoda konuşma bulunamadı"**
Müzik/efekt ağırlıklı içerik. `vad_filter` konuşma olmayan bölümleri atar.

**Bağlantı indirilemiyor**
Video herkese açık olmayabilir. Tarayıcı çerezlerini Netscape formatında kaydedip `CLIPSS_COOKIES_FILE` ile göster. Alternatif: dosya yükle.

Sunucu bir terminalden başlatılıp terminal kapatıldıysa eski sürümlerde `[Errno 5] Input/output error` görülebiliyordu. Artık sunucu stdout/stderr akışını `storage/logs/` altına taşır ve indirme çıktısını iş klasöründeki `download.log` dosyasına yazar; arka planda çalışan işler terminal kapansa da devam eder. Sunucuyu yine de kalıcı bir log ile başlatmak en sağlıklısı:

```bash
nohup ./run.sh >> /tmp/clipss-pro.log 2>&1 &
```

**Render çok yavaş**
`CLIPSS_RENDER_PRESET=ultrafast`, `CLIPSS_OUTPUT_SCALE=0.75`, `CLIPSS_WHISPER_MODEL=small`/`base` dene. GPU varsa `CLIPSS_DEVICE=cuda`, `CLIPSS_COMPUTE_TYPE=float16`.

**Türkçe altyazıda büyük harf sorunu**
`subtitles.py` içindeki `tr_upper()` i/ı dönüşümünü doğru yapar; `Pop` stili yalnızca dil Türkçe ise bu dönüşümü kullanır, diğer dillerde normal büyük harfe geçer. `Archivo Black` ve `Manrope` fontları `backend/assets/fonts/` içinde gelir; `CLIPSS_FONTS` ile başka bir klasör gösterebilirsin.

**Port dolu**
`CLIPSS_PORT=8010 ./run.sh`

**Windows'ta betik çalışmıyor**
PowerShell indirilen `.ps1` dosyalarını varsayılan olarak engeller:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\run.ps1
```

veya `run.bat` dosyasına çift tıkla. Kalıcı çözüm için: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

**Windows'ta Türkçe karakterler bozuk**
`run.ps1` `PYTHONUTF8=1` ve UTF-8 konsol kodlamasını ayarlar. Yine bozuksa PowerShell'de `chcp 65001` çalıştır.

**Windows'ta altyazı yakılmıyor**
`ffmpeg -hide_banner -filters | Select-String subtitles` çıktısı boşsa derlemede libass yok. `winget install --id Gyan.FFmpeg -e` ile "full" sürümü kur.

---

## 11. Üretim notları

- Varsayılan olarak tek işçi çalışır (`CLIPSS_MAX_WORKERS=1`) çünkü Whisper ve x264 CPU'yu doyurur.
- İşler `job.json` olarak kalıcıdır; sunucu yeniden başlarsa yarım işler "kesildi" olarak işaretlenir.
- Dosya servis uçları yol kaçışına karşı `resolve()` ile kontrol edilir.
- Büyük ölçek için: kuyruğu Redis/Celery'ye taşı, depolamayı S3'e al, FFmpeg'i ayrı worker'larda çalıştır, ön yüzü CDN'den ver.
- Ters proxy (nginx/Caddy) arkasında `--proxy-headers` ve HTTPS kullan.
- Üretimde `CLIPSS_CORS_ORIGINS` değerini `*` yerine kendi alan adınla sınırla.

---

## 12. Lisans

Bu depo herkese açıktır: kaynak kodu incelemek ve **kendi bilgisayarınızda kişisel kullanım için** klonlayıp çalıştırmak serbesttir. Ayrı bir lisans verilmediği için kodu yeniden yayınlamak, kendi ürününüz olarak dağıtmak veya ticari bir hizmette sunmak için yazılı izin gerekir.

Kullanılan açık kaynak bileşenler kendi lisanslarına tabidir:

- FFmpeg — LGPL/GPL (derleme seçeneklerine göre)
- faster-whisper — MIT
- CTranslate2 — MIT
- yt-dlp — Unlicense
- FastAPI — MIT

Whisper model ağırlıkları OpenAI tarafından MIT lisansıyla yayınlanmıştır.

**Üçüncü taraf platformlar:** Bağlantıdan indirme özelliği yt-dlp kullanır. İndirdiğiniz içeriğin kullanım koşulları ilgili platforma aittir; herkese açık bir serviste kullanmadan önce o platformun şartlarını kontrol edin.

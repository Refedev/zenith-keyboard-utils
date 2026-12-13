# ZENITH PRO Keyboard Utils — Analog HID Monitör, x360ce Xbox 360 Emülatörü & MIDI Kontrolcü

**ZENITH PRO** (`ry5088_sg8948f_dm_8k_002`) manyetik Hall-Effect klavye için tersine mühendislik ile geliştirilmiş, **resmî sürücüye (`iot_driver.exe`) veya ek Python paketine ihtiyaç duymayan** hepsi bir arada analog araç takımı:

1. **Xbox 360 Gamepad Emülatörü (`x360ce` Stili)** — Analog joystickler, kademeli tetikler (`LT/RT`), özel tepki eğrileri, SOCD ve gerçek `ViGEmBus` sanal Xbox 360 kontrolcüsü.
2. **Ekspresif MIDI Kontrolcü & Synth** — Tuş basım hızından **Velocity**, basılı tuttukça **Polyphonic Aftertouch / Channel Pressure**, **Analog MIDI CC Fader**'lar, **Pitch Bend**, `loopMIDI` (FL Studio, Ableton Live, Reaper) ve yerleşik tarayıcı WebAudio Synth.
3. **75% Manyetik Klavye Sensör Monitörü** — 85 tuşluk canlı basım derinliği (`0.00–3.60 mm`) haritası, ham Hall ADC verisi, gerçek zamanlı osiloskop ve harici uygulamalar için HTTP/SSE API.

---

## Ekran Görüntüleri

### 1. Xbox 360 Gamepad Emülatörü (`x360ce`)
![Xbox 360 Gamepad Emülatörü](docs/screenshots/xbox-emulator.png)

### 2. Ekspresif MIDI Kontrolcü & Synth
![Expressive MIDI Kontrolcü & Synth](docs/screenshots/midi-controller.png)

### 3. 75% Manyetik Klavye Sensör Monitörü
![75% Manyetik Klavye Sensör Monitörü](docs/screenshots/keyboard-monitor.png)

---

## Hızlı Başlangıç

Sadece **Windows 10/11** ve **Python 3.10+** yeterlidir (harici `pip` paketi gerekmez):

```bash
git clone https://github.com/Refedev/zenith-keyboard-utils.git
cd zenith-keyboard-utils
python server.py
```

Sunucu başladığında tarayıcıda otomatik olarak **`http://127.0.0.1:8765`** açılır.

> Terminal üzerinden sade bir görünüm için: `python cli_monitor.py`

---

## Özellikler

### 1. Xbox 360 Emülatörü (`x360ce` Benzeri)
* **25 Xbox 360 Kontrolünün Tamamı:** `LS (↑/↓/←/→/L3)`, `RS (↑/↓/←/→/R3)`, `LT`, `RT`, `A/B/X/Y`, `LB/RB`, `D-Pad`, `Back`, `Start`, `Xbox Guide`.
* **Canlı Tuş Yakalama (`Tuşa Bas`):** İlgili kontrolün yanındaki `Tuşa Bas` butonuna basıp klavyeden tuşa bastığınızda fiziksel matris indeksi otomatik atanır.
* **Etkileşimli Tepki Eğrisi Editörü:** `Ölü Bölge (Deadzone mm)`, `Tam Basım (Saturation mm)`, `Anti-Deadzone (%)`, `Maks. Çıkış (%)`, `Gamma`, `Yumuşatma (Smoothing %)`, hazır eğriler (`Doğrusal`, `Yarış/Yumuşak`, `Agresif`, `S-Eğrisi`) ve grafikte **fare ile sürüklenebilir 2 özel eğri noktası**.
* **Stick & Buton Özelleştirme:** 4 farklı `SOCD` modu (`Analog Fark`, `Son Basılan`, `Derin Basılan`, `Nötr`), `Dairesel Sınır (Clamp)`, `X/Y Ters Çevirme` ve buton bazlı tetikleme noktası (`Actuation mm` + histerezis).
* **Çakışma Önleme (`F12`):** `Atanan Tuşları Engelle` açıkken `WH_KEYBOARD_LL` kancası oyunlarda klavye+gamepad çakışmasını önler; `F12` ile her an açıp kapatılabilir (`Esc`, `F12`, `Win`, `Delete` asla engellenmez).
* **Sanal Sürücü (`ViGEmBus`):** Oyunların sanal kontrolcüyü donanım olarak görmesi için arayüzdeki **"ViGEmBus Sürücüsünü Kur (UAC)"** butonunu veya [install_vigembus.ps1](install_vigembus.ps1) betiğini kullanabilirsiniz.

### 2. Ekspresif MIDI Kontrolcü & Synth
* **Gerçek Hız Tabanlı Velocity (`1–127`):** Her tuşun `0.25 mm` ön-tetiklemeden `1.60 mm` tetikleme noktasına geçiş hızı (`mm/s`) ölçülerek piyano/davul vuruş sertliği hesaplanır (`Doğrusal`, `Yumuşak`, `Sert`, `Sabit` eğriler).
* **Polyphonic Aftertouch & Channel Pressure:** Nota çalarken tuşa daha derine bastırdıkça (`1.80–3.50 mm`) sürekli basınç verisi üretilir.
* **Analog MIDI CC Fader'lar & Pitch Bend:** Herhangi bir tuşu `CC 1 (Mod Wheel)`, `CC 64 (Sustain)`, `CC 74 (Filter Cutoff)`, `CC 11 (Expression)` gibi analog kontrollere veya sürekli Pitch Bend (`-8192..+8191`) tekerine atayabilirsiniz.
* **Hazır Şablonlar:** `Piyano (2 Oktav · DAW QWERTY)`, `GM Davul Padleri (Kanal 10)` ve `Analog CC Mikser (8 Fader)`.
* **DAW Bağlantısı (`loopMIDI`) + Tarayıcı Synth:** Windows dahili `Microsoft GS Wavetable Synth` ve WebAudio Synth kurulumsuz çalışır. FL Studio / Ableton Live / Reaper / Cubase bağlantısı için arayüzdeki **"loopMIDI Kur (DAW)"** butonunu (veya [install_loopmidi.ps1](install_loopmidi.ps1)) kullanıp sanal bir port açmanız yeterlidir.

### 3. Tersine Mühendislik ile Çıkarılan HID Protokolü

| Parametre | Değer |
| :--- | :--- |
| Dahili Model | `ry5088_sg8948f_dm_8k_002` (75% · 85 tuş: 82 manyetik switch + 3 knob) |
| USB Kimliği | `VID = 0x3151` (`12625`), `PID = 0x502D` (`20525`) |
| HID Feature Arayüzü | `UsagePage = 0xFFFF`, `Usage = 0x0002`, `FeatureReportByteLength = 65` |
| Checksum (`BIT7`) | `pkt[8] = (255 - (sum(pkt[1:8]) & 0xFF)) & 0xFF` |
| Firmware (`0x8F`) | `resp[1:3]` (`uint16LE`) |
| Canlı Basım Mesafesi (`0xE5 0xFE 0x01 <page>`) | `page = 0..2` → `96 × uint16LE` (`0..360` = `0.00..3.60 mm`) |
| Ham Hall ADC (`0xE5 0xFF 0x01 <page>`) | `page = 0..2` → `96 × uint16LE` ham sensör değeri |

> `0xE5` Feature polling yöntemi normal klavye yazımını devre dışı bırakmaz ve resmî `iot_driver.exe` servisi kapalıyken bile ~`300 Hz` hıza kadar okuma yapabilir.

---

## Harici Uygulama & API Entegrasyonu

### Python ile Doğrudan Okuma
```python
from zenith_hid import ZenithProKeyboard

with ZenithProKeyboard() as kb:
    for key in kb.read_keys(include_hall=True):
        if key["travel_mm"] > 0.02:
            print(f"{key['label']}: {key['travel_mm']:.2f} mm (Hall ADC: {key['hall_adc']})")
```

### HTTP / SSE API (CORS Açık)
* `GET /api/layout` — 85 tuşluk fiziksel koordinat ve matris haritası
* `GET /api/state` — Anlık klavye derinliği, Xbox 360 raporu ve MIDI durumu
* `GET /api/stream` — Canlı SSE (`text/event-stream`) akışı
* `GET /api/gamepad/config` · `PUT /api/gamepad/profile` · `POST /api/gamepad/settings`
* `GET /api/midi/config` · `PUT /api/midi/config` · `POST /api/midi/preset` · `POST /api/midi/panic`

---

## Dosya Yapısı

* [zenith_hid.py](zenith_hid.py) — Sıfır bağımlılıklı Win32 HID okuyucu ve 85 tuşluk matris haritası
* [vigem_x360.py](vigem_x360.py) & `bin/ViGEmClient.dll` — Doğrudan `ViGEmClient.dll` sanal Xbox 360 kontrolcü arayüzü
* [gamepad_engine.py](gamepad_engine.py) — x360ce eğrileri, SOCD, histerezis ve profil yönetimi
* [midi_engine.py](midi_engine.py) — WinMM MIDI Out, hız tabanlı Velocity, Polyphonic Aftertouch, CC & Pitch Bend motoru
* [key_suppressor.py](key_suppressor.py) — İsteğe bağlı `WH_KEYBOARD_LL` tuş bastırıcı ve `F12` acil kısayolu
* [server.py](server.py) — Arka plan HID + Xbox + MIDI döngüsü ve HTTP/SSE sunucusu
* [index.html](index.html) — 3 sekmeli çevrimdışı web stüdyosu
* [cli_monitor.py](cli_monitor.py) — Terminal analog sinyal izleyicisi
* [install_vigembus.ps1](install_vigembus.ps1) · [install_loopmidi.ps1](install_loopmidi.ps1) — Tek tık sürücü kurulum betikleri

---

## Lisans & Teşekkür
* Sanal Xbox 360 emülasyonu için [Nefarius ViGEmClient](https://github.com/nefarius/ViGEmClient) (`MIT` / `BSD-3-Clause`) bileşenini kullanır.
* Sanal MIDI yönlendirme için [Tobias Erichsen loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html) ile uyumludur.

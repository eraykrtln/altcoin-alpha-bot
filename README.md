# 🤖 Altcoin Alpha Bot

Günlük minimum **%5 kar hedefli** otomatik kripto para alım-satım botu. Paper trading (simüle işlem) — gerçek para kullanmaz.

![Python](https://img.shields.io/badge/Python-3.8+-blue?logo=python)
![Flask](https://img.shields.io/badge/Flask-2.0+-green?logo=flask)
![License](https://img.shields.io/badge/License-MIT-yellow)

---

## 📸 Ekran Görüntüleri

### Bot Kontrol Paneli
- Gerçek zamanlı portföy takibi
- Günlük P&L çubuğu
- Bot günlüğü (canlı)
- Sonraki tarama geri sayımı

### Portföy
- Açık pozisyonlar (Maliyet / Değer / Kar-Zarar)
- Gerçekleşen + Kağıt kar ayrımı

### İşlem Geçmişi
- Tüm alım/satımlar
- Win rate, en iyi/kötü işlem özeti

---

## 🚀 Kurulum

```bash
# 1. Repoyu klonla
git clone https://github.com/eraykrtln/altcoin-alpha-bot.git
cd altcoin-alpha-bot

# 2. Bağımlılıkları yükle
pip install flask requests

# 3. Çalıştır
python altcoin_alpha_trader.py
```

Tarayıcıda aç: **http://localhost:5000**

---

## ⚙️ Ayarlar

`altcoin_alpha_trader.py` dosyasının üstündeki CONFIG bölümünden değiştirebilirsin:

| Ayar | Varsayılan | Açıklama |
|------|-----------|----------|
| `STARTING_BALANCE` | $500 | Başlangıç bakiyesi |
| `DAILY_TARGET_PCT` | %5 | Günlük minimum kar hedefi |
| `BOT_INTERVAL` | 30sn | Tarama sıklığı |
| `STOP_LOSS_PCT` | %0.8 | Pozisyon stop-loss |
| `TAKE_PROFIT_PCT` | %1.0 | Pozisyon take-profit |
| `MAX_SINGLE_TRADE` | $50 | Tek işlem maksimum tutarı |
| `MAX_POSITIONS` | 5 | Eş zamanlı maksimum pozisyon |

---

## 📡 Veri Kaynakları

Bot aşağıdaki sırayla veri çeker, biri çalışmazsa diğerine geçer:

1. **Binance** — Birincil kaynak (gerçek zamanlı)
2. **CoinGecko** — Yedek kaynak
3. **Simüle** — Offline modda sahte veri

---

## 🧠 Teknik Analiz

Her coin için şu göstergeler hesaplanır:

- **RSI** (14) — Aşırı alım/satım tespiti
- **MACD** — Momentum göstergesi
- **Bollinger Bantları** — Fiyat kanalı konumu
- **Hacim Skoru** — Hacim/piyasa değeri oranı

Tüm göstergeler **-100 ile +100** arasında bir "skor" üretir. Skor > 8 ise **BUY** sinyali.

---

## 🔄 Bot Mantığı

```
Her 30 saniyede bir:
  1. Portföy değerini hesapla
  2. Günlük %5 hedefi aşıldıysa → kar al, devam et
  3. Günlük %-8 limitine düşüldüyse → tüm pozisyonları kapat, dur
  4. Her pozisyonu SL/TP için kontrol et
  5. Yeni BUY sinyallerini tara
  6. Max 2 yeni alım yap (max 5 pozisyon)
  7. 30sn bekle, tekrar et
```

---

## 🛡️ Risk Yönetimi

- ✅ Pozisyon başına maksimum $50
- ✅ Toplam 5 pozisyon limiti
- ✅ %0.8 stop-loss (pozisyon bazlı)
- ✅ %1.0 take-profit (pozisyon bazlı)
- ✅ Günlük %-8 toplam stop-loss
- ✅ Aynı coin'e çift alım yapılmaz

---

## 📋 API Endpoint'leri

| Endpoint | Method | Açıklama |
|----------|--------|----------|
| `/api/bot/status` | GET | Bot durumu, metrikler, log |
| `/api/bot/start` | POST | Botu başlat |
| `/api/bot/stop` | POST | Botu durdur |
| `/api/bot/reset` | POST | $500'e sıfırla |
| `/api/bot/new-day` | POST | Günlük hedefi sıfırla |
| `/api/portfolio` | GET | Portföy ve işlem geçmişi |
| `/api/coins` | GET | Piyasa verisi + AI analiz |

---

## ⚠️ Önemli Uyarı

Bu proje **eğitim amaçlıdır**. Gerçek para kullanmaz (paper trading). Kripto para piyasası yüksek risk içerir. Hiçbir şey finansal tavsiye değildir.

---

## 📄 Lisans

MIT License — dilediğin gibi kullanabilirsin.

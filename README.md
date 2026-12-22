# Musiqa-bot1

## Render'da deploy qilish

1. Render'da yangi **Web Service** yarating va bu repository'ni ulang.
2. Build command: `pip install -r requirements.txt`
3. Start command: `python bot.py`
4. Environment sahifasida `TELEGRAM_BOT_TOKEN` kalitiga bot tokenini kiriting.
5. Service'ni redeploy qiling.

Render `PORT` environment variable'ini avtomatik beradi. Bot health-check uchun
`0.0.0.0:$PORT` manzilida HTTP server ishga tushiradi.

Lokal ishga tushirish uchun `.env.example` faylini `.env` nomiga nusxalang va
`TELEGRAM_BOT_TOKEN` qiymatini bot tokeniga almashtiring. `.env` fayli Git'ga
qo'shilmaydi.
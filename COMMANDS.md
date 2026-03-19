# Bot Commands

Короткий файл со всеми основными командами для повседневной работы с проектом.

## 1. Открыть проект

```bash
cd /Users/estellar/telegram-calc-bot
```

Если нужно открыть проект в VS Code:

```bash
cd /Users/estellar/telegram-calc-bot
code .
```

## 2. Первый запуск на новой машине

```bash
cd /Users/estellar/telegram-calc-bot
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

После этого заполните `.env` своими значениями.

Важно: `cp .env.example .env` нужно делать только один раз, когда `.env` еще не создан.

## 3. Активировать виртуальное окружение

```bash
cd /Users/estellar/telegram-calc-bot
source .venv/bin/activate
```

## 4. Запустить бота в polling-режиме

```bash
cd /Users/estellar/telegram-calc-bot
source .venv/bin/activate
python main.py
```

## 5. Запустить бота без активации `.venv`

```bash
cd /Users/estellar/telegram-calc-bot
.venv/bin/python main.py
```

## 6. Запустить бота в webhook-режиме

Перед запуском укажи в `.env`:

```env
RUN_MODE=webhook
WEBHOOK_BASE_URL=https://your-domain.example
WEBHOOK_PATH=/webhook
WEBHOOK_HOST=0.0.0.0
WEBHOOK_PORT=8080
WEBHOOK_SECRET_TOKEN=your-secret-token
```

Потом запускай:

```bash
cd /Users/estellar/telegram-calc-bot
source .venv/bin/activate
python main.py
```

## 7. Остановить бота

В терминале, где запущен бот:

```text
Ctrl + C
```

## 8. Проверить версию Python

```bash
cd /Users/estellar/telegram-calc-bot
source .venv/bin/activate
python --version
```

Ожидается `Python 3.11.x`.

## 9. Переустановить зависимости

```bash
cd /Users/estellar/telegram-calc-bot
source .venv/bin/activate
pip install -r requirements.txt
```

## 10. Проверить, что код компилируется

```bash
cd /Users/estellar/telegram-calc-bot
env PYTHONPYCACHEPREFIX=/tmp/pycache .venv/bin/python -m py_compile main.py
```

## 11. Посмотреть логи в реальном времени

Если в `.env` указан `LOG_FILE`, например:

```env
LOG_FILE=bot.log
```

то смотреть логи можно так:

```bash
cd /Users/estellar/telegram-calc-bot
tail -f bot.log
```

## 12. Запустить тесты

```bash
cd /Users/estellar/telegram-calc-bot
source .venv/bin/activate
python -m unittest discover -s tests -v
```

## 13. Проверить конфигурацию без запуска бота

```bash
cd /Users/estellar/telegram-calc-bot
source .venv/bin/activate
python main.py --self-test
```

Эта команда проверяет:

- загрузку `.env`
- наличие `credentials.json`
- доступ к Telegram Bot API
- доступ к Google Sheets
- режим запуска: `polling` или `webhook`

## 14. Проверить бота в Telegram

В любом чате Telegram:

```text
@your_bot 2300
@your_bot 2500 грн
@your_bot 1000 tl
@your_bot 2000 x3
@your_bot del12
@your_bot deluxe 12m x2
@your_bot del3tl
@your_bot deluxe 12m tl x2
@your_bot ea1m
@your_bot del12 x2 + 500
@your_bot del3tl x2 + 1000 tl
@your_bot 2+2
@your_bot (2+3)*4
```

## 15. Если бот не запускается

Проверить, что вы в папке проекта:

```bash
pwd
```

Проверить, что `.venv` существует:

```bash
ls -la .venv
```

Проверить, что `.env` существует:

```bash
ls -la .env
```

Проверить, что `credentials.json` существует:

```bash
ls -la credentials.json
```

## 16. Самый частый сценарий на каждый день

```bash
cd /Users/estellar/telegram-calc-bot
source .venv/bin/activate
python main.py
```

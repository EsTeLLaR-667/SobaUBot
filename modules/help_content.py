HELP_QUERY_ALIASES = {
    "help",
    "помощь",
    "хуй не за горами",
}

HELP_ARTICLE_TITLE = "Помощь"
HELP_ARTICLE_DESCRIPTION = "Примеры команд и правила использования"

HELP_MESSAGE_TEXT = """Как пользоваться ботом:

1. В любом чате Telegram напишите:
@SobaUBot запрос

2. Если нужен украинский расчет:
@SobaUBot ua del12
@SobaUBot ua del12+ea12+1000
@SobaUBot ua del12 x3
@SobaUBot ua rub del12+ea12+1000

3. Если нужен турецкий расчет:
@SobaUBot tl del12
@SobaUBot tl del12+ea12+1000
@SobaUBot tl del12 x3
@SobaUBot tl rub del12+ea12+1000

4. Если нужен новый аккаунт:
@SobaUBot ua del12+acc
@SobaUBot tl del12+acc
@SobaUBot ua rub del12+acc

Важно:
ua = весь запрос считается как Украина
tl = весь запрос считается как Турция
rub = итог считается в рублях
позиции в запросе разделяются через +
в одном запросе нельзя смешивать Украину и Турцию"""


def normalize_help_query(text: str) -> str:
    return " ".join(text.strip().lower().split())


def is_help_query(text: str) -> bool:
    return normalize_help_query(text) in HELP_QUERY_ALIASES

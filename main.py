import os
import time
import logging
from typing import Any

import requests

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("ege-bot")

BOT_TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("API_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("Bothost did not provide BOT_TOKEN. Check that the Telegram token was entered in the bot settings.")

TG_API = f"https://api.telegram.org/bot{BOT_TOKEN}"
FIPI_URL = "https://ege.fipi.ru/bank/questions.php"
MATH_PROJECT = "AC437B34557F88EA4115D2F374B0A07B"

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (compatible; EGEStudyBot/0.1; +https://ege.fipi.ru/)"
})


def tg(method: str, payload: dict[str, Any] | None = None, timeout: int = 65) -> Any:
    response = session.post(f"{TG_API}/{method}", json=payload or {}, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram API error: {data}")
    return data.get("result")


def send(chat_id: int, text: str) -> None:
    # Telegram text messages are limited to 4096 characters.
    tg("sendMessage", {"chat_id": chat_id, "text": text[:4000]}, timeout=20)


def test_fipi(chat_id: int) -> None:
    send(chat_id, "Проверяю доступ к открытому банку ФИПИ из хостинга. Это может занять до 15 секунд…")
    params = {
        "proj": MATH_PROJECT,
        "page": "0",
        "pagesize": "20",
        "init_filter_themes": "1",
    }
    started = time.monotonic()
    try:
        response = session.get(FIPI_URL, params=params, timeout=(5, 15), allow_redirects=True)
        elapsed = round(time.monotonic() - started, 2)
        content_type = response.headers.get("content-type", "не указан")
        body = response.text[:5000]

        if response.status_code == 200 and len(response.content) > 0:
            # This is only a network/endpoint test; it does not copy or republish the task bank.
            lowered = body.lower()
            if "captcha" in lowered or "проверка" in lowered and "браузер" in lowered:
                message = (
                    "ФИПИ ответил, но вместо банка, похоже, показал защитную проверку.\n"
                    f"HTTP: {response.status_code}; время: {elapsed} с; тип: {content_type}; "
                    f"размер: {len(response.content)} байт.\n"
                    "Поиск заданий пока не считаем работающим."
                )
            else:
                message = (
                    "ФИПИ доступен из хостинга: получен HTTP 200.\n"
                    f"Время ответа: {elapsed} с.\nТип ответа: {content_type}.\n"
                    f"Размер ответа: {len(response.content)} байт.\n\n"
                    "Это подтверждает сетевую доступность адреса, но ещё не подтверждает, "
                    "что HTML корректно разобран на отдельные задания. Следующий этап — проверить структуру ответа."
                )
        else:
            message = (
                "ФИПИ ответил, но не успешным статусом.\n"
                f"HTTP: {response.status_code}; время: {elapsed} с; тип: {content_type}.\n"
                "Поиск заданий пока не считаем работающим."
            )
        send(chat_id, message)
        log.info("FIPI test status=%s seconds=%s bytes=%s", response.status_code, elapsed, len(response.content))
    except requests.exceptions.Timeout:
        elapsed = round(time.monotonic() - started, 2)
        send(chat_id, f"ФИПИ не ответил за отведённое время ({elapsed} с). Значит, этот хостинг пока не подходит для прямого доступа к банку.")
        log.warning("FIPI timeout after %s seconds", elapsed)
    except requests.exceptions.RequestException as exc:
        elapsed = round(time.monotonic() - started, 2)
        send(chat_id, f"Не удалось подключиться к ФИПИ. Время: {elapsed} с. Тип ошибки: {type(exc).__name__}.\nПодробности: {str(exc)[:700]}")
        log.exception("FIPI request failed")


def handle_message(message: dict[str, Any]) -> None:
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    text = (message.get("text") or "").strip()
    if not chat_id or not text:
        return

    if text in ("/start", "/start@ege_test"):
        send(chat_id,
             "Тестовый бот ЕГЭ запущен.\n\n"
             "Команды:\n"
             "/ping — проверить работу бота\n"
             "/testfipi — проверить доступ к открытому банку ФИПИ\n\n"
             "Пока это только проверка соединения, задания он ещё не выдаёт.")
    elif text.startswith("/ping"):
        send(chat_id, "Бот работает. Хостинг отвечает, Long Polling активен.")
    elif text.startswith("/testfipi"):
        test_fipi(chat_id)
    else:
        send(chat_id, "Пока доступны команды /ping и /testfipi.")


def main() -> None:
    log.info("Starting EGE connectivity test bot")
    offset = None
    backoff = 2
    while True:
        try:
            payload: dict[str, Any] = {"timeout": 50, "allowed_updates": ["message"]}
            if offset is not None:
                payload["offset"] = offset
            updates = tg("getUpdates", payload, timeout=65) or []
            backoff = 2
            for update in updates:
                offset = update["update_id"] + 1
                message = update.get("message")
                if message:
                    try:
                        handle_message(message)
                    except Exception:
                        log.exception("Failed to process update %s", update.get("update_id"))
        except KeyboardInterrupt:
            log.info("Stopping bot")
            break
        except Exception:
            log.exception("Polling error; retrying in %s seconds", backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, 30)


if __name__ == "__main__":
    main()

from __future__ import annotations

import logging
import queue
import os
import threading
import time
from html import escape

import requests

from ..models import EditionResult


class TelegramNotifier:
    def __init__(
        self,
        token: str | None = None,
        chat_id: str | None = None,
        repeat_count: int = 1,
        repeat_interval_seconds: int = 120,
        request_timeout_seconds: int = 10,
        max_attempts: int = 3,
    ) -> None:
        self.token = token or os.getenv("TELEGRAM_TOKEN")
        self.chat_id = chat_id or os.getenv("TELEGRAM_CHAT_ID")
        self.repeat_count = repeat_count
        self.repeat_interval_seconds = repeat_interval_seconds
        self.request_timeout_seconds = request_timeout_seconds
        self.max_attempts = max_attempts
        self._warned_missing_config = False
        self._queue: queue.Queue[tuple[str, int] | None] = queue.Queue()
        self._closed = False
        self._worker = threading.Thread(target=self._worker_loop, daemon=True)
        self._worker.start()

    def is_configured(self) -> bool:
        return bool(self.token and self.chat_id)

    def notify(self, result: EditionResult) -> None:
        if result.status != "match":
            return
        message = self._build_message(result)
        repeat_total = self.repeat_count if result.status == "match" else 1
        self._queue.put((message, repeat_total))

    def close(self) -> None:
        if self._closed:
            return

        self._closed = True
        self._queue.put(None)
        self._worker.join()

    def _worker_loop(self) -> None:
        while True:
            message = self._queue.get()
            try:
                if message is None:
                    return

                payload, repeat_total = message
                for attempt in range(repeat_total):
                    sent = self._send_message(payload)
                    if sent:
                        logging.info(
                            "Mensagem Telegram enviada (%d/%d).",
                            attempt + 1,
                            repeat_total,
                        )
                    else:
                        logging.warning(
                            "Falha ao enviar mensagem Telegram na tentativa %d/%d.",
                            attempt + 1,
                            repeat_total,
                        )

                    if attempt < repeat_total - 1:
                        time.sleep(self.repeat_interval_seconds)
            finally:
                self._queue.task_done()

    def _send_message(self, message: str) -> bool:
        if not self.is_configured():
            if not self._warned_missing_config:
                logging.warning(
                    "Telegram não configurado. Defina TELEGRAM_TOKEN e TELEGRAM_CHAT_ID."
                )
                self._warned_missing_config = True
            return False

        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": message,
            "disable_web_page_preview": False,
        }

        payload["parse_mode"] = "HTML"

        for attempt in range(1, self.max_attempts + 1):
            try:
                response = requests.post(url, data=payload, timeout=self.request_timeout_seconds)
                data = response.json()
                if getattr(response, "status_code", 200) == 429:
                    retry_after = int(data.get("parameters", {}).get("retry_after", 1))
                    logging.warning(
                        "Telegram limitou os envios; nova tentativa em %ds (%d/%d).",
                        retry_after,
                        attempt,
                        self.max_attempts,
                    )
                    if attempt < self.max_attempts:
                        time.sleep(max(1, retry_after))
                        continue
                    return False
                response.raise_for_status()
            except requests.RequestException as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                logging.error(
                    "Falha HTTP ao enviar mensagem ao Telegram (status=%s, tentativa=%d/%d).",
                    status or "indisponível",
                    attempt,
                    self.max_attempts,
                )
                if attempt < self.max_attempts:
                    time.sleep(attempt)
                    continue
                return False
            except (TypeError, ValueError):
                logging.error("Telegram retornou uma resposta inválida; envio cancelado.")
                return False

            if not data.get("ok"):
                logging.warning("Telegram recusou a mensagem: %s", data.get("description", "erro desconhecido"))
                return False
            return True

        return False

    @staticmethod
    def _build_message(result: EditionResult) -> str:
        is_cismetro_boituva_alert = (
            result.source_name.casefold().startswith("cismetro")
            and any(term.casefold().strip() == "boituva" for term in result.matched_terms)
        )
        if is_cismetro_boituva_alert:
            lines = [
                "👀 <b>BOITUVA APARECEU NO CISMETRO!</b>",
                "",
                "Saiu algo relacionado a Boituva, querida! Fica atenta. 💅",
                "Isso ainda não confirma uma convocação sua — mas vale conferir antes que a burocracia invente moda.",
                "",
                f"📄 <b>Documento:</b> {escape(str(result.number))}",
                f'🔗 <a href="{escape(result.url, quote=True)}">Abrir arquivo publicado</a>',
            ]
            return "\n".join(lines)

        lines = [
            "🚨 <b>OPA, ACHAMOS!</b>",
            "",
            f"🏛️ <b>Fonte:</b> {escape(result.source_name)}",
            f"📰 <b>Edição:</b> {escape(str(result.number))}",
            f"📅 <b>Data:</b> {escape(result.date or 'data desconhecida')}",
            f"🎯 <b>Termos:</b> {escape(', '.join(result.matched_terms))}",
            "",
            "O diário tentou passar discretamente. Não conseguiu. 🕵️",
            f'🔗 <a href="{escape(result.url, quote=True)}">Abrir documento</a>',
        ]
        if result.saved_pdf is not None:
            lines.append(f"💾 <b>PDF salvo:</b> {escape(str(result.saved_pdf))}")

        return "\n".join(lines)

    @staticmethod
    def build_all_clear_message(*, crawlers: int, processed: int, skipped: int) -> str:
        return "\n".join(
            [
                "✅ <b>RONDA CONCLUÍDA</b>",
                "",
                f"🤖 {crawlers} crawlers fizeram a peregrinação burocrática de hoje.",
                f"📄 {processed} documentos analisados · {skipped} já conhecidos.",
                "🎯 <b>Nenhum termo encontrado.</b>",
                "",
                "A burocracia produziu bastante papel e, surpreendentemente, nenhuma novidade. 😌",
            ]
        )

    @staticmethod
    def build_partial_summary_message(
        *, crawlers: int, succeeded: int, processed: int, skipped: int, failed: list[str]
    ) -> str:
        failed_names = escape(", ".join(failed))
        return "\n".join(
            [
                "⚠️ <b>RONDA CONCLUÍDA COM RESSALVAS</b>",
                "",
                f"✅ {succeeded}/{crawlers} crawlers concluíram a missão.",
                f"📄 {processed} documentos analisados · {skipped} já conhecidos.",
                "🎯 <b>Nenhum termo encontrado nos documentos verificados.</b>",
                f"🧯 <b>Não foi possível verificar:</b> {failed_names}",
                "",
                "A burocracia foi consultada; uma repartição digital resolveu não colaborar. 🙃",
            ]
        )

    def notify_text(self, message: str) -> None:
        self._queue.put((message, 1))

"""Respostas do Claude, entregues frase a frase para a voz começar antes do fim da resposta.

O Claude é chamado pelo Claude Code (Claude Agent SDK), com o login da sua assinatura
(Pro ou Max). Não usa chave de API e não gera cobrança por uso: as respostas contam no
limite de uso do plano.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import AsyncIterator
from typing import Protocol

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    StreamEvent,
)

from ...assistant.persona import build_prompt
from ...config import Config

log = logging.getLogger(__name__)

def system_prompt(cfg: Config) -> str:
    """Instruções do modo Claude: texto lido por voz sintética, sem ferramentas."""
    return build_prompt(
        name=cfg.robot_name,
        feminine=cfg.voice_feminine,
        timezone=cfg.timezone,
        text_to_speech=True,
        tools=False,
        search=False,
        owner=cfg.owner_name,
    )


ERROR_SENTENCE = "Desculpe, não consegui uma resposta agora. Tente de novo em instantes."

# Fim de frase: pontuação seguida de espaço. Frases muito curtas esperam a próxima,
# para a voz não soar picotada.
_SENTENCE_END = re.compile(r"(?<=[.!?…;:])\s+")
_MIN_SENTENCE_CHARS = 25


class Responder(Protocol):
    def reply(self, user_text: str) -> AsyncIterator[str]: ...

    async def aclose(self) -> None: ...


def split_sentences(buffer: str) -> tuple[list[str], str]:
    """Separa as frases completas do buffer. Devolve (frases, resto)."""
    sentences: list[str] = []
    start = 0
    for match in _SENTENCE_END.finditer(buffer):
        candidate = buffer[start : match.start()].strip()
        if len(candidate) >= _MIN_SENTENCE_CHARS:
            sentences.append(candidate)
            start = match.end()
    return sentences, buffer[start:]


class EchoResponder:
    """Repete o que foi dito. Serve para testar o hardware sem o Claude."""

    async def reply(self, user_text: str) -> AsyncIterator[str]:
        yield f"Você disse: {user_text}"

    async def aclose(self) -> None:
        return None


class ClaudeResponder:
    """Uma sessão do Claude Code por conversa. A própria sessão guarda o histórico."""

    def __init__(self, cfg: Config) -> None:
        # Sem chave no ambiente, o Claude Code usa o login da assinatura.
        os.environ.pop("ANTHROPIC_API_KEY", None)
        self._options = ClaudeAgentOptions(
            system_prompt=system_prompt(cfg),
            model=cfg.claude_model,
            tools=[],  # só conversa: nenhuma ferramenta, nenhum acesso a arquivos ou comandos
            max_turns=1,
            setting_sources=[],  # ignora CLAUDE.md, plugins e configurações do usuário
            include_partial_messages=True,
            extra_args={"effort": cfg.claude_effort},
            cwd=str(cfg.scratch_dir),
        )
        self._client: ClaudeSDKClient | None = None

    async def _connected(self) -> ClaudeSDKClient:
        if self._client is None:
            client = ClaudeSDKClient(self._options)
            await client.connect()
            self._client = client
        return self._client

    async def reply(self, user_text: str) -> AsyncIterator[str]:
        client = await self._connected()
        await client.query(user_text)
        buffer = ""
        spoke = False
        finished = False
        try:
            async for msg in client.receive_response():
                if isinstance(msg, StreamEvent):
                    event = msg.event
                    if event.get("type") == "content_block_delta" and event["delta"].get("type") == "text_delta":
                        buffer += event["delta"]["text"]
                        sentences, buffer = split_sentences(buffer)
                        for sentence in sentences:
                            spoke = True
                            yield sentence
                elif isinstance(msg, AssistantMessage) and msg.error:
                    log.error("Erro do Claude: %s", msg.error)
                elif isinstance(msg, ResultMessage):
                    if msg.is_error:
                        log.error("O Claude terminou com erro: %s", msg.result)
                    finished = True
            rest = buffer.strip()
            if rest:
                spoke = True
                yield rest
            if not spoke:
                yield ERROR_SENTENCE
        finally:
            if not finished:
                # Resposta interrompida no meio: a sessão fica num estado incerto.
                # Fecha e abre outra na próxima pergunta (o histórico recomeça).
                await self.aclose()

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.disconnect()
            except Exception:  # noqa: BLE001 (encerrar não pode derrubar a ponte)
                log.debug("Falha ao encerrar a sessão do Claude", exc_info=True)


def make_responder(cfg: Config) -> Responder:
    if cfg.llm == "eco":
        return EchoResponder()
    return ClaudeResponder(cfg)

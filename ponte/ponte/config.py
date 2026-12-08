"""Configuração lida do arquivo .env e das variáveis de ambiente."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

Effort = Literal["low", "medium", "high", "xhigh", "max"]
_EFFORTS = ("low", "medium", "high", "xhigh", "max")
_MIN_SECRET_CHARS = 24

KOKORO_MODEL = "kokoro-v1.0.int8.onnx"
KOKORO_VOICES = "voices-v1.0.bin"


def _detect_lan_ip() -> str:
    """IP da interface usada para sair para a rede local (não envia nenhum pacote)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("10.255.255.255", 1))
        ip: str = s.getsockname()[0]
    return ip


_MAC = re.compile(r"^[0-9a-f]{2}(?:[:.\-]?[0-9a-f]{2}){5}$")


def is_mac(value: str) -> bool:
    """Verdadeiro para um endereço MAC bem formado (com dois-pontos, hífens, pontos ou sem separador)."""
    return bool(_MAC.match(value.strip().lower()))


def normalize_mac(value: str) -> str:
    """Endereço MAC em minúsculas, separado por dois-pontos. Texto que não é MAC volta só em minúsculas."""
    text = value.strip().lower()
    if not is_mac(text):
        return text
    digits = re.sub(r"[^0-9a-f]", "", text)
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


@dataclass(frozen=True)
class Config:
    llm: str
    claude_model: str
    gemini_api_key: str
    gemini_model: str
    gemini_voice: str
    gemini_search: bool
    search: str  # provedores da pesquisa, em ordem: "claude", "gemini", "gemini+claude" ou vazio
    search_model: str  # vazio: o padrão de cada provedor
    search_gemini_api_key: str
    search_per_month: int
    gemini_idle_s: int
    max_sessions: int
    memory_min: int
    theme_auto: bool
    max_session_s: int
    timezone: str
    default_city: str
    robot_name: str
    owner_name: str
    agenda_urls: tuple[str, ...]
    agenda_remind_min: int  # aviso antes de cada compromisso (firmware Boxia). 0: sem aviso
    claude_effort: Effort
    public_url: str
    port: int
    secret: str
    allowed_devices: frozenset[str]
    whisper_model: str
    whisper_device: str
    whisper_language: str
    tts_engine: str
    kokoro_voice: str
    kokoro_speed: float
    piper_voice_path: Path
    silence_ms: int
    log_mic_levels: bool

    @property
    def state_dir(self) -> Path:
        """Pasta de dados que sobrevivem a reinícios (no Docker, fica no volume da ponte)."""
        return Path.home() / ".cache" / "boxia"

    @property
    def scratch_dir(self) -> Path:
        """Pasta de trabalho do Claude Code: vazia, para ele não ler nada do projeto."""
        path = ROOT / ".sessao-claude"
        path.mkdir(exist_ok=True)
        return path

    @property
    def voices_dir(self) -> Path:
        return ROOT / "vozes"

    @property
    def photos_dir(self) -> Path:
        """Pasta da foto de fundo do relógio de repouso (firmware Boxia). Veja docs/foto-de-fundo.md."""
        return ROOT / "fotos"

    @property
    def voice_feminine(self) -> bool:
        """As vozes Kokoro femininas começam com 'f' depois do idioma (pf_dora). As do Piper em pt-BR são masculinas."""
        return self.tts_engine == "kokoro" and self.kokoro_voice[1:2] == "f"

    @property
    def ota_path(self) -> str:
        """Caminho de OTA. Com segredo, ele faz parte do caminho e só quem o conhece chega à ponte."""
        return f"/xiaozhi/ota/{self.secret}/" if self.secret else "/xiaozhi/ota/"

    @property
    def websocket_url(self) -> str:
        parts = urlsplit(self.public_url)
        scheme = "wss" if parts.scheme == "https" else "ws"
        return f"{scheme}://{parts.netloc}/xiaozhi/v1/"

    @property
    def ota_url(self) -> str:
        return f"{self.public_url}{self.ota_path}"

    def device_allowed(self, device_id: str) -> bool:
        return not self.allowed_devices or normalize_mac(device_id) in self.allowed_devices

    def device_token(self, device_id: str) -> str:
        """Token do WebSocket para uma placa. Derivado do segredo, então não precisa ser guardado."""
        if not self.secret:
            return ""
        return hmac.new(self.secret.encode(), normalize_mac(device_id).encode(), hashlib.sha256).hexdigest()

    def token_valid(self, device_id: str, authorization: str) -> bool:
        if not self.secret:
            return True
        if not is_mac(device_id):
            return False  # com segredo, só placas identificadas por um MAC bem formado
        token = authorization.removeprefix("Bearer ").strip()
        # Em bytes: compare_digest recusa texto não ASCII com exceção, o que viraria erro 500.
        expected = self.device_token(device_id).encode()
        return hmac.compare_digest(token.encode("utf-8", "surrogateescape"), expected)


def _number[T: (int, float)](kind: type[T], name: str, default: str) -> T:
    """Lê um número do ambiente. Valor inválido encerra com uma mensagem, não com um traceback."""
    raw = os.environ.get(name, default).strip() or default
    try:
        return kind(raw)
    except ValueError:
        raise SystemExit(f"{name} inválido: {raw!r}. Informe um número, por exemplo {default}.") from None


def _public_url(env_url: str, env_host: str, port: int) -> str:
    if env_url:
        parts = urlsplit(env_url.strip())
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise SystemExit(f"PUBLIC_URL inválida: {env_url!r}. Exemplo: https://robo.seudominio.com.br")
        return f"{parts.scheme}://{parts.netloc}"
    if not env_host and Path("/.dockerenv").exists():
        raise SystemExit(
            "Dentro do Docker não é possível descobrir o endereço que a placa deve usar. "
            "Defina PUBLIC_URL no .env, por exemplo http://192.168.0.10:8000 no teste local "
            "ou https://robo.seudominio.com.br na VPS."
        )
    return f"http://{env_host or _detect_lan_ip()}:{port}"


def load_config() -> Config:
    load_dotenv(ROOT / ".env", override=True)
    env = os.environ.get
    llm = env("LLM", "claude").strip().lower()
    if llm not in ("claude", "eco", "gemini"):
        raise SystemExit(f"LLM inválido: {llm!r}. Use 'claude', 'gemini' ou 'eco'.")
    gemini_api_key = env("GEMINI_API_KEY", "").strip()
    if llm == "gemini" and not gemini_api_key:
        raise SystemExit(
            "LLM=gemini precisa de GEMINI_API_KEY no .env. Crie a chave em https://aistudio.google.com/apikey."
        )
    effort = env("PONTE_EFFORT", "low").strip().lower()
    if effort not in _EFFORTS:
        raise SystemExit(f"PONTE_EFFORT inválido: {effort!r}. Use um destes: {', '.join(_EFFORTS)}.")
    voice = env("PIPER_VOICE", "pt_BR-faber-medium").strip()
    tts_engine = env("TTS", "piper").strip().lower()
    if tts_engine not in ("kokoro", "piper"):
        raise SystemExit(f"TTS inválido: {tts_engine!r}. Use 'kokoro' ou 'piper'.")
    port = _number(int, "PORT", "8000")
    public_url = _public_url(env("PUBLIC_URL", ""), env("PUBLIC_HOST", "").strip(), port)

    secret = env("PONTE_SEGREDO", "").strip()
    if secret and (len(secret) < _MIN_SECRET_CHARS or not re.fullmatch(r"[A-Za-z0-9_-]+", secret)):
        raise SystemExit(
            f"PONTE_SEGREDO precisa ter pelo menos {_MIN_SECRET_CHARS} caracteres, só com letras, números, "
            "hífen e sublinhado. Gere um com: python3 -c \"import secrets; print(secrets.token_urlsafe(32))\""
        )
    if public_url.startswith("https://") and not secret:
        raise SystemExit(
            "A ponte está configurada para a internet (PUBLIC_URL com https), mas PONTE_SEGREDO está vazio. "
            "Sem segredo, qualquer pessoa poderia usar a ponte e consumir o limite da sua assinatura. "
            "Defina PONTE_SEGREDO no .env antes de iniciar."
        )
    timezone = env("FUSO_HORARIO", "America/Sao_Paulo").strip()
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise SystemExit(
            f"FUSO_HORARIO inválido: {timezone!r}. Use um nome como America/Sao_Paulo ou America/Manaus."
        ) from None
    theme = env("TEMA", "manual").strip().lower()
    if theme not in ("auto", "manual"):
        raise SystemExit(f"TEMA inválido: {theme!r}. Use 'auto' (escuro do pôr ao nascer do sol) ou 'manual'.")
    search = env("PESQUISA", "auto").strip().lower()
    if search not in ("auto", "claude", "gemini", "nao", "não"):
        raise SystemExit(
            f"PESQUISA inválida: {search!r}. Use 'auto', 'gemini' (busca do Google, com chave própria), "
            "'claude' (pesquisa pelo Claude da assinatura) ou 'nao'."
        )
    search_key = env("PESQUISA_GEMINI_API_KEY", "").strip()
    if search == "gemini" and not search_key:
        raise SystemExit(
            "PESQUISA=gemini precisa de PESQUISA_GEMINI_API_KEY: a chave de um projeto com cobrança ativada, "
            "separada da GEMINI_API_KEY. Veja docs/modo-gemini-live.md."
        )
    if search == "auto":  # usa o que estiver configurado: o Gemini primeiro (mais rápido), o Claude de reserva
        available = [name for name, ready in (("gemini", search_key), ("claude", env("CLAUDE_CODE_OAUTH_TOKEN", "").strip())) if ready]
        search = "+".join(available)
    elif search not in ("claude", "gemini"):
        search = ""
    devices = frozenset(
        normalize_mac(item) for item in env("PLACAS_PERMITIDAS", "").replace(";", ",").split(",") if item.strip()
    )

    return Config(
        llm=llm,
        claude_model=env("PONTE_MODEL", "claude-opus-5-5").strip(),
        gemini_api_key=gemini_api_key,
        gemini_model=env("GEMINI_MODEL", "gemini-3.8-live").strip(),
        gemini_voice=env("GEMINI_VOICE", "Kore").strip(),
        gemini_search=env("GEMINI_BUSCA", "1").strip() in ("1", "true", "sim"),
        search=search,
        search_model=env("PESQUISA_MODELO", "").strip(),
        search_gemini_api_key=search_key,
        search_per_month=max(1, _number(int, "PESQUISA_MAX_MES", "1500")),
        gemini_idle_s=_number(int, "GEMINI_INATIVIDADE_S", "10"),
        max_sessions=_number(int, "MAX_SESSOES", "4"),
        memory_min=_number(int, "MEMORIA_MIN", "120"),
        theme_auto=theme == "auto",
        max_session_s=_number(int, "MAX_SESSAO_S", "1800"),
        timezone=timezone,
        default_city=env("CIDADE_PADRAO", "").strip(),
        robot_name=env("ROBO_NOME", "").strip(),
        owner_name=" ".join(env("SEU_NOME", "").split())[:40],
        agenda_urls=tuple(u.strip() for u in env("AGENDA_ICS", "").replace(" ", ",").split(",") if u.strip()),
        agenda_remind_min=max(0, min(120, _number(int, "AGENDA_AVISO_MIN", "10"))),
        claude_effort=cast(Effort, effort),
        public_url=public_url,
        port=port,
        secret=secret,
        allowed_devices=devices,
        whisper_model=env("WHISPER_MODEL", "large-v3-turbo").strip(),
        whisper_device=env("WHISPER_DEVICE", "auto").strip(),
        whisper_language=env("WHISPER_LANGUAGE", "pt").strip(),
        tts_engine=tts_engine,
        kokoro_voice=env("KOKORO_VOICE", "pf_dora").strip(),
        kokoro_speed=_number(float, "KOKORO_SPEED", "1.0"),
        piper_voice_path=ROOT / "vozes" / f"{voice}.onnx",
        silence_ms=_number(int, "SILENCE_MS", "700"),
        log_mic_levels=env("MIC_LEVELS", "0").strip() in ("1", "true", "sim"),
    )

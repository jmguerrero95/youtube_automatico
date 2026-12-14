"""Parser estricto del formato de guion de Católico Video Studio.

Formato soportado:

* Bloques separados por líneas en blanco.
* ``[CAPITULO: Título]`` para capítulos de YouTube.
* ``[CITA: "Texto" — Referencia]`` para placas tipográficas.
* ``[SHORT]`` ... ``[/SHORT]`` para escenas del vídeo vertical.
* ``PROMPT:`` descripción visual opcional.
* ``TEXTO:`` narración leída por el TTS.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from .subtitles import seconds_to_youtube_timestamp

CHAPTER_RE = re.compile(r"\[CAPITULO\s*:\s*(.+?)\]", re.IGNORECASE | re.DOTALL)
QUOTE_RE = re.compile(r"\[CITA\s*:\s*(.+?)\]", re.IGNORECASE | re.DOTALL)
SHORT_START_RE = re.compile(r"\[SHORT\]", re.IGNORECASE)
SHORT_END_RE = re.compile(r"\[/(?:SHORT)\]|\[FIN\s+SHORT\]", re.IGNORECASE)
PROMPT_RE = re.compile(
    r"^\s*PROMPT\s*:\s*(.*?)(?=^\s*TEXTO\s*:|\Z)",
    re.IGNORECASE | re.DOTALL | re.MULTILINE,
)
TEXT_RE = re.compile(
    r"^\s*TEXTO\s*:\s*(.*?)(?=^\s*PROMPT\s*:|\Z)",
    re.IGNORECASE | re.DOTALL | re.MULTILINE,
)
TOKEN_RE = re.compile(
    r"\[(?:CAPITULO\s*:[^\]]*|CITA\s*:[^\]]*|SHORT|/SHORT|FIN\s+SHORT)\]",
    re.IGNORECASE | re.DOTALL,
)
WORD_RE = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9]+", re.UNICODE)


@dataclass
class Chapter:
    """Capítulo detectado en el guion.

    Attributes:
        title: Título visible.
        scene_index: Índice 1-based de la escena donde inicia.
    """

    title: str
    scene_index: int


@dataclass
class ParsedScene:
    """Escena normalizada extraída del guion."""

    index: int
    kind: str
    text: str
    prompt: str
    chapter_title: str | None = None
    quote_text: str | None = None
    quote_reference: str | None = None
    is_short: bool = False
    silent_quote: bool = False


@dataclass
class ParsedScript:
    """Resultado completo del parser y sus métricas."""

    scenes: list[ParsedScene] = field(default_factory=list)
    chapters: list[Chapter] = field(default_factory=list)
    total_words: int = 0
    total_characters: int = 0
    estimated_duration_seconds: float = 0.0
    short_estimated_seconds: float = 0.0
    estimated_neurons: int = 0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def scene_count(self) -> int:
        """Número total de escenas."""

        return len(self.scenes)

    @property
    def short_scene_count(self) -> int:
        """Número de escenas marcadas para el Short."""

        return sum(1 for scene in self.scenes if scene.is_short)

    @property
    def normal_scene_count(self) -> int:
        """Número de escenas ilustradas con IA."""

        return sum(1 for scene in self.scenes if scene.kind == "normal")

    @property
    def quote_scene_count(self) -> int:
        """Número de placas de cita."""

        return sum(1 for scene in self.scenes if scene.kind == "quote")

    def to_validation_dict(self) -> dict[str, Any]:
        """Serializa métricas para ``ValidationOut``.

        Returns:
            Diccionario compatible con el esquema de validación.
        """

        return {
            "words": self.total_words,
            "characters": self.total_characters,
            "scenes": self.scene_count,
            "normal_scenes": self.normal_scene_count,
            "quote_scenes": self.quote_scene_count,
            "short_scenes": self.short_scene_count,
            "estimated_duration_seconds": round(self.estimated_duration_seconds, 2),
            "estimated_duration_label": seconds_to_youtube_timestamp(
                self.estimated_duration_seconds
            ),
            "estimated_neurons": self.estimated_neurons,
            "warnings": list(self.warnings),
            "errors": list(self.errors),
            "chapters": [
                {
                    "title": chapter.title,
                    "scene_index": chapter.scene_index,
                    "seconds": 0.0,
                    "timestamp": "00:00",
                }
                for chapter in self.chapters
            ],
            "short_estimated_seconds": round(self.short_estimated_seconds, 2),
        }


def count_words(text: str) -> int:
    """Cuenta palabras en español preservando acentos.

    Args:
        text: Texto a analizar.

    Returns:
        Número de palabras.
    """

    return len(WORD_RE.findall(text or ""))


def script_hash(script_text: str) -> str:
    """Calcula el hash estable de un guion normalizado.

    Args:
        script_text: Guion original.

    Returns:
        SHA-256 hexadecimal.
    """

    normalized = normalize_script(script_text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def normalize_script(script_text: str) -> str:
    """Normaliza finales de línea, BOM y espacios extremos."""

    value = (script_text or "").replace("\r\n", "\n").replace("\r", "\n")
    value = value.lstrip("\ufeff")
    return "\n".join(line.rstrip() for line in value.split("\n")).strip()


def _fallback_prompt(text: str) -> str:
    """Genera un prompt limpio cuando el guion no incluye ``PROMPT:``."""

    snippet = " ".join(WORD_RE.findall(text)[:24])
    if not snippet:
        snippet = "a sacred biblical scene"
    return (
        "Classical sacred hand-drawn ink illustration representing "
        f"{snippet}. Symbolic, reverent, clear silhouette, full-scene "
        "colorful ligne claire background with warm pastel and earthy "
        "watercolor tones, bright airy daylight, no text."
    )


def _extract_quote(raw: str) -> tuple[str, str]:
    """Separa el texto de la cita y su referencia.

    Args:
        raw: Contenido dentro de ``[CITA: ...]``.

    Returns:
        Tupla ``(cita, referencia)``.
    """

    body = re.sub(r"\s+", " ", raw).strip()
    quoted = re.match(
        r'^["“”\'](?P<quote>.+?)["“”\']\s*(?:[—–-]\s*(?P<ref>.+))?$',
        body,
        re.DOTALL,
    )
    if quoted:
        quote = quoted.group("quote").strip()
        reference = (quoted.group("ref") or "").strip()
        return quote, reference
    for separator in (" — ", " – ", " - "):
        if separator in body:
            quote, reference = body.rsplit(separator, 1)
            return quote.strip().strip('"“”\''), reference.strip()
    return body.strip().strip('"“”\''), ""


def _strip_markup(block: str) -> str:
    """Elimina etiquetas y secciones conocidas, conservando texto plano."""

    value = TOKEN_RE.sub("", block)
    value = PROMPT_RE.sub("", value)
    value = TEXT_RE.sub("", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def _first_match(regex: re.Pattern[str], block: str) -> str | None:
    """Devuelve el primer grupo capturado limpio o ``None``."""

    match = regex.search(block)
    if not match:
        return None
    value = re.sub(r"\s+", " ", match.group(1)).strip()
    return value or None


def parse_script(
    script_text: str,
    *,
    words_per_minute: int = 148,
    quote_duration: float = 4.5,
    neurons_per_image: int = 173,
    minimum_duration: float = 570.0,
) -> ParsedScript:
    """Parsea un guion y calcula todas las métricas de producción.

    Args:
        script_text: Guion completo.
        words_per_minute: Ritmo de referencia en español.
        quote_duration: Duración de una cita silenciosa.
        neurons_per_image: Coste estimado por ilustración.
        minimum_duration: Objetivo mínimo en segundos (10 min con margen).

    Returns:
        :class:`ParsedScript` con escenas, capítulos y advertencias.
    """

    normalized = normalize_script(script_text)
    result = ParsedScript()
    if not normalized:
        result.errors.append("El guion está vacío.")
        return result

    blocks = [block for block in re.split(r"\n\s*\n", normalized) if block.strip()]
    pending_chapter: str | None = None
    pending_prompt: str | None = None
    in_short = False

    for block in blocks:
        chapter_in_block = _first_match(CHAPTER_RE, block)
        quote_raw = _first_match(QUOTE_RE, block)
        prompt = _first_match(PROMPT_RE, block)
        narration = _first_match(TEXT_RE, block)
        has_short_start = bool(SHORT_START_RE.search(block))
        has_short_end = bool(SHORT_END_RE.search(block))
        if has_short_start:
            in_short = True

        plain_text = ""
        if narration is None:
            plain_text = _strip_markup(block)

        chapter_title = chapter_in_block or pending_chapter
        starts_chapter = bool(chapter_in_block) or pending_chapter is not None
        if chapter_in_block:
            pending_chapter = None

        is_quote = quote_raw is not None
        scene_text = (narration or "").strip()
        if not is_quote and not scene_text:
            scene_text = plain_text

        if is_quote:
            quote_text, reference = _extract_quote(quote_raw or "")
            if not quote_text and not scene_text:
                result.errors.append(
                    f"El bloque de cita no contiene texto: {block[:60]!r}"
                )
                if has_short_end:
                    in_short = False
                continue
            scene = ParsedScene(
                index=len(result.scenes) + 1,
                kind="quote",
                text=scene_text,
                prompt="",
                chapter_title=chapter_title,
                quote_text=quote_text,
                quote_reference=reference or None,
                is_short=in_short,
                silent_quote=not bool(scene_text),
            )
            if starts_chapter and chapter_title:
                result.chapters.append(
                    Chapter(title=chapter_title, scene_index=scene.index)
                )
            pending_chapter = None
            result.scenes.append(scene)
        elif scene_text:
            scene = ParsedScene(
                index=len(result.scenes) + 1,
                kind="normal",
                text=scene_text,
                prompt=prompt or pending_prompt or _fallback_prompt(scene_text),
                chapter_title=chapter_title,
                is_short=in_short,
            )
            if starts_chapter and chapter_title:
                result.chapters.append(
                    Chapter(title=chapter_title, scene_index=scene.index)
                )
            pending_chapter = None
            pending_prompt = None
            result.scenes.append(scene)
        else:
            if prompt:
                pending_prompt = prompt
            if chapter_in_block:
                pending_chapter = chapter_in_block

        if has_short_end:
            in_short = False

    if not result.scenes:
        result.errors.append(
            "No se encontraron escenas. Use bloques con TEXTO: o texto plano."
        )
        return result

    result.total_words = sum(count_words(scene.text) for scene in result.scenes)
    result.total_characters = sum(len(scene.text) for scene in result.scenes)
    silent_quotes = sum(1 for scene in result.scenes if scene.silent_quote)
    speech_seconds = (
        result.total_words / max(1, words_per_minute) * 60.0
        if result.total_words
        else 0.0
    )
    result.estimated_duration_seconds = speech_seconds + silent_quotes * quote_duration
    result.short_estimated_seconds = sum(
        (
            count_words(scene.text) / max(1, words_per_minute) * 60.0
            if not scene.silent_quote
            else quote_duration
        )
        for scene in result.scenes
        if scene.is_short
    )
    result.estimated_neurons = result.normal_scene_count * neurons_per_image

    if result.estimated_duration_seconds < minimum_duration:
        result.warnings.append(
            "La duración estimada es inferior a 9.5 minutos. Añada narración "
            "para garantizar un vídeo largo de 10+ minutos."
        )
    if result.short_scene_count == 0:
        result.warnings.append(
            "No hay escenas marcadas con [SHORT]; no se generará vídeo vertical."
        )
    elif result.short_estimated_seconds > 60:
        result.warnings.append(
            "El bloque [SHORT] supera 60 segundos; YouTube Shorts admite hasta 60s."
        )
    if any(len(scene.text) > 2400 for scene in result.scenes):
        result.warnings.append(
            "Hay escenas de más de 2400 caracteres; se dividirán automáticamente "
            "para el TTS."
        )
    if result.estimated_duration_seconds > 3 * 3600:
        result.warnings.append(
            "El guion supera 3 horas; el render puede tardar muchas horas."
        )

    # --- Advertencias de dinámica visual ---
    # 1. Si alguna escena normal tiene más de 50 palabras (~20 s con una
    #    ilustración), advertir al usuario para dividirla en bloques más pequeños.
    for scene in result.scenes:
        if scene.kind == "normal" and len(scene.text.split()) > 50:
            s_idx = scene.index
            n_words = len(scene.text.split())
            approx_sec = round(n_words / 148 * 60)
            result.warnings.append(
                f"La escena {s_idx} tiene {n_words} palabras (~{approx_sec} s). "
                "Divídela en bloques de 30-40 palabras para mantener dinamismo visual."
            )

    # 2. Si el guion total supera 5 minutos y tiene un ritmo muy lento
    # (menos de 1 escena cada 20 segundos de narración).
    if result.estimated_duration_seconds > 300:
        n_scenes = len([s for s in result.scenes if s.kind == "normal"])
        # Intervalo medio entre escenas normales
        if n_scenes > 1:
            intervals = []
            normal_scenes = [s for s in result.scenes if s.kind == "normal"]
            for i in range(1, len(normal_scenes)):
                t_prev = normal_scenes[i - 1].index  # posición ordinal
                t_curr = normal_scenes[i].index
                intervals.append(t_curr - t_prev)
            if intervals:
                avg_interval = sum(intervals) / len(intervals)
                if avg_interval > 20:
                    result.warnings.append(
                        "El guion supera 5 minutos con un ritmo lento: "
                        f"entre escenas normales hay {avg_interval:.1f} escenas de "
                        "espacio. Considera añadir más contenido o reducir descripciones."
                    )
    return result

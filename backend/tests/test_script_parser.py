"""Pruebas del parser de guion."""

from __future__ import annotations

from app.pipeline.script_parser import count_words, parse_script, script_hash


def test_normal_blocks_with_prompt_and_text() -> None:
    script = """
PROMPT: A classical shepherd in a sacred landscape, black ink
TEXTO: En el principio, Dios creó los cielos y la tierra.

TEXTO: Y la tierra estaba desordenada y vacía.
"""
    parsed = parse_script(script)
    assert parsed.errors == []
    assert len(parsed.scenes) == 2
    assert parsed.scenes[0].prompt.startswith("A classical shepherd")
    assert parsed.scenes[1].prompt  # fallback generado
    assert "desordenada" in parsed.scenes[1].text
    assert parsed.estimated_neurons == 2 * 173


def test_prompt_survives_blank_line_before_text() -> None:
    """Un PROMPT: separado por línea en blanco no se pierde ni cae al fallback."""

    script = """
PROMPT: A shepherd with a staff, warm pastel ligne claire colors

TEXTO: El Señor es mi pastor y nada me faltará.
"""
    parsed = parse_script(script)

    assert parsed.errors == []
    assert len(parsed.scenes) == 1
    scene = parsed.scenes[0]
    assert scene.prompt == "A shepherd with a staff, warm pastel ligne claire colors"
    assert scene.prompt != scene.text
    assert "Classical sacred hand-drawn" not in scene.prompt


def test_fallback_prompt_uses_full_scene_colorful_background() -> None:
    """El fallback ya no pide fondo blanco y describe una escena colorida."""

    parsed = parse_script("TEXTO: Una escena bíblica sin prompt explícito.")
    prompt = parsed.scenes[0].prompt
    assert "white background" not in prompt
    assert "full-scene" in prompt
    assert "ligne claire" in prompt


def test_chapter_quote_and_short_tags() -> None:
    script = """
[CAPITULO: Introducción]

[SHORT]
PROMPT: A hand holding a lamp, ink drawing
TEXTO: La luz vence a la oscuridad desde el primer instante.
[/SHORT]

[CAPITULO: La promesa]
[CITA: "Yo estoy con vosotros todos los días" — Mateo 28:20]

[CITA: "El Señor es mi pastor" — Salmo 23:1]
TEXTO: El salmo nos recuerda que nunca caminamos solos.
"""
    parsed = parse_script(script)
    assert len(parsed.scenes) == 3
    assert parsed.scenes[0].is_short is True
    assert parsed.scenes[0].chapter_title == "Introducción"
    assert parsed.scenes[1].kind == "quote"
    assert parsed.scenes[1].silent_quote is True
    assert parsed.scenes[1].quote_text == "Yo estoy con vosotros todos los días"
    assert parsed.scenes[1].quote_reference == "Mateo 28:20"
    assert parsed.scenes[1].chapter_title == "La promesa"
    assert parsed.scenes[2].kind == "quote"
    assert parsed.scenes[2].silent_quote is False
    assert parsed.scenes[2].chapter_title is None
    assert parsed.short_scene_count == 1
    assert parsed.quote_scene_count == 2
    assert parsed.estimated_neurons == 173
    assert len(parsed.chapters) == 2


def test_chapter_headings_are_not_duplicated() -> None:
    script = """
[CAPITULO: Uno]

PROMPT: A shepherd, ink
TEXTO: Primera escena.

PROMPT: A star, ink
TEXTO: Segunda escena.

[CITA: "Yo estoy con vosotros" — Mateo 28:20]

[CAPITULO: Dos]

PROMPT: A candle, ink
TEXTO: Tercera escena.

[SHORT]
PROMPT: A lamp, ink
TEXTO: Cuarta escena.
[/SHORT]
"""
    parsed = parse_script(script)

    assert parsed.errors == []
    assert [(chapter.title, chapter.scene_index) for chapter in parsed.chapters] == [
        ("Uno", 1),
        ("Dos", 4),
    ]
    assert parsed.scenes[2].kind == "quote"
    assert parsed.scenes[2].chapter_title is None
    assert parsed.scenes[3].chapter_title == "Dos"
    assert parsed.scenes[4].is_short is True
    assert parsed.scenes[4].chapter_title is None


def test_plain_text_without_tags_and_accents() -> None:
    script = "Canción de acción y esperanza.\n\nOración, corazón y bendición."
    parsed = parse_script(script)
    assert len(parsed.scenes) == 2
    assert all(scene.kind == "normal" for scene in parsed.scenes)
    assert parsed.total_words == 9
    assert count_words("Ángel, canción; niño.") == 3
    assert parsed.scenes[0].prompt.startswith("Classical sacred")


def test_duration_neurons_and_warning() -> None:
    long_text = " ".join(["palabra"] * 1480)
    parsed = parse_script(f"TEXTO: {long_text}")
    assert parsed.total_words == 1480
    assert parsed.estimated_duration_seconds == 600.0
    assert parsed.estimated_neurons == 173
    assert not any("9.5 minutos" in warning for warning in parsed.warnings)

    short = parse_script("TEXTO: Una historia muy breve.")
    assert any("9.5 minutos" in warning for warning in short.warnings)


def test_slow_pace_warning_uses_real_seconds_per_scene() -> None:
    """El aviso de ritmo lento mide segundos reales por escena ilustrada."""

    block = "TEXTO: " + " ".join(["palabra"] * 190)
    parsed = parse_script("\n\n".join([block] * 4))
    assert parsed.estimated_duration_seconds > 300
    slow = [w for w in parsed.warnings if "ritmo lento" in w]
    assert len(slow) == 1
    assert "por escena" in slow[0]
    expected = parsed.estimated_duration_seconds / 4
    assert f"{expected:.1f} s" in slow[0]


def test_many_scenes_do_not_trigger_slow_pace_warning() -> None:
    """Muchas escenas cortas mantienen un ritmo ágil aunque el vídeo dure."""

    block = "TEXTO: " + " ".join(["palabra"] * 70)
    parsed = parse_script("\n\n".join([block] * 12))
    assert parsed.estimated_duration_seconds > 300
    assert not any("ritmo lento" in warning for warning in parsed.warnings)


def test_quote_duration_and_short_warning() -> None:
    script = """
[SHORT]
TEXTO: """ + " ".join(["gancho"] * 180) + """
[/SHORT]
[CITA: "Texto de cita" — Referencia 1:1]
"""
    parsed = parse_script(script)
    assert parsed.short_estimated_seconds > 60
    assert any("60 segundos" in warning for warning in parsed.warnings)
    # 180 palabras / 148 ppm + 4.5 s de cita silenciosa
    assert parsed.estimated_duration_seconds > 70


def test_empty_script_and_special_characters() -> None:
    empty = parse_script("   \n\n  ")
    assert empty.errors
    assert empty.scenes == []

    special = parse_script(
        "TEXTO: ¿Quién? ¡Tú! —dijo— con «comillas» y símbolos #$%&.\n\n"
        "PROMPT: A cross, a dove and a lily\nTEXTO: Segunda escena."
    )
    assert len(special.scenes) == 2
    assert "¿Quién?" in special.scenes[0].text
    assert special.scenes[1].prompt == "A cross, a dove and a lily"


def test_blank_lines_multiple_and_malformed_tags() -> None:
    script = """


TEXTO: Primera escena con [texto entre corchetes] normal.


[CAPITULO: Capítulo suelto]


TEXTO:   Segunda escena con espacios.   


"""
    parsed = parse_script(script)
    assert len(parsed.scenes) == 2
    assert parsed.scenes[1].chapter_title == "Capítulo suelto"
    assert parsed.scenes[1].text == "Segunda escena con espacios."


def test_script_hash_is_stable_and_normalized() -> None:
    first = "TEXTO: Hola mundo.\r\n\r\nTEXTO: Segunda."
    second = "TEXTO: Hola mundo.\n\nTEXTO: Segunda."
    assert script_hash(first) == script_hash(second)
    assert len(script_hash(first)) == 64

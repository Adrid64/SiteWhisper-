"""Tratamiento del texto: división en fragmentos y limpieza del texto que devuelve el LLM."""

import re

CHUNK_SIZE = 150
CHUNK_OVERLAP = 30


def split_into_chunks(
    text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP
) -> list[str]:
    """
    Divide un texto en fragmentos solapados contando palabras, para no cortar ninguna palabra
    por la mitad. El solape evita que una idea quede partida entre dos fragmentos sin que
    ninguno la tenga entera.

    Args:
        text (str): Texto de entrada.
        chunk_size (int): Número máximo de palabras de un fragmento.
        overlap (int): Palabras que comparten dos fragmentos seguidos.

    Returns:
        list[str]: Fragmentos del texto.
    """
    words = text.split()
    step = chunk_size - overlap if chunk_size > overlap else chunk_size
    chunks = []
    for start in range(0, len(words), step):
        chunks.append(" ".join(words[start:start + chunk_size]))
        # Si este fragmento ya llega al final, el siguiente estaría contenido en él
        if start + chunk_size >= len(words):
            break
    return chunks


EMPHASIS = re.compile(r"(?<![\w*])(\*{1,3})(?=\S)(.+?)(?<=\S)\1(?![\w*])", re.DOTALL)


def strip_markdown(text: str) -> str:
    """
    Elimina el formato Markdown del texto.

    Args:
        text (str): Texto con Markdown.

    Returns:
        str: Texto plano legible.
    """
    text = EMPHASIS.sub(r"\2", text)
    # Código en línea: `texto`
    text = re.sub(r"`(.+?)`", r"\1", text)
    # Títulos: ## Título
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    # Subrayado de los títulos (=== o ---) y líneas horizontales (---, ***, ___)
    text = re.sub(r"^[=-]{3,}\s*$", "", text, flags=re.MULTILINE)
    text = re.sub(r"^([-*_]\s*){3,}$", "", text, flags=re.MULTILINE)
    # Citas: > texto
    text = re.sub(r"^>+\s?", "", text, flags=re.MULTILINE)
    # Como mucho una línea en blanco seguida
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class RetrievedChunk:
    """Fragmento recuperado de ChromaDB junto con la página de la que procede."""
    text: str
    url: str
    title: Optional[str] = None
    id: Optional[str] = None


@dataclass
class Source:
    """
    Página citada en una respuesta.

    number es el número con el que el LLM la cita en el texto, por ejemplo [1].
    """
    number: int
    url: str
    title: Optional[str] = None

    def to_dict(self) -> dict:
        """
        Convierte la fuente en un diccionario, para guardarla en JSON con el mensaje.

        Returns:
            dict: La fuente como diccionario.
        """
        return {"number": self.number, "url": self.url, "title": self.title}

    @classmethod
    def from_dict(cls, data: dict) -> Source:
        """
        Crea la fuente a partir del diccionario guardado con el mensaje.

        Args:
            data (dict): Diccionario guardado; el título es opcional.

        Returns:
            Source: La fuente.
        """
        return cls(number=data["number"], url=data["url"], title=data.get("title"))


@dataclass
class RagAnswer:
    """Respuesta del RAG: el texto generado y las páginas que cita."""
    text: str
    sources: list[Source] = field(default_factory=list)

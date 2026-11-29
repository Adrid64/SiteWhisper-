"""Formulario del perfil."""

from fastapi import UploadFile
from pydantic import BaseModel, field_validator


class ProfileUpdateForm(BaseModel):
    """
    Datos del formulario del perfil: nombre, apellidos y, si se sube, la foto.

    """
    name: str
    last_name: str | None = None
    profile_picture: UploadFile | None = None

    @field_validator("name", "last_name", mode="before")
    @classmethod
    def strip_whitespace(cls, v: str | None) -> str | None:
        """
        Quita los espacios del principio y del final del nombre y de los apellidos.

        Args:
            v (str | None): Nombre o apellidos recibidos.

        Returns:
            str | None: El texto sin esos espacios.
        """
        if v is not None:
            return v.strip()
        return v

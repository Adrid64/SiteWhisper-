"""Formularios de registro e inicio de sesión."""

from typing import Optional

from pydantic import BaseModel, field_validator


def _normalize_email(v: str) -> str:
    """
    Quita los espacios del email y lo pasa a minúsculas, para que coincida al registrarse y al
    entrar.

    Args:
        v (str): Email recibido.

    Returns:
        str: Email normalizado.
    """
    return v.strip().lower()


class SignupForm(BaseModel):
    """
    Datos del formulario de registro.

    Normaliza los campos. 
    """

    name: str
    email: str
    password: str
    migrate_url: Optional[str] = None

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, v: str) -> str:
        """
        Quita los espacios del principio y del final del nombre.

        Args:
            v (str): Nombre recibido.

        Returns:
            str: Nombre sin esos espacios.
        """
        return v.strip()

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        """
        Guarda el correo sin espacios y en minúsculas.

        Args:
            v (str): Email recibido.

        Returns:
            str: Email normalizado.
        """
        return _normalize_email(v)


class LoginForm(BaseModel):
    """
    Datos del formulario de inicio de sesión.

    Normaliza el email.
    """

    email: str
    password: str
    migrate_url: Optional[str] = None

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        """
        Normaliza el correo como en el registro, para encontrar al usuario.

        Args:
            v (str): Email recibido.

        Returns:
            str: Email normalizado.
        """
        return _normalize_email(v)

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class UserModel:
    """Usuario registrado."""
    id: int
    name: str
    email: str
    password_hash: str
    created_at: str
    last_name: Optional[str] = None
    profile_picture: Optional[str] = None
    role: str = "user"


@dataclass
class APIKeyModel:
    """Clave de API que un usuario ha guardado para un modelo de lenguaje."""
    model_id: str
    api_key: str
    created_at: str

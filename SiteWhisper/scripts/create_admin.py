"""Crea la cuenta de administrador, o da el rol de administrador si ya existe.

Uso (dentro del contenedor):
    python scripts/create_admin.py <email> <contraseña>
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config
from app.db.connection import request_connections
from app.repositories.UserRepository import UserRepository
from app.utils.passwords import hash_password


def main(email: str, password: str) -> None:
    """Crea la cuenta de administrador o, si el correo ya existe, le da ese rol."""
    with request_connections():
        repo = UserRepository(config.USERS_DB)
        repo.create_schema()

        if repo.email_exists(email):
            print(f"{email} ya existe: se le asigna el rol de administrador")
        else:
            repo.create_user(
                "Admin", email, hash_password(password), datetime.now(timezone.utc).isoformat()
            )
            print(f"Cuenta {email} creada")

        repo.set_role(email, "admin")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])

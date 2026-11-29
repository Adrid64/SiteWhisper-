"""Hash y comprobación de contraseñas con PBKDF2."""

import hashlib
import hmac
import secrets

ITERATIONS = 100_000


def hash_password(password: str) -> str:
    """
    Genera el hash PBKDF2 de una contraseña en plano, con una sal aleatoria.

    Args:
        password (str): Contraseña en plano.

    Returns:
        str: Hash con su sal, listo para guardar.
    """
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"{salt.hex()}:{derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """
    Verifica que una contraseña en plano coincida con el hash almacenado.

    Args:
        password (str): Contraseña en plano.
        stored_hash (str): Hash almacenado.

    Returns:
        bool: True si coinciden.
    """
    try:
        salt_hex, hash_hex = stored_hash.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except ValueError:
        return False

    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return hmac.compare_digest(candidate, expected)

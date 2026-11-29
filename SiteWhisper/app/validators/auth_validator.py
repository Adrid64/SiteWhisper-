from typing import Optional

from email_validator import EmailNotValidError, validate_email

from app.schemas.auth_schema import SignupForm

MIN_NAME_LENGTH = 5
MIN_PASSWORD_LENGTH = 6


def validate_signup(form: SignupForm) -> Optional[str]:
    """
    Comprueba la longitud del nombre, el formato del email y la longitud de la contraseña del
    formulario.


    Args:
        form (SignupForm): Formulario, ya normalizado por Pydantic.

    Returns:
        Optional[str]: Clave i18n del primer error, o None si es válido.
    """
    if len(form.name) < MIN_NAME_LENGTH:
        return "auth.errors.name_min"
    try:
        validate_email(form.email, check_deliverability=False)
    except EmailNotValidError:
        return "auth.errors.invalid_email"
    if len(form.password) < MIN_PASSWORD_LENGTH:
        return "auth.errors.password_min"
    return None

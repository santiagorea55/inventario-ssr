"""Utilidades de seguridad: contraseñas con PBKDF2 y token CSRF."""
import hashlib
import hmac
import os
import secrets

ITERACIONES = 200_000


def hashear_password(password: str) -> str:
    sal = os.urandom(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), sal, ITERACIONES)
    return f"pbkdf2_sha256${ITERACIONES}${sal.hex()}${h.hex()}"


def verificar_password(password: str, guardado: str) -> bool:
    try:
        algoritmo, iteraciones, sal_hex, hash_hex = guardado.split("$")
        h = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(sal_hex), int(iteraciones)
        )
        return hmac.compare_digest(h.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


def nuevo_token() -> str:
    return secrets.token_urlsafe(32)

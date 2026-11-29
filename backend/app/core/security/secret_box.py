"""Encryption at rest for connection secrets (e.g. a data source password), with Fernet.

Modules store only `SecretBox.encrypt(...)` output and decrypt just before connecting;
plaintext secrets never reach the database, logs or API responses.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings


class SecretDecryptionError(Exception):
    """The ciphertext was not produced with the current ENCRYPTION_KEY (or was altered)."""


class SecretBox:
    def __init__(self, key: str) -> None:
        self._fernet = Fernet(key.encode("ascii"))

    @classmethod
    def from_settings(cls, settings: Settings) -> SecretBox:
        return cls(settings.encryption_key.get_secret_value())

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError) as exc:
            raise SecretDecryptionError("secret_undecryptable") from exc

from cryptography.fernet import Fernet, InvalidToken


class TokenCipher:
    """Encrypts and decrypts Google OAuth credential JSON blobs using Fernet."""

    def __init__(self, key: str):
        if not key:
            raise ValueError("TOKEN_ENCRYPTION_KEY cannot be empty.")
        self._fernet = Fernet(key.encode("utf-8"))

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError(
                "Failed to decrypt OAuth token. Check that TOKEN_ENCRYPTION_KEY matches the key used to save it."
            ) from exc

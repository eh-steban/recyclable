"""Encrypted, dated payloads: what sign-in hands out instead of storing.

Each payload type is sealed under its own purpose, so one kind (a login in
progress) never opens as another (an access token).
"""

from collections.abc import Callable

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, JsonValue, ValidationError


class _Sealed(BaseModel):
    purpose: str
    payload: JsonValue


class Sealer:
    _fernet: Fernet
    _clock: Callable[[], float]

    def __init__(self, key: str, clock: Callable[[], float]) -> None:
        """Raises ValueError when the key is no Fernet key."""
        self._fernet = Fernet(key)
        self._clock = clock

    def seal(self, payload: BaseModel) -> str:
        body = _Sealed.model_validate(
            {
                "purpose": type(payload).__name__,
                "payload": payload.model_dump(mode="json"),
            }
        )
        return self._fernet.encrypt_at_time(
            body.model_dump_json().encode(), int(self._clock())
        ).decode()

    def open[T: BaseModel](
        self, sealed: str, kind: type[T], max_age: int | None = None
    ) -> T | None:
        """The payload; None when it is forged, too old, or another kind."""
        try:
            raw = (
                self._fernet.decrypt(sealed.encode())
                if max_age is None
                else self._fernet.decrypt_at_time(
                    sealed.encode(), max_age, int(self._clock())
                )
            )
            body = _Sealed.model_validate_json(raw)
            if body.purpose != kind.__name__:
                return None
            return kind.model_validate(body.payload)
        except InvalidToken, ValidationError:
            return None

"""Login port: the outside login that confirms a person signed in (D78)."""

from typing import Protocol


class SignInRefusedError(Exception):
    """The outside login did not confirm the person."""


class Login(Protocol):
    def login_url(
        self, *, redirect_uri: str, state: str, nonce: str, verifier: str
    ) -> str: ...

    def confirm(
        self, *, code: str, redirect_uri: str, nonce: str, verifier: str
    ) -> None:
        """Raises SignInRefusedError unless the login is confirmed."""
        ...

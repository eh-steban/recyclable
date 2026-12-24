"""A stand-in for Google's login that says yes to one code."""

from src.domain.drop_off.login import SignInRefusedError

GOOD_CODE = "google-said-yes"


class FakeLogin:
    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []
        self._used: bool = False

    def login_url(
        self, *, redirect_uri: str, state: str, nonce: str, verifier: str
    ) -> str:
        self.sent.append(
            {
                "redirect_uri": redirect_uri,
                "state": state,
                "nonce": nonce,
                "verifier": verifier,
            }
        )
        return f"https://login.test/?state={state}"

    def confirm(
        self, *, code: str, redirect_uri: str, nonce: str, verifier: str
    ) -> None:
        asked = self.sent[-1]
        assert (redirect_uri, nonce, verifier) == (
            asked["redirect_uri"],
            asked["nonce"],
            asked["verifier"],
        )
        # Google takes a code once.
        if self._used or code != GOOD_CODE:
            raise SignInRefusedError("Google refused the login")
        self._used = True

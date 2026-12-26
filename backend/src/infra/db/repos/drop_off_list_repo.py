"""PgDropOffListRepo: the one published drop-off list (D112)."""

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.domain.drop_off.site import SiteDirectory
from src.infra.db.models.drop_off_list import DropOffListORM
from src.infra.places.site_directory_json import from_json, to_json

_ONLY_ROW = 1


class DropOffListMissingError(LookupError):
    pass


class DropOffListUnreadableError(ValueError):
    pass


class PgDropOffListRepo:
    _session: Session

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self) -> SiteDirectory:
        content = self._session.scalar(select(DropOffListORM.content))
        if content is None:
            raise DropOffListMissingError("no drop-off list is published")
        try:
            return from_json(content)
        except ValidationError:
            # Its text quotes the private list, and the caller logs it.
            raise DropOffListUnreadableError(
                "the published drop-off list has another form; publish it again"
            ) from None

    def replace(self, directory: SiteDirectory) -> None:
        content = to_json(directory)
        _ = self._session.execute(
            insert(DropOffListORM)
            .values(id=_ONLY_ROW, content=content)
            .on_conflict_do_update(
                index_elements=["id"], set_={"content": content}
            )
        )

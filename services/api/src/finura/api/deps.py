from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from finura.db.session import get_session_factory, session_scope


def get_session() -> Iterator[Session]:
    """Request-scoped session: commits when the handler succeeds, rolls back otherwise."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(get_session)]


def get_job_session_factory() -> Callable[[], AbstractContextManager[Session]]:
    """Session factory for work that outlives the request (background ingestion jobs)."""
    return session_scope


JobSessionFactoryDep = Annotated[
    Callable[[], AbstractContextManager[Session]], Depends(get_job_session_factory)
]

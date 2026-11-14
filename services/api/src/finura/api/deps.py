from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from finura.core.config import Settings
from finura.db.session import get_session_factory, session_scope


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]


def get_actor(settings: SettingsDep) -> str:
    """Who a write is recorded as: Finura has a single operator and no authentication."""
    return settings.operator_actor


ActorDep = Annotated[str, Depends(get_actor)]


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

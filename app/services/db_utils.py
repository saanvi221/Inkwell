from collections.abc import Callable
from typing import TypeVar

from sqlalchemy.exc import OperationalError

from app.extensions import db

T = TypeVar("T")


def run_with_db_retry(fn: Callable[[], T]) -> T:
    """Execute a read-only DB operation, recovering once from a stale pooled socket."""
    try:
        return fn()
    except OperationalError:
        db.session.rollback()
        db.engine.dispose()
        return fn()

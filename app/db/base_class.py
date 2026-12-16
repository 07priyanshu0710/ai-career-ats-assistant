from typing import Any
from sqlalchemy.orm import DeclarativeBase, declared_attr

class Base(DeclarativeBase):
    """
    SQLAlchemy declarative base class.
    Automatically generates lowercase tablenames based on model class names.
    """
    id: Any

    @declared_attr
    def __tablename__(cls) -> str:
        return cls.__name__.lower()

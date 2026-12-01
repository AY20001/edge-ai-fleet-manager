import os
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


def create_db_engine(url=None):
    if url is not None:
        db_url = url
    elif os.getenv("DATABASE_URL"):
        db_url = os.environ["DATABASE_URL"]
    elif os.getenv("DB_HOST"):
        db_url = URL.create(
            "postgresql+psycopg",
            username=os.getenv("DB_USER", "fleet"),
            password=os.getenv("DB_PASSWORD", ""),
            host=os.environ["DB_HOST"],
            port=int(os.getenv("DB_PORT", "5432")),
            database=os.getenv("DB_NAME", "edge_fleet_fleet"),
        )
    else:
        db_url = "sqlite:///./fleet-local.db"
    kwargs = {"pool_pre_ping": True}
    if str(db_url).startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(db_url, **kwargs)


engine = create_db_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db():
    from app import models  # noqa: F401
    Base.metadata.create_all(engine)


def get_db():
    with SessionLocal() as db:
        yield db

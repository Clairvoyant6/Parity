import sqlite3
from contextlib import closing
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import BACKEND_ROOT, settings

Base = declarative_base()


def database_url():
    path = settings.PARITY_DATA_DIR / "parity.db"
    url = make_url(settings.DATABASE_URL or f"sqlite:///{path}")
    if url.get_backend_name() == "sqlite" and url.database not in (None, "", ":memory:"):
        path = Path(url.database)
        if not path.is_absolute():
            path = BACKEND_ROOT / path
        if path.resolve() == (BACKEND_ROOT / "fairlens.db").resolve():
            path = settings.PARITY_DATA_DIR / "parity.db"
        return url.set(database=str(path.resolve()))
    return url


def make_engine(url):
    kwargs = {}
    if url.get_backend_name() == "sqlite":
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 10}
        if url.database in ("", ":memory:", None):
            kwargs["poolclass"] = StaticPool
    engine = create_engine(url, **kwargs)
    if url.get_backend_name() == "sqlite":
        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA secure_delete=ON")
    return engine


url = database_url()
engine = make_engine(url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def initialize_database():
    if url.get_backend_name() == "sqlite" and url.database not in (None, "", ":memory:"):
        path = Path(url.database)
        path.parent.mkdir(parents=True, exist_ok=True)
        legacy = BACKEND_ROOT / "fairlens.db"
        if path == (settings.PARITY_DATA_DIR / "parity.db").resolve() and not path.exists() and legacy.is_file():
            # Copy the old local database using SQLite's consistent backup API.
            temporary = path.with_suffix(".migration")
            try:
                with closing(sqlite3.connect(legacy.as_uri() + "?mode=ro", uri=True)) as old, closing(
                    sqlite3.connect(temporary)
                ) as copy:
                    old.backup(copy)
                    if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                        raise RuntimeError("The legacy Parity database could not be verified.")
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA journal_mode=WAL").close()
    Base.metadata.create_all(bind=engine)
    existing = {item["name"] for item in inspect(engine).get_columns("analyses")}
    with engine.begin() as connection:
        if "snapshot_version" not in existing:
            connection.execute(text("ALTER TABLE analyses ADD COLUMN snapshot_version INTEGER"))
        if "input_fingerprint" not in existing:
            connection.execute(text("ALTER TABLE analyses ADD COLUMN input_fingerprint VARCHAR(64)"))


def get_db():
    with SessionLocal() as db:
        yield db

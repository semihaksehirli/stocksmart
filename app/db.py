"""Database engine and session setup.

SQLite is used for local development; set DATABASE_URL to a PostgreSQL
URL (postgresql+psycopg://...) for deployment.
"""
import os

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./stocksmart.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def init_db(bind=None) -> None:
    from app import models  # noqa: F401  (registers tables)

    target = bind or engine
    Base.metadata.create_all(bind=target)
    _add_missing_columns(target)


def _add_missing_columns(bind) -> None:
    """Databases made before newer features lack a few columns: add them in place."""
    insp = inspect(bind)
    yes = "1" if bind.dialect.name == "sqlite" else "TRUE"
    if insp.has_table("users"):
        have = {c["name"] for c in insp.get_columns("users")}
        with bind.begin() as conn:
            if "active" not in have:
                conn.execute(text(f"ALTER TABLE users ADD COLUMN active BOOLEAN NOT NULL DEFAULT {yes}"))
            if "permissions" not in have:
                conn.execute(text("ALTER TABLE users ADD COLUMN permissions TEXT"))
    if insp.has_table("stock_movements"):   # who made each change
        if "recorded_by" not in {c["name"] for c in insp.get_columns("stock_movements")}:
            with bind.begin() as conn:
                conn.execute(text("ALTER TABLE stock_movements ADD COLUMN recorded_by VARCHAR(80)"))
    if insp.has_table("products"):   # barcodes (UPC/EAN) were added later
        if "upc" not in {c["name"] for c in insp.get_columns("products")}:
            with bind.begin() as conn:
                conn.execute(text("ALTER TABLE products ADD COLUMN upc VARCHAR(14)"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_products_upc ON products (upc)"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

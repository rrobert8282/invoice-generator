import os

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = os.environ["DATABASE_URL"]  # required: a fallback would write real data to a throwaway file

if DATABASE_URL.startswith("sqlite"):
    # Needed with FastAPI's threaded test client.
    connect_args = {"check_same_thread": False}
else:
    # Prepared statements do not survive a pooler that shares connections between clients, such as Neon's.
    connect_args = {"connect_timeout": 10, "prepare_threshold": None}

# Checked before use: a database or a host that went to sleep has closed them.
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    """FastAPI dependency that yields a DB session and always closes it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

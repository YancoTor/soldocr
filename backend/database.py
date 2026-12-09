from sqlalchemy import create_engine, Column, Integer, String, DateTime, ForeignKey, Enum
from sqlalchemy.pool import NullPool
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
import datetime
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "soldocr.db")
DATABASE_URL = f"sqlite:///{DB_PATH}"

# NullPool: a new sqlite connection per session (cheap for a local file). A fixed-size pool
# (default 5 + 10 overflow) can run out if sessions are ever leaked, which froze the whole
# app ("QueuePool limit of size 5 overflow 10 reached"). timeout = seconds to wait on a locked db.
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False, "timeout": 30},
    poolclass=NullPool,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True)
    hashed_password = Column(String)
    role = Column(String, default="user") # 'admin', 'user'

class QueueStatus(Base):
    __tablename__ = "queue"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True)
    status = Column(String) # 'waiting', 'active', 'downloading'
    joined_at = Column(DateTime, default=datetime.datetime.utcnow)
    promoted_at = Column(DateTime, nullable=True)
    last_heartbeat = Column(DateTime, default=datetime.datetime.utcnow)
    
    user = relationship("User")

def init_db():
    Base.metadata.create_all(bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

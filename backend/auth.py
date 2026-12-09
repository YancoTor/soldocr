import uuid
from datetime import datetime, timedelta
import os
from passlib.context import CryptContext
from sqlalchemy.orm import Session
from database import User, get_db

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Simple in-memory token store: token -> (user_id, expiration_timestamp)
TOKENS = {}

TOKEN_VALIDITY_MINUTES = 120  # 2 hours

def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password):
    return pwd_context.hash(password)

def verify_user(db: Session, username, password):
    user = db.query(User).filter(User.username == username).first()
    if not user:
        return None
    if verify_password(password, user.hashed_password):
        return user
    return None

def create_token(user_id: int):
    token = str(uuid.uuid4())
    expiration = datetime.now() + timedelta(minutes=TOKEN_VALIDITY_MINUTES)
    TOKENS[token] = {"user_id": user_id, "exp": expiration}
    return token

def verify_token(token):
    if token not in TOKENS:
        return None
    
    data = TOKENS[token]
    if datetime.now() > data["exp"]:
        del TOKENS[token]
        return None
        
    return data["user_id"]

def cleanup_tokens():
    """Remove expired tokens"""
    now = datetime.now()
    expired = [t for t, data in TOKENS.items() if now > data["exp"]]
    for t in expired:
        del TOKENS[t]

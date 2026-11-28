from passlib.context import CryptContext
from jose import jwt, JWTError
from datetime import datetime, timedelta
import os

pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)

def create_access_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(
        minutes=int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", 30))
    )
    to_encode.update({"exp": expire, "type": "access"})
    return jwt.encode(to_encode, os.getenv("JWT_SECRET_KEY"),
                      algorithm=os.getenv("JWT_ALGORITHM", "HS256"))

def create_refresh_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(
        days=int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", 7))
    )
    to_encode.update({"exp": expire, "type": "refresh"})
    return jwt.encode(to_encode, os.getenv("JWT_SECRET_KEY"),
                      algorithm=os.getenv("JWT_ALGORITHM", "HS256"))

def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, os.getenv("JWT_SECRET_KEY"),
                          algorithms=[os.getenv("JWT_ALGORITHM", "HS256")])
    except JWTError:
        return None
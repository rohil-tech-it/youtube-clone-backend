from pydantic import BaseModel, EmailStr, Field
from typing import Optional
from datetime import datetime

class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=2)
    email: EmailStr
    password: str = Field(..., min_length=6)

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"

class RefreshRequest(BaseModel):
    refresh_token: str

class UserUpdate(BaseModel):
    name: Optional[str] = None
    profile_image: Optional[str] = None

class VideoCreate(BaseModel):
    title: str
    description: Optional[str] = ""
    video_uid: str
    thumbnail_url: Optional[str] = ""
    category: Optional[str] = "General"

class VideoUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    status: Optional[str] = None

class CommentCreate(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    parent_id: Optional[str] = None

class PlaylistCreate(BaseModel):
    name: str
    video_ids: list[str] = []

class HistoryCreate(BaseModel):
    video_id: str
    progress_seconds: int = 0
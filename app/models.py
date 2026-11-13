from pydantic import BaseModel, EmailStr, Field, ConfigDict
from typing import Optional, List
from datetime import datetime


class JobBase(BaseModel):
    title: str = Field(..., description="Job title")
    company: str = Field(..., description="Company name")
    location: str = Field(..., description="Job location")
    job_type: str = Field(default="full-time", description="Type of employment")
    work_mode: str = Field(default="onsite", description="Remote / onsite / hybrid")
    category: str = Field(default="other", description="Job category")
    salary: Optional[str] = Field(None, description="Salary range string")
    description: Optional[str] = Field(None, description="Job description")
    url: str = Field(..., description="Application URL")
    source: str = Field(..., description="Source scraper name")
    posted_date: Optional[str] = Field(None, description="Date the job was posted")


class Job(JobBase):
    id: str
    uid: str
    scraped_at: datetime
    mode_badge: Optional[str] = None
    type_badge: Optional[str] = None


class JobSearchParams(BaseModel):
    query: Optional[str] = None
    location: Optional[str] = None
    job_type: Optional[str] = None
    work_mode: Optional[str] = None
    category: Optional[str] = None
    source: Optional[str] = None
    sort: str = "relevance"
    limit: int = 50
    page: int = 1


class JobSearchResponse(BaseModel):
    jobs: List[Job]
    total: int
    page: int
    limit: int
    pages: int
    filters_applied: JobSearchParams


class SavedJob(JobBase):
    id: str
    saved_at: datetime


class SaveJobRequest(BaseModel):
    title: str
    company: str
    location: str
    job_type: str = "full-time"
    work_mode: str = "onsite"
    category: str = "other"
    salary: Optional[str] = None
    description: Optional[str] = None
    url: str
    source: str
    posted_date: Optional[str] = None


class SaveJobResponse(BaseModel):
    success: bool
    message: str
    job: SavedJob


class HealthResponse(BaseModel):
    status: str
    timestamp: str
    version: str
    sources: List[str]


class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None


class UserBase(BaseModel):
    email: EmailStr
    full_name: Optional[str] = None
    role: str = "jobseeker"
    is_active: bool = True


class UserCreate(UserBase):
    password: str = Field(min_length=6)


class User(UserBase):
    id: int

    model_config = ConfigDict(from_attributes=True)


class UserInDB(UserBase):
    id: int
    password_hash: str

    model_config = ConfigDict(from_attributes=True)


class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    email: Optional[str] = None
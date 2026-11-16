from pydantic import BaseModel, EmailStr, Field
from typing import Optional, List
from datetime import datetime

class ResumeUpload(BaseModel):
    filename: str
    file_type: str
    extracted_text: Optional[str] = None
    skills: Optional[List[str]] = None
    experience_years: Optional[float] = None

class ResumeJobFit(BaseModel):
    job_id: str
    job_title: str
    company: str
    fit_score: float
    matched_skills: List[str] = []
    missing_skills: List[str] = []

class FitScoreRequest(BaseModel):
    """Request body for POST /api/resume/fit-score.

    Only job_id is required — fit_score/matched/missing are computed by the
    server (ResumeJobFit wrongly required clients to send them).
    """
    job_id: str
    job_title: str = ""
    company: str = ""

class OAuthLoginRequest(BaseModel):
    provider: str = "google"
    code: str

class TwoFactorSetup(BaseModel):
    user_id: int

class TwoFactorVerify(BaseModel):
    user_id: int
    token: str

class CompanyReviewCreate(BaseModel):
    company_name: str
    rating: float = Field(ge=1, le=5)
    title: Optional[str] = None
    pros: Optional[str] = None
    cons: Optional[str] = None
    advice_to_management: Optional[str] = None
    job_title: Optional[str] = None
    employment_status: Optional[str] = None
    is_anonymous: bool = False

class CompanyReviewResponse(BaseModel):
    id: int
    company_name: str
    rating: float
    title: Optional[str] = None
    pros: Optional[str] = None
    cons: Optional[str] = None
    created_at: datetime
    is_anonymous: bool

class GDPRExportRequest(BaseModel):
    user_id: int

class AccountDeletionRequest(BaseModel):
    user_id: int
    reason: Optional[str] = None

class OneClickApplyRequest(BaseModel):
    job_id: str
    job_title: str
    company: str
    source: str
    job_url: str

class OneClickApplyResponse(BaseModel):
    success: bool
    application_id: str
    message: str
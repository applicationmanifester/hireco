from pydantic import BaseModel, EmailStr, Field, ConfigDict, HttpUrl
from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum


# ============================================================
# Enums
# ============================================================

class UserRole(str, Enum):
    JOBSEEKER = "jobseeker"
    EMPLOYER = "employer"
    ADMIN = "admin"
    RECRUITER = "recruiter"

class UserAvailability(str, Enum):
    ACTIVELY_LOOKING = "actively_looking"
    OPEN = "open"
    NOT_LOOKING = "not_looking"

class LanguageProficiency(str, Enum):
    NATIVE = "native"
    FLUENT = "fluent"
    CONVERSATIONAL = "conversational"
    BASIC = "basic"

class JobStatus(str, Enum):
    ACTIVE = "active"
    CLOSED = "closed"
    ARCHIVED = "archived"
    DRAFT = "draft"

class ApplicationStatus(str, Enum):
    APPLIED = "applied"
    SCREENING = "screening"
    INTERVIEW = "interview"
    OFFER = "offer"
    HIRED = "hired"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"

class InterviewType(str, Enum):
    PHONE = "phone"
    VIDEO = "video"
    ONSITE = "onsite"
    TECHNICAL = "technical"
    BEHAVIORAL = "behavioral"

class InterviewStatus(str, Enum):
    SCHEDULED = "scheduled"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    RESCHEDULED = "rescheduled"
    NO_SHOW = "no_show"

class CompanySize(str, Enum):
    SIZE_1_10 = "1-10"
    SIZE_11_50 = "11-50"
    SIZE_51_200 = "51-200"
    SIZE_201_500 = "201-500"
    SIZE_501_1000 = "501-1000"
    SIZE_1001_5000 = "1001-5000"
    SIZE_5000_PLUS = "5000+"

class CompanyMemberRole(str, Enum):
    OWNER = "owner"
    ADMIN = "admin"
    HIRING_MANAGER = "hiring_manager"
    RECRUITER = "recruiter"
    MEMBER = "member"

class NotificationType(str, Enum):
    FOLLOW = "follow"
    MESSAGE = "message"
    APPLICATION = "application"
    INTERVIEW = "interview"
    JOB_MATCH = "job_match"
    ALERT = "alert"
    SYSTEM = "system"


# ============================================================
# User Profile Models
# ============================================================

class UserBase(BaseModel):
    email: EmailStr
    full_name: Optional[str] = None
    role: str = "jobseeker"
    is_active: bool = True


class UserCreate(UserBase):
    password: str = Field(min_length=6)


class User(UserBase):
    id: int
    avatar_url: Optional[str] = None
    provider: str = "email"
    headline: Optional[str] = None
    skills: Optional[str] = None
    location: Optional[str] = None
    bio: Optional[str] = None
    github_url: Optional[str] = None
    linkedin_url: Optional[str] = None
    twitter_url: Optional[str] = None
    dribbble_url: Optional[str] = None
    behance_url: Optional[str] = None
    medium_url: Optional[str] = None
    stackoverflow_url: Optional[str] = None
    portfolio_url: Optional[str] = None
    availability: str = "open"
    salary_min: int = 0
    salary_max: int = 0
    salary_currency: str = "INR"
    salary_equity: Optional[str] = None
    preferred_locations: Optional[str] = None
    preferred_job_types: Optional[str] = None
    preferred_work_modes: Optional[str] = None
    created_at: datetime
    last_login_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class UserInDB(User):
    password_hash: str


class UserProfileUpdate(BaseModel):
    full_name: Optional[str] = None
    headline: Optional[str] = None
    skills: Optional[str] = None
    location: Optional[str] = None
    bio: Optional[str] = None
    github_url: Optional[HttpUrl] = None
    linkedin_url: Optional[HttpUrl] = None
    twitter_url: Optional[HttpUrl] = None
    dribbble_url: Optional[HttpUrl] = None
    behance_url: Optional[HttpUrl] = None
    medium_url: Optional[HttpUrl] = None
    stackoverflow_url: Optional[HttpUrl] = None
    portfolio_url: Optional[HttpUrl] = None
    availability: Optional[UserAvailability] = None
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    salary_currency: Optional[str] = None
    salary_equity: Optional[str] = None
    preferred_locations: Optional[str] = None
    preferred_job_types: Optional[str] = None
    preferred_work_modes: Optional[str] = None
    avatar_url: Optional[HttpUrl] = None


class UserExperienceBase(BaseModel):
    company: str
    title: str
    location: Optional[str] = None
    description: Optional[str] = None
    start_date: str
    end_date: Optional[str] = None
    is_current: bool = False
    skills: Optional[str] = None


class UserExperienceCreate(UserExperienceBase):
    pass


class UserExperience(UserExperienceBase):
    id: int
    user_id: int
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class UserEducationBase(BaseModel):
    institution: str
    degree: str
    field_of_study: Optional[str] = None
    start_year: Optional[int] = None
    end_year: Optional[int] = None
    grade: Optional[str] = None
    description: Optional[str] = None


class UserEducationCreate(UserEducationBase):
    pass


class UserEducation(UserEducationBase):
    id: int
    user_id: int
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class UserCertificationBase(BaseModel):
    name: str
    issuer: str
    issue_date: str
    expiry_date: Optional[str] = None
    credential_id: Optional[str] = None
    credential_url: Optional[HttpUrl] = None


class UserCertificationCreate(UserCertificationBase):
    pass


class UserCertification(UserCertificationBase):
    id: int
    user_id: int
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class UserLanguageBase(BaseModel):
    language: str
    proficiency: LanguageProficiency = LanguageProficiency.CONVERSATIONAL


class UserLanguageCreate(UserLanguageBase):
    pass


class UserLanguage(UserLanguageBase):
    id: int
    user_id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PublicProfile(User):
    experience: List[UserExperience] = []
    education: List[UserEducation] = []
    certifications: List[UserCertification] = []
    languages: List[UserLanguage] = []
    connections_count: int = 0
    is_self: bool = False
    relationship_status: str = "none"


# ============================================================
# Resume Models
# ============================================================

class ResumeBase(BaseModel):
    filename: str
    file_type: str
    extracted_text: Optional[str] = None
    skills: Optional[List[str]] = None
    suggested_role: Optional[str] = None
    experience_years: float = 0
    seniority: Optional[str] = None
    skill_categories: Optional[Dict[str, List[str]]] = None


class ResumeCreate(ResumeBase):
    user_id: int
    file_path: Optional[str] = None


class Resume(ResumeBase):
    id: str
    user_id: int
    version: int = 1
    file_path: Optional[str] = None
    is_primary: bool = False
    is_public: bool = False
    share_token: Optional[str] = None
    share_expires: Optional[datetime] = None
    view_count: int = 0
    download_count: int = 0
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class ResumeShareRequest(BaseModel):
    expires_in_days: Optional[int] = 30
    password: Optional[str] = None


class ResumeShareResponse(BaseModel):
    share_url: str
    share_token: str
    expires_at: Optional[datetime] = None


# ============================================================
# Job & Company Models
# ============================================================

class CompanyBase(BaseModel):
    name: str
    description: Optional[str] = None
    website: Optional[HttpUrl] = None
    linkedin: Optional[HttpUrl] = None
    twitter: Optional[HttpUrl] = None
    github: Optional[HttpUrl] = None
    size: Optional[CompanySize] = None
    industry: Optional[str] = None
    founded_year: Optional[int] = None
    headquarters: Optional[str] = None
    benefits: Optional[List[str]] = None
    culture: Optional[List[str]] = None
    tech_stack: Optional[List[str]] = None


class CompanyCreate(CompanyBase):
    pass


class Company(CompanyBase):
    id: int
    slug: str
    logo_url: Optional[str] = None
    banner_url: Optional[str] = None
    is_verified: bool = False
    is_published: bool = False
    owner_id: Optional[int] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class CompanyMember(BaseModel):
    id: int
    company_id: int
    user_id: int
    role: CompanyMemberRole = CompanyMemberRole.MEMBER
    permissions: Optional[Dict[str, Any]] = None
    joined_at: datetime

    model_config = ConfigDict(from_attributes=True)


class JobPostingBase(BaseModel):
    title: str = Field(..., description="Job title")
    company: str = Field(..., description="Company name")
    location: str = Field(..., description="Job location")
    job_type: str = Field(default="full-time", description="Type of employment")
    work_mode: str = Field(default="onsite", description="Remote / onsite / hybrid")
    category: str = Field(default="other", description="Job category")
    salary: Optional[str] = Field(None, description="Salary range string")
    description: Optional[str] = Field(None, description="Job description")
    url: str = Field(..., description="Application URL")
    source: str = Field(default="employer", description="Source")
    skills: Optional[str] = None
    company_size: Optional[str] = None
    company_industry: Optional[str] = None
    company_logo: Optional[str] = None
    expires_at: Optional[str] = None
    # Enhanced fields
    seniority_level: Optional[str] = Field(default="mid", description="Seniority level")
    experience_min: Optional[int] = Field(default=0, description="Minimum years of experience")
    experience_max: Optional[int] = Field(default=10, description="Maximum years of experience")
    benefits: Optional[str] = Field(default="", description="Comma-separated benefits")
    application_deadline: Optional[str] = Field(default="", description="Application deadline (ISO date)")
    contact_person: Optional[str] = Field(default="", description="Hiring contact person name")
    application_instructions: Optional[str] = Field(default="", description="How to apply instructions")
    equal_opportunity_statement: Optional[str] = Field(default="", description="EEO statement")
    remote_policy: Optional[str] = Field(default="", description="Remote work policy details")
    relocation_assistance: Optional[str] = Field(default="", description="Relocation support info")
    visa_sponsorship: Optional[str] = Field(default="", description="Visa sponsorship info")
    screening_questions: Optional[str] = Field(default="", description="JSON array of screening questions")


class JobPostingCreate(JobPostingBase):
    pass


class JobPosting(JobPostingBase):
    uid: str
    verified: bool = False
    promoted: bool = False
    status: JobStatus = JobStatus.ACTIVE
    employer_id: int = 0
    views: int = 0
    applies: int = 0
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class JobPostingUpdate(BaseModel):
    title: Optional[str] = None
    location: Optional[str] = None
    job_type: Optional[str] = None
    work_mode: Optional[str] = None
    category: Optional[str] = None
    salary: Optional[str] = None
    description: Optional[str] = None
    skills: Optional[str] = None
    status: Optional[JobStatus] = None
    expires_at: Optional[str] = None


# ============================================================
# Employer API Key Models
# ============================================================

class EmployerAPIKeyCreate(BaseModel):
    name: str = Field(..., description="API key name")
    company_id: Optional[int] = Field(None, description="Associated company ID")
    rate_limit: int = Field(default=100, description="Requests per hour")
    expires_at: Optional[str] = Field(None, description="Expiration date (ISO format)")


class EmployerAPIKey(BaseModel):
    id: str
    company_id: Optional[int] = None
    name: str
    key_prefix: str  # First 8 chars for display
    rate_limit: int
    is_active: bool
    created_at: datetime
    last_used_at: Optional[str] = None
    expires_at: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# Employer Consent Models
# ============================================================

class EmployerConsentCreate(BaseModel):
    company_name: str = Field(..., description="Company name")
    company_domain: str = Field(..., description="Company domain (e.g., company.com)")
    contact_email: str = Field(..., description="Contact email")
    consent_type: str = Field(default="explicit", description="Type of consent")
    source_url: str = Field(..., description="Careers page URL")
    allowed_sources: str = Field(default="", description="JSON array of allowed source types")
    notes: Optional[str] = Field(None, description="Additional notes")
    company_id: Optional[int] = Field(None, description="Associated company ID")


class EmployerConsent(BaseModel):
    id: str
    company_id: Optional[int] = None
    company_name: str
    company_domain: str
    contact_email: str
    consent_type: str
    consent_date: datetime
    revoked_date: Optional[str] = None
    source_url: str
    allowed_sources: str
    notes: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# Employer Removal Request Models
# ============================================================

class EmployerRemovalRequestCreate(BaseModel):
    company_name: str = Field(..., description="Company name")
    company_domain: str = Field(..., description="Company domain")
    contact_email: str = Field(..., description="Contact email")
    job_uid: str = Field(default="", description="Specific job UID or empty for all")
    request_type: str = Field(..., description="remove_job, remove_all, pause, resume")
    reason: str = Field(default="", description="Reason for removal")


class EmployerRemovalRequest(BaseModel):
    id: str
    company_name: str
    company_domain: str
    contact_email: str
    job_uid: str
    request_type: str
    status: str
    reason: str
    requested_at: datetime
    processed_at: Optional[str] = None
    processed_by: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# Job Application Models
# ============================================================

class JobApplicationBase(BaseModel):
    job_uid: str
    job_title: str
    company: str
    resume_id: Optional[str] = None
    cover_letter: Optional[str] = None


class JobApplicationCreate(JobApplicationBase):
    pass


class JobApplicationUpdate(BaseModel):
    status: Optional[ApplicationStatus] = None
    stage: Optional[str] = None
    notes: Optional[str] = None
    employer_rating: Optional[int] = None
    employer_feedback: Optional[str] = None


class JobApplication(JobApplicationBase):
    id: str
    candidate_id: int
    status: ApplicationStatus = ApplicationStatus.APPLIED
    stage: str = "applied"
    source: str = "direct"
    notes: Optional[str] = None
    employer_rating: int = 0
    employer_feedback: Optional[str] = None
    applied_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# Interview Models
# ============================================================

class InterviewBase(BaseModel):
    application_id: str
    type: InterviewType = InterviewType.VIDEO
    scheduled_at: datetime
    duration_min: int = 60
    timezone: str = "UTC"
    meeting_link: Optional[str] = None
    location: Optional[str] = None
    interviewers: Optional[List[int]] = None


class InterviewCreate(InterviewBase):
    pass


class InterviewUpdate(BaseModel):
    scheduled_at: Optional[datetime] = None
    duration_min: Optional[int] = None
    meeting_link: Optional[str] = None
    location: Optional[str] = None
    interviewers: Optional[List[int]] = None
    status: Optional[InterviewStatus] = None
    feedback: Optional[str] = None
    rating: Optional[int] = None


class Interview(InterviewBase):
    id: str
    status: InterviewStatus = InterviewStatus.SCHEDULED
    feedback: Optional[str] = None
    rating: int = 0
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# Messaging & Network Models
# ============================================================

class SendMessagePayload(BaseModel):
    receiver_id: int = Field(..., description="Target user ID to receive the message")
    content: str = Field(..., min_length=1, max_length=2000, description="Message text")
    job_id_attachment: Optional[str] = Field(None, description="Optional attached job ID")


class MessageAttachment(BaseModel):
    id: str
    message_id: str
    filename: str
    file_type: str
    file_size: int
    file_path: str
    thumbnail: Optional[str] = None
    uploaded_by: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ConversationSummary(BaseModel):
    conversation_id: str
    other_user: PublicProfile
    last_message_text: str
    last_message_at: datetime
    unread_count: int

    model_config = ConfigDict(from_attributes=True)


class NetworkMember(BaseModel):
    id: int
    full_name: str
    headline: Optional[str] = None
    avatar_url: Optional[str] = None
    location: Optional[str] = None
    skills: Optional[str] = None
    bio: Optional[str] = None
    connections: int = 0
    status: str  # 'none', 'pending', 'incoming_pending', 'accepted', 'self'
    request_id: Optional[int] = None
    is_self: bool = False

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# Notification Models
# ============================================================

class NotificationBase(BaseModel):
    user_id: int
    type: NotificationType
    title: str
    message: str
    data: Optional[Dict[str, Any]] = None


class NotificationCreate(NotificationBase):
    pass


class Notification(NotificationBase):
    id: str
    is_read: bool = False
    read_at: Optional[datetime] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# Analytics Models
# ============================================================

class AnalyticsEvent(BaseModel):
    id: str
    user_id: Optional[int] = None
    event_type: str
    event_data: Optional[Dict[str, Any]] = None
    session_id: Optional[str] = None
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# Auth & Token Models
# ============================================================

class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    email: Optional[str] = None


class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None


# ============================================================
# Search & Filter Models
# ============================================================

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
    jobs: List[JobPosting]
    total: int
    page: int
    limit: int
    pages: int
    filters_applied: JobSearchParams


# ============================================================
# AI Matching Models
# ============================================================

class FitScoreRequest(BaseModel):
    job_id: str
    job_title: Optional[str] = None
    company: Optional[str] = None


class FitScoreResponse(BaseModel):
    job_id: str
    job_title: str
    company: str
    fit_score: int
    matched_skills: List[str]
    missing_skills: List[str]
    breakdown: Dict[str, int]
    gap_by_category: Dict[str, List[str]]


class MatchJobsResponse(BaseModel):
    success: bool
    resume_id: str
    suggested_role: Optional[str]
    experience_years: float
    count: int
    results: List[Dict[str, Any]]


# ============================================================
# Health Response
# ============================================================

class HealthResponse(BaseModel):
    status: str
    timestamp: str
    version: str
    sources: List[str]
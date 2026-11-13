"""
Data models for job listings.
"""
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional, List, Dict, Any
from enum import Enum
import uuid
import hashlib
import json


class JobSource(str, Enum):
    """Source of the job listing."""
    GREENHOUSE = "greenhouse"
    LEVER = "lever"
    WORKDAY = "workday"
    ICIMs = "icims"
    SMARTRECRUITERS = "smartrecruiters"
    BAMBOOHR = "bamboohr"
    JOBVITE = "jobvite"
    TALEO = "taleo"
    BRASSRING = "brassring"
    EIGHTFOLD = "eightfold"
    PHENOM = "phenom"
    CUSTOM = "custom"
    UNKNOWN = "unknown"


class JobType(str, Enum):
    """Type of employment."""
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    INTERNSHIP = "internship"
    TEMPORARY = "temporary"
    VOLUNTEER = "volunteer"
    UNKNOWN = "unknown"


class ExperienceLevel(str, Enum):
    """Experience level required."""
    ENTRY = "entry"
    JUNIOR = "junior"
    MID = "mid"
    SENIOR = "senior"
    LEAD = "lead"
    PRINCIPAL = "principal"
    EXECUTIVE = "executive"
    UNKNOWN = "unknown"


@dataclass
class Location:
    """Job location information."""
    raw: str = ""
    city: str = ""
    state: str = ""
    country: str = ""
    postal_code: str = ""
    remote: bool = False
    hybrid: bool = False
    timezone: str = ""
    
    def to_dict(self) -> Dict:
        return asdict(self)
    
    @classmethod
    def parse(cls, raw: str) -> "Location":
        """Parse location string into structured data."""
        loc = cls(raw=raw)
        raw_lower = raw.lower()
        
        # Remote detection
        if any(kw in raw_lower for kw in ["remote", "anywhere", "work from home", "wfh", "distributed"]):
            loc.remote = True
        if "hybrid" in raw_lower:
            loc.hybrid = True
            
        # Simple parsing - can be enhanced with geocoding
        parts = [p.strip() for p in raw.split(",")]
        if len(parts) >= 1:
            loc.city = parts[0]
        if len(parts) >= 2:
            loc.state = parts[1]
        if len(parts) >= 3:
            loc.country = parts[2]
            
        return loc


@dataclass
class Salary:
    """Salary information."""
    min_amount: Optional[float] = None
    max_amount: Optional[float] = None
    currency: str = "USD"
    period: str = "yearly"  # yearly, monthly, hourly
    raw: str = ""
    
    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class Job:
    """Normalized job listing."""
    # Core identifiers
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    external_id: str = ""  # ID from source ATS
    source: JobSource = JobSource.UNKNOWN
    source_url: str = ""
    
    # Basic info
    title: str = ""
    company: str = ""
    company_domain: str = ""
    department: str = ""
    team: str = ""
    
    # Details
    description: str = ""
    description_html: str = ""
    requirements: str = ""
    responsibilities: str = ""
    benefits: str = ""
    
    # Location & type
    location: Location = field(default_factory=Location)
    job_type: JobType = JobType.UNKNOWN
    experience_level: ExperienceLevel = ExperienceLevel.UNKNOWN
    
    # Compensation
    salary: Salary = field(default_factory=Salary)
    equity: str = ""
    
    # Metadata
    posted_date: Optional[datetime] = None
    updated_date: Optional[datetime] = None
    expires_date: Optional[datetime] = None
    scraped_date: datetime = field(default_factory=datetime.utcnow)
    
    # URLs
    apply_url: str = ""
    company_logo_url: str = ""
    
    # Tags & categorization
    tags: List[str] = field(default_factory=list)
    skills: List[str] = field(default_factory=list)
    categories: List[str] = field(default_factory=list)
    
    # Raw data for debugging
    raw_data: Dict[str, Any] = field(default_factory=dict)
    
    def __post_init__(self):
        """Generate deterministic ID from source + external_id."""
        if self.external_id and self.source != JobSource.UNKNOWN:
            content = f"{self.source.value}:{self.external_id}"
            self.id = hashlib.sha256(content.encode()).hexdigest()[:16]
    
    def to_dict(self) -> Dict:
        """Convert to dictionary for storage."""
        data = asdict(self)
        # Convert enums to values
        data["source"] = self.source.value
        data["job_type"] = self.job_type.value
        data["experience_level"] = self.experience_level.value
        data["location"] = self.location.to_dict()
        data["salary"] = self.salary.to_dict()
        # Convert datetime to ISO format
        for key in ["posted_date", "updated_date", "expires_date", "scraped_date"]:
            if data[key]:
                data[key] = data[key].isoformat() if isinstance(data[key], datetime) else data[key]
        return data
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)
    
    @classmethod
    def from_dict(cls, data: Dict) -> "Job":
        """Create Job from dictionary."""
        # Convert nested objects
        if "location" in data and isinstance(data["location"], dict):
            data["location"] = Location(**data["location"])
        if "salary" in data and isinstance(data["salary"], dict):
            data["salary"] = Salary(**data["salary"])
        # Convert enums
        if "source" in data:
            data["source"] = JobSource(data["source"])
        if "job_type" in data:
            data["job_type"] = JobType(data["job_type"])
        if "experience_level" in data:
            data["experience_level"] = ExperienceLevel(data["experience_level"])
        # Convert dates
        for key in ["posted_date", "updated_date", "expires_date", "scraped_date"]:
            if data.get(key) and isinstance(data[key], str):
                data[key] = datetime.fromisoformat(data[key])
        return cls(**data)
    
    def fingerprint(self) -> str:
        """Generate fingerprint for deduplication."""
        content = f"{self.company.lower()}|{self.title.lower()}|{self.location.raw.lower()}"
        return hashlib.sha256(content.encode()).hexdigest()[:16]
    
    def is_duplicate(self, other: "Job") -> bool:
        """Check if this job is a duplicate of another."""
        return self.fingerprint() == other.fingerprint()


@dataclass
class Company:
    """Company information."""
    name: str
    domain: str
    career_url: str = ""
    ats_platform: JobSource = JobSource.UNKNOWN
    ats_config: Dict[str, Any] = field(default_factory=dict)
    logo_url: str = ""
    description: str = ""
    size: str = ""
    industry: str = ""
    headquarters: Location = field(default_factory=Location)
    tags: List[str] = field(default_factory=list)
    scraped_date: datetime = field(default_factory=datetime.utcnow)
    active: bool = True
    
    def to_dict(self) -> Dict:
        data = asdict(self)
        data["ats_platform"] = self.ats_platform.value
        data["headquarters"] = self.headquarters.to_dict()
        data["scraped_date"] = self.scraped_date.isoformat()
        return data
    
    @classmethod
    def from_dict(cls, data: Dict) -> "Company":
        if "ats_platform" in data:
            data["ats_platform"] = JobSource(data["ats_platform"])
        if "headquarters" in data and isinstance(data["headquarters"], dict):
            data["headquarters"] = Location(**data["headquarters"])
        if "scraped_date" in data and isinstance(data["scraped_date"], str):
            data["scraped_date"] = datetime.fromisoformat(data["scraped_date"])
        return cls(**data)


@dataclass
class ScrapingResult:
    """Result of a scraping operation."""
    success: bool
    company: Company
    jobs: List[Job] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    stats: Dict[str, Any] = field(default_factory=dict)
    scraped_at: datetime = field(default_factory=datetime.utcnow)
    
    def to_dict(self) -> Dict:
        return {
            "success": self.success,
            "company": self.company.to_dict(),
            "jobs": [j.to_dict() for j in self.jobs],
            "errors": self.errors,
            "stats": self.stats,
            "scraped_at": self.scraped_at.isoformat(),
        }
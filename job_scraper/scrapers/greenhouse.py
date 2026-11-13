"""
Greenhouse.io scraper.
"""
from typing import List, Optional, Dict, Any, AsyncGenerator
from urllib.parse import urlparse
import re

from ..base import APIScraper, ScraperContext
from ...models import Job, Company, JobSource, Location, Salary
from ...config import ATS_PATTERNS


class GreenhouseScraper(APIScraper):
    """Scraper for Greenhouse.io job boards."""
    
    @property
    def source(self) -> JobSource:
        return JobSource.GREENHOUSE
    
    @property
    def name(self) -> str:
        return "Greenhouse"
    
    async def validate_company(self, company: Company) -> bool:
        """Check if company uses Greenhouse."""
        if company.ats_platform == JobSource.GREENHOUSE:
            return True
        
        # Try to detect from career URL
        if company.career_url:
            return await self._detect_from_url(company.career_url)
        
        return False
    
    async def _detect_from_url(self, url: str) -> bool:
        """Detect Greenhouse from URL patterns."""
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        
        # Direct Greenhouse domains
        if any(d in domain for d in ATS_PATTERNS["greenhouse"]["domains"]):
            return True
        
        # Check for Greenhouse embed patterns
        greenhouse_patterns = [
            r"boards\.greenhouse\.io",
            r"grnh\.se",
            r"greenhouse\.io/embed/job_board",
        ]
        
        for pattern in greenhouse_patterns:
            if re.search(pattern, url, re.IGNORECASE):
                return True
        
        return False
    
    def _extract_board_token(self, company: Company) -> Optional[str]:
        """Extract board token from company config or career URL."""
        # Check config first
        if company.ats_config.get("board_token"):
            return company.ats_config["board_token"]
        
        # Try to extract from career URL
        if company.career_url:
            # Pattern: https://boards.greenhouse.io/{board_token}
            # or https://{company}.grnh.se
            patterns = [
                r"boards\.greenhouse\.io/([^/?#]+)",
                r"([^.]+)\.grnh\.se",
                r"greenhouse\.io/embed/job_board\?for=([^&]+)",
            ]
            
            for pattern in patterns:
                match = re.search(pattern, company.career_url)
                if match:
                    return match.group(1)
        
        # Try company name as token (common pattern)
        return company.name.lower().replace(" ", "").replace(".", "").replace(",", "")
    
    def _build_api_url(self, company: Company) -> Optional[str]:
        """Build Greenhouse API URL."""
        board_token = self._extract_board_token(company)
        if not board_token:
            return None
        
        return f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs"
    
    def _parse_api_response(self, data: Dict, company: Company) -> List[Job]:
        """Parse Greenhouse API response."""
        jobs = []
        
        for job_data in data.get("jobs", []):
            job = self._parse_job(job_data, company)
            if job:
                jobs.append(job)
        
        return jobs
    
    def _parse_job(self, job_data: Dict, company: Company) -> Optional[Job]:
        """Parse a single job from Greenhouse API."""
        try:
            # Required fields
            external_id = str(job_data.get("id", ""))
            title = job_data.get("title", "")
            
            if not external_id or not title:
                return None
            
            # Location
            location_data = job_data.get("location", {})
            location_raw = location_data.get("name", "") if location_data else ""
            location = Location.parse(location_raw)
            
            # Check for remote
            if job_data.get("metadata", []):
                for meta in job_data["metadata"]:
                    if meta.get("name", "").lower() == "remote" and meta.get("value"):
                        location.remote = True
                        location.raw = f"{location_raw} (Remote)" if location_raw else "Remote"
            
            # Department
            departments = job_data.get("departments", [])
            department = departments[0].get("name", "") if departments else ""
            
            # Job type
            job_type_str = job_data.get("employment_type", "").lower()
            job_type = self._map_job_type(job_type_str)
            
            # Experience level (from metadata or title)
            experience_level = self._extract_experience_level(title, job_data)
            
            # Salary (if available in metadata)
            salary = self._extract_salary(job_data)
            
            # Build job
            job = self._create_job(
                company,
                external_id=external_id,
                title=title,
                source_url=f"https://boards.greenhouse.io/{self._extract_board_token(company)}/jobs/{external_id}",
                apply_url=job_data.get("absolute_url", ""),
                location=location,
                department=department,
                job_type=job_type,
                experience_level=experience_level,
                salary=salary,
                description=job_data.get("content", ""),
                description_html=job_data.get("content", ""),
                posted_date=self._parse_date(job_data.get("updated_at")),
                updated_date=self._parse_date(job_data.get("updated_at")),
                tags=[d.get("name", "") for d in job_data.get("departments", [])],
                raw_data=job_data,
            )
            
            return job
            
        except Exception as e:
            print(f"Error parsing Greenhouse job: {e}")
            return None
    
    def _map_job_type(self, type_str: str) -> str:
        """Map Greenhouse job type to our enum."""
        type_str = type_str.lower()
        if "full" in type_str:
            return "full_time"
        elif "part" in type_str:
            return "part_time"
        elif "contract" in type_str or "freelance" in type_str:
            return "contract"
        elif "intern" in type_str:
            return "internship"
        elif "temporary" in type_str or "temp" in type_str:
            return "temporary"
        return "unknown"
    
    def _extract_experience_level(self, title: str, job_data: Dict) -> str:
        """Extract experience level from title and metadata."""
        title_lower = title.lower()
        
        # Check metadata first
        for meta in job_data.get("metadata", []):
            if meta.get("name", "").lower() in ["level", "experience", "seniority"]:
                value = meta.get("value", "").lower()
                if value:
                    return self._normalize_level(value)
        
        # Check title
        if any(kw in title_lower for kw in ["principal", "staff", "distinguished"]):
            return "principal"
        elif any(kw in title_lower for kw in ["lead", "architect", "manager", "director", "head of", "vp", "vice president"]):
            return "lead"
        elif "senior" in title_lower or "sr." in title_lower:
            return "senior"
        elif any(kw in title_lower for kw in ["junior", "jr.", "entry", "graduate", "intern"]):
            return "junior"
        elif any(kw in title_lower for kw in ["associate", "analyst", "coordinator"]):
            return "entry"
        
        return "mid"
    
    def _normalize_level(self, level: str) -> str:
        """Normalize experience level string."""
        level = level.lower()
        if "principal" in level or "staff" in level:
            return "principal"
        elif "lead" in level or "architect" in level:
            return "lead"
        elif "senior" in level:
            return "senior"
        elif "mid" in level or "intermediate" in level:
            return "mid"
        elif "junior" in level or "entry" in level:
            return "junior"
        elif "exec" in level or "director" in level or "vp" in level:
            return "executive"
        return "unknown"
    
    def _extract_salary(self, job_data: Dict) -> Salary:
        """Extract salary from job metadata."""
        salary = Salary()
        
        for meta in job_data.get("metadata", []):
            name = meta.get("name", "").lower()
            value = meta.get("value", "")
            
            if "salary" in name or "compensation" in name or "pay" in name:
                salary.raw = value
                # Try to parse range
                import re
                matches = re.findall(r"[\$€£]?\s*(\d+(?:,\d{3})*(?:\.\d+)?)", value)
                if len(matches) >= 2:
                    salary.min_amount = float(matches[0].replace(",", ""))
                    salary.max_amount = float(matches[1].replace(",", ""))
                    salary.currency = "USD"  # Default
                elif len(matches) == 1:
                    salary.min_amount = float(matches[0].replace(",", ""))
                    salary.max_amount = float(matches[0].replace(",", ""))
        
        return salary
    
    def _parse_date(self, date_str: Optional[str]):
        """Parse ISO date string."""
        if not date_str:
            return None
        try:
            from datetime import datetime
            return datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        except:
            return None
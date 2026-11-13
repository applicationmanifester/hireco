"""
Lever.co scraper.
"""
from typing import List, Optional, Dict, Any, AsyncGenerator
from urllib.parse import urlparse
import re

from ..base import APIScraper, ScraperContext
from ...models import Job, Company, JobSource, Location, Salary
from ...config import ATS_PATTERNS


class LeverScraper(APIScraper):
    """Scraper for Lever.co job boards."""
    
    @property
    def source(self) -> JobSource:
        return JobSource.LEVER
    
    @property
    def name(self) -> str:
        return "Lever"
    
    async def validate_company(self, company: Company) -> bool:
        """Check if company uses Lever."""
        if company.ats_platform == JobSource.LEVER:
            return True
        
        if company.career_url:
            return await self._detect_from_url(company.career_url)
        
        return False
    
    async def _detect_from_url(self, url: str) -> bool:
        """Detect Lever from URL patterns."""
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        
        if any(d in domain for d in ATS_PATTERNS["lever"]["domains"]):
            return True
        
        # Check for Lever embed patterns
        lever_patterns = [
            r"jobs\.lever\.co",
            r"lever\.co/embed",
        ]
        
        for pattern in lever_patterns:
            if re.search(pattern, url, re.IGNORECASE):
                return True
        
        return False
    
    def _extract_company_slug(self, company: Company) -> Optional[str]:
        """Extract company slug from company config or career URL."""
        # Check config first
        if company.ats_config.get("company_slug"):
            return company.ats_config["company_slug"]
        
        # Try to extract from career URL
        if company.career_url:
            # Pattern: https://jobs.lever.co/{company_slug}
            # or https://{company_slug}.lever.co
            patterns = [
                r"jobs\.lever\.co/([^/?#]+)",
                r"([^.]+)\.lever\.co",
                r"lever\.co/([^/?#]+)",
            ]
            
            for pattern in patterns:
                match = re.search(pattern, company.career_url)
                if match:
                    return match.group(1)
        
        # Try company name as slug
        return company.name.lower().replace(" ", "-").replace(".", "").replace(",", "")
    
    def _build_api_url(self, company: Company) -> Optional[str]:
        """Build Lever API URL."""
        company_slug = self._extract_company_slug(company)
        if not company_slug:
            return None
        
        return f"https://api.lever.co/v0/postings/{company_slug}?mode=json"
    
    def _parse_api_response(self, data: Dict, company: Company) -> List[Job]:
        """Parse Lever API response."""
        jobs = []
        
        # Lever returns a list directly
        if isinstance(data, list):
            postings = data
        else:
            postings = data.get("postings", data.get("data", []))
        
        for job_data in postings:
            job = self._parse_job(job_data, company)
            if job:
                jobs.append(job)
        
        return jobs
    
    def _parse_job(self, job_data: Dict, company: Company) -> Optional[Job]:
        """Parse a single job from Lever API."""
        try:
            external_id = job_data.get("id", "")
            title = job_data.get("text", "")
            
            if not external_id or not title:
                return None
            
            # Location
            location_raw = ""
            categories = job_data.get("categories", {})
            if categories.get("location"):
                location_raw = categories["location"]
            elif categories.get("team"):  # Sometimes location is in team
                location_raw = categories["team"]
            
            location = Location.parse(location_raw)
            
            # Check for remote
            commitment = categories.get("commitment", "").lower()
            if "remote" in commitment:
                location.remote = True
            
            # Also check description for remote keywords
            description = job_data.get("description", "")
            if description and any(kw in description.lower() for kw in ["remote", "work from home", "distributed team"]):
                location.remote = True
            
            # Department/Team
            department = categories.get("team", "") or categories.get("department", "")
            
            # Job type
            job_type = self._map_job_type(categories.get("commitment", ""))
            
            # Experience level
            experience_level = self._extract_experience_level(title, description)
            
            # Salary (rarely in Lever, but check)
            salary = Salary()
            
            # Posted date
            posted_date = self._parse_date(job_data.get("createdAt"))
            updated_date = self._parse_date(job_data.get("updatedAt"))
            
            # Apply URL
            apply_url = job_data.get("applyUrl") or job_data.get("hostedUrl", "")
            
            job = self._create_job(
                company,
                external_id=external_id,
                title=title,
                source_url=apply_url,
                apply_url=apply_url,
                location=location,
                department=department,
                job_type=job_type,
                experience_level=experience_level,
                salary=salary,
                description=description,
                description_html=job_data.get("descriptionHtml", ""),
                posted_date=posted_date,
                updated_date=updated_date,
                tags=[categories.get("team", ""), categories.get("department", "")],
                raw_data=job_data,
            )
            
            return job
            
        except Exception as e:
            print(f"Error parsing Lever job: {e}")
            return None
    
    def _map_job_type(self, commitment: str) -> str:
        """Map Lever commitment to our job type."""
        commitment = commitment.lower()
        if "full" in commitment:
            return "full_time"
        elif "part" in commitment:
            return "part_time"
        elif "contract" in commitment or "freelance" in commitment:
            return "contract"
        elif "intern" in commitment:
            return "internship"
        elif "temporary" in commitment or "temp" in commitment:
            return "temporary"
        return "unknown"
    
    def _extract_experience_level(self, title: str, description: str) -> str:
        """Extract experience level from title and description."""
        title_lower = title.lower()
        desc_lower = description.lower()
        
        # Check title first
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
        
        # Check description for experience requirements
        if "years of experience" in desc_lower:
            import re
            matches = re.findall(r"(\d+)\+?\s*years?", desc_lower)
            if matches:
                years = max(int(m) for m in matches)
                if years >= 10:
                    return "principal"
                elif years >= 7:
                    return "lead"
                elif years >= 5:
                    return "senior"
                elif years >= 2:
                    return "mid"
                else:
                    return "junior"
        
        return "mid"
    
    def _parse_date(self, timestamp: Optional[int]) -> Optional[str]:
        """Parse Unix timestamp (milliseconds) to ISO string."""
        if not timestamp:
            return None
        try:
            from datetime import datetime
            # Lever uses milliseconds
            return datetime.fromtimestamp(timestamp / 1000).isoformat()
        except:
            return None
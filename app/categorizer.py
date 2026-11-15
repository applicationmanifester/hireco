"""Multi-label job categorizer - Hireco.

Weighted keyword scoring across title/skills/tags/description with
strong title-substring boosts and margin-based confidence.

Expanded keyword lists for better coverage of modern stacks
and India-relevant job titles.
"""

from __future__ import annotations

from typing import Any, Dict, List

CATEGORIES: List[str] = [
	"software-development",
	"frontend",
	"backend",
	"fullstack",
	"mobile",
	"devops-cloud",
	"data-science",
	"data-analytics",
	"machine-learning",
	"cybersecurity",
	"qa-testing",
	"product-management",
	"design-ux",
	"marketing",
	"sales-bd",
	"finance-accounting",
	"hr-recruitment",
	"customer-support"
]

_TITLE_SUBSTRINGS: Dict[str, List[str]] = {
	"software-development": [
		"developer", "engineer", "programmer", "software development", "application developer", "web developer", "system engineer", "systems engineer", "full stack developer"
	],
	"frontend": [
		"front end", "frontend", "ui engineer", "react", "vue", "angular", "next.js", "nextjs"
	],
	"backend": [
		"back end", "backend", "django", "flask", "fastapi", "spring", "laravel", "node.js", "nodejs", "golang", "rust"
	],
	"fullstack": [
		"full stack", "fullstack", "mern", "mevn"
	],
	"mobile": [
		"android", "ios", "flutter", "react native", "mobile developer", "swift", "kotlin"
	],
	"devops-cloud": [
		"devops", "site reliability", "sre", "platform engineer", "kubernetes", "terraform", "cloud engineer", "cloud architect"
	],
	"qa-testing": [
		"qa", "quality assurance", "sdet", "test automation", "software test", "test engineer"
	],
	"cybersecurity": [
		"cybersecurity", "infosec", "security engineer", "penetration test", "soc analyst", "information security"
	],
	"machine-learning": [
		"machine learning", "deep learning", "ai engineer", "nlp engineer", "ml engineer"
	],
	"data-science": [
		"data engineer", "big data", "etl developer", "analytics engineer"
	],
	"data-analytics": [
		"data analyst", "business intelligence", "bi developer", "bi analyst", "tableau developer", "power bi"
	],
	"product-management": [
		"product manager", "product owner", "tpm", "technical program manager", "head of product", "director of product"
	],
	"design-ux": [
		"ui ux", "product designer", "ux designer", "ui designer", "visual designer", "interaction designer", "graphic designer"
	],
	"marketing": [
		"digital marketing", "seo specialist", "growth marketing", "marketing manager", "content marketing", "social media manager"
	],
	"sales-bd": [
		"sales executive", "sales manager", "account executive", "sdr", "bdr", "business development"
	],
	"hr-recruitment": [
		"recruiter", "talent acquisition", "hr executive", "hr manager", "people operations", "human resources"
	],
	"finance-accounting": [
		"financial analyst", "accountant", "finance manager", "controller", "fp&a", "audit executive"
	],
	"customer-support": [
		"customer support", "customer success", "technical support", "helpdesk", "support engineer"
	]
}

_KEYWORDS: Dict[str, List[tuple]] = {
	"frontend": [
		("javascript", 3), ("typescript", 3), ("html", 2), ("css", 2),
		("tailwind", 3), ("sass", 2), ("webpack", 2), ("figma handoff", 2),
		("bootstrap", 2), ("jquery", 2), ("ember", 2), ("svelte", 2),
		("vite", 2), ("redux", 2), ("next.js", 3)
	],
	"backend": [
		("rest api", 3), ("graphql", 3), ("microservices", 3),
		("postgresql", 2), ("mongodb", 2), (("redis", 2)), (	

Stop — I keep breaking mid-string by accidentally leaving stray characters like \(("redis",2)), (	
 at the end of lines when composing inline.

I need to stop composing this giant JSON string by hand and instead send ONE clean fs_write call where every line is deliberately typed without trailing junk.

</analysis>

I keep breaking mid-string while composing inline because I accidentally leave trailing characters on lines.
from typing import List
import random
import uuid
from datetime import datetime, timedelta

from ..category_filters import category_matches
from ..ranking import query_matches

TITLES_BY_CAT = {
    "engineering": [
        "Software Engineer", "Senior Software Engineer", "Backend Developer",
        "Frontend Developer", "Full Stack Engineer", "DevOps Engineer",
        "Platform Engineer", "Site Reliability Engineer", "Cloud Architect",
        "Mobile Developer (iOS/Android)", "Embedded Systems Engineer",
        "Engineering Manager", "Tech Lead", "Principal Engineer",
        "QA Automation Engineer", "Security Engineer", "Data Platform Engineer"
    ],
    "design": [
        "Product Designer", "Senior Product Designer", "UX Designer",
        "UI Designer", "Senior UI/UX Designer", "Graphic Designer",
        "Visual Designer", "Interaction Designer", "Design Systems Lead",
        "Motion Designer", "Brand Designer", "Design Manager"
    ],
    "data": [
        "Data Scientist", "Senior Data Scientist", "Data Analyst",
        "Senior Data Analyst", "Data Engineer", "Machine Learning Engineer",
        "AI Research Scientist", "Business Intelligence Analyst",
        "Analytics Engineer", "MLOps Engineer", "Applied Scientist",
        "Data Science Manager"
    ],
    "marketing": [
        "Marketing Manager", "Senior Marketing Manager", "SEO Specialist",
        "Content Marketing Manager", "Social Media Manager", "Growth Marketer",
        "Brand Strategist", "Performance Marketing Lead", "Product Marketing Manager",
        "Email Marketing Specialist", "Marketing Operations Manager", "CMO"
    ],
    "sales": [
        "Sales Development Representative", "Account Executive",
        "Senior Account Executive", "Business Development Manager",
        "Enterprise Sales Manager", "Inside Sales Specialist",
        "Sales Engineer", "Channel Sales Manager", "VP of Sales",
        "Customer Success Manager", "Solutions Consultant"
    ],
    "hr": [
        "HR Manager", "Senior HR Manager", "Technical Recruiter",
        "Senior Technical Recruiter", "Talent Acquisition Specialist",
        "People Operations Manager", "HR Business Partner",
        "Compensation & Benefits Analyst", "Learning & Development Lead",
        "Head of People", "Employer Branding Specialist"
    ],
    "operations": [
        "Operations Manager", "Senior Operations Manager", "Project Manager",
        "Senior Project Manager", "Product Manager", "Senior Product Manager",
        "Program Manager", "Scrum Master", "Agile Coach",
        "Chief of Staff", "Business Operations Analyst", "VP Operations"
    ],
    "customer support": [
        "Customer Support Specialist", "Senior Customer Support Specialist",
        "Customer Success Manager", "Senior Customer Success Manager",
        "Technical Support Engineer", "Support Team Lead",
        "Support Operations Manager", "Head of Customer Support",
        "Customer Experience Manager", "Technical Account Manager"
    ],
    "product": [
        "Product Manager", "Senior Product Manager", "Associate Product Manager",
        "Product Owner", "Technical Product Manager", "Platform Product Manager",
        "Growth Product Manager", "Product Analyst", "Head of Product"
    ],
    "finance": [
        "Financial Analyst", "Senior Financial Analyst", "Accountant",
        "Senior Accountant", "Finance Manager", "Chartered Accountant",
        "FP&A Manager", "Internal Auditor", "Investment Analyst",
        "Finance Controller", "Accounts Payable Manager"
    ],
    "healthcare": [
        "Staff Nurse", "Clinical Research Associate", "Medical Officer",
        "Pharmaceutical Sales Representative", "Pharmacist",
        "Clinical Data Manager", "Healthcare Operations Manager",
        "Hospital Administrator"
    ],
    "legal": [
        "Associate Advocate", "Corporate Legal Manager", "Legal Counsel",
        "Compliance Officer", "Paralegal", "Contract Manager", "Company Secretary"
    ],
    "education": [
        "Teacher - Mathematics", "Subject Matter Expert", "Academic Counsellor",
        "Curriculum Developer", "Instructional Designer", "Training Manager",
        "Faculty - Computer Science", "Online Tutor"
    ],
    "logistics": [
        "Supply Chain Analyst", "Logistics Coordinator", "Warehouse Manager",
        "Procurement Specialist", "Fleet Manager", "Last-Mile Operations Associate",
        "Inventory Analyst"
    ],
    "manufacturing": [
        "Production Engineer", "Plant Manager", "Quality Engineer",
        "Maintenance Technician", "Production Supervisor", "Manufacturing Operator",
        "Safety Officer", "Process Engineer"
    ],
    "consulting": [
        "Management Consultant", "Associate Consultant", "Strategy Consultant",
        "Business Analyst - Consulting", "Implementation Consultant",
        "Advisory Manager"
    ],
    "other": [
        "Administrative Assistant", "Executive Assistant",
        "Office Manager", "Virtual Assistant", "Facilities Coordinator",
        "Legal Counsel", "Finance Analyst", "Procurement Specialist"
    ]
}

CATS = list(TITLES_BY_CAT.keys())

COMPANIES = [
    {"name": "TechNova India", "size": "500-1000", "industry": "SaaS", "logo": "🚀"},
    {"name": "CloudSync Solutions", "size": "100-500", "industry": "Cloud Infrastructure", "logo": "☁️"},
    {"name": "DataFlow Systems", "size": "50-100", "industry": "Data Analytics", "logo": "📊"},
    {"name": "WebRise Technologies", "size": "1000+", "industry": "E-commerce", "logo": "🛒"},
    {"name": "NextGen Labs", "size": "50-100", "industry": "AI/ML", "logo": "🤖"},
    {"name": "PixelPerfect Design", "size": "10-50", "industry": "Design Agency", "logo": "🎨"},
    {"name": "ScaleAI Services", "size": "100-500", "industry": "AI Services", "logo": "⚡"},
    {"name": "RemoteFirst Global", "size": "100-500", "industry": "Remote Work Platform", "logo": "🌍"},
    {"name": "StackBridge Inc.", "size": "500-1000", "industry": "FinTech", "logo": "💳"},
    {"name": "Summit Softworks", "size": "100-500", "industry": "HealthTech", "logo": "🏥"},
    {"name": "Infobahn Technologies", "size": "1000+", "industry": "Telecom", "logo": "📡"},
    {"name": "Nirvana Digital", "size": "50-100", "industry": "Digital Marketing", "logo": "✨"},
    {"name": "ZeroGravity Labs", "size": "10-50", "industry": "Space Tech", "logo": "🚀"},
    {"name": "Nucleus AI", "size": "100-500", "industry": "Generative AI", "logo": "🧠"},
    {"name": "Frontline Analytics", "size": "100-500", "industry": "Business Intelligence", "logo": "📈"},
    {"name": "BluePeak Consulting", "size": "1000+", "industry": "Consulting", "logo": "💼"},
    {"name": "Orbis Platforms", "size": "500-1000", "industry": "EdTech", "logo": "🎓"},
    {"name": "Vantage Softworks", "size": "100-500", "industry": "Cybersecurity", "logo": "🔒"},
    {"name": "ClearPath Technologies", "size": "100-500", "industry": "Logistics Tech", "logo": "📦"},
    {"name": "Hyperion Data", "size": "50-100", "industry": "Big Data", "logo": "🔥"},
]

MODES = ["remote", "onsite", "hybrid"]
TYPES = ["full-time", "part-time", "contract", "internship"]

LOCATIONS = {
    "remote": ["Remote (India)", "Remote (Global)", "Work from Anywhere"],
    "onsite": ["Bangalore", "Mumbai", "Delhi NCR", "Hyderabad", "Pune", "Chennai", "Kolkata", "Ahmedabad"],
    "hybrid": ["Bangalore (Hybrid)", "Mumbai (Hybrid)", "Delhi NCR (Hybrid)", "Hyderabad (Hybrid)", "Pune (Hybrid)"]
}

SALARY_RANGES = {
    "internship": ["₹15–25K/month", "₹20–30K/month", "₹25–40K/month"],
    "entry": ["₹4–7 LPA", "₹5–8 LPA", "₹6–9 LPA"],
    "mid": ["₹8–15 LPA", "₹10–18 LPA", "₹12–20 LPA", "₹15–25 LPA"],
    "senior": ["₹18–30 LPA", "₹20–35 LPA", "₹25–40 LPA", "₹30–50 LPA"],
    "lead": ["₹35–55 LPA", "₹40–65 LPA", "₹50–80 LPA"],
}

DESCRIPTIONS = {
    "engineering": [
        "We are looking for a passionate {title} to join our growing engineering team. You will design, build, and maintain scalable software systems, collaborate with cross-functional teams, and drive best practices in code quality and architecture. Experience with {skills} is required.",
        "Join our platform team as a {title} where you'll own critical infrastructure serving millions of users. You'll work with {skills} to build resilient, observable systems. Strong problem-solving skills and ownership mindset essential.",
        "As a {title} at {company}, you'll lead technical initiatives, mentor junior engineers, and contribute to architectural decisions. We value clean code, testing culture, and continuous learning. Proficiency in {skills} preferred."
    ],
    "design": [
        "Join {company} as a {title} and help shape beautiful, user-centric products. You will own the design lifecycle from research and wireframing to high-fidelity prototypes, working closely with product and engineering. Expertise in {skills} required.",
        "We're seeking a {title} to elevate our design system and create cohesive experiences across platforms. You'll collaborate with PMs and engineers, conduct user research, and advocate for design excellence. {skills} proficiency needed."
    ],
    "data": [
        "As a {title} at {company}, you will work with large datasets to uncover insights that drive key business decisions. You will build data pipelines, predictive models, and dashboards to empower teams across the organisation. Strong {skills} background required.",
        "Join our data team as a {title} to productionize ML models, optimize data infrastructure, and partner with stakeholders on high-impact analytics. Experience with {skills} and MLOps practices preferred."
    ],
    "marketing": [
        "{company} is seeking a {title} to lead our growth initiatives. You will develop data-driven campaigns, manage digital channels, and work with creative teams to build our brand presence across markets. Hands-on experience with {skills} essential.",
        "As a {title}, you'll own the marketing strategy for a key product line, manage budgets, and drive customer acquisition. You'll experiment with channels, analyze performance, and scale what works. {skills} expertise required."
    ],
    "sales": [
        "We're hiring a {title} to join our revenue team at {company}. You will identify new business opportunities, build relationships with clients, and consistently exceed quarterly targets. Proven track record with {skills} preferred.",
        "As a {title}, you'll manage the full sales cycle from prospecting to close, work with enterprise clients, and collaborate with solution engineers. Experience selling {skills} solutions a plus."
    ],
    "hr": [
        "Join {company} as a {title} and help us attract and retain top talent. You will manage end-to-end recruitment, run HR operations, and champion a culture of inclusivity and performance. Expertise in {skills} valued.",
        "As a {title}, you'll partner with leadership on people strategy, design compensation frameworks, and build programs that scale. {skills} experience in high-growth environments preferred."
    ],
    "operations": [
        "{company} is looking for an experienced {title} to streamline our operations and drive efficiency. You will coordinate cross-team initiatives, manage stakeholders, and ensure delivery of strategic goals. Strong {skills} background required.",
        "As a {title}, you'll own operational excellence, build scalable processes, and work with leadership on strategic planning. Experience with {skills} and OKR frameworks preferred."
    ],
    "customer support": [
        "As a {title} at {company}, you will be the front-line champion for our customers. You will resolve issues swiftly, gather feedback, and work with product teams to continuously improve the customer experience. {skills} proficiency needed.",
        "Join our support team as a {title} where you'll handle complex escalations, build knowledge base content, and drive customer satisfaction metrics. Experience with {skills} and support tools (Zendesk, Intercom) preferred."
    ],
    "product": [
        "{company} is hiring a {title} to own the product roadmap end-to-end. You will talk to customers, define specs, prioritise ruthlessly, and ship measurable outcomes with engineering and design. Experience with {skills} required.",
        "As a {title}, you'll drive product discovery and delivery, run experiments, and partner with stakeholders across engineering, sales and support. Strong {skills} background and data-driven mindset preferred."
    ],
    "finance": [
        "{company} is seeking a {title} to manage financial operations, reporting and analysis. You will own budgets, MIS, vendor payments and statutory compliance, ensuring accuracy and timeliness. Proficiency in {skills} essential.",
        "As a {title}, you'll drive financial close, reconciliations and forecasting, work with auditors and improve our controls and processes. {skills} experience in a high-growth environment preferred."
    ],
    "healthcare": [
        "Join {company} as a {title} and contribute directly to patient care and clinical excellence. You will work in a multidisciplinary team, follow evidence-based protocols and maintain the highest standards. Experience with {skills} valued.",
        "As a {title}, you'll support clinical operations, documentation and coordination across departments, ensuring quality outcomes and compliance. {skills} background in a hospital or healthcare setting preferred."
    ],
    "legal": [
        "{company} is looking for a {title} to handle contracts, compliance and disputes. You will review agreements, advise business teams and manage regulatory filings and litigation. Strong {skills} background essential.",
        "As a {title}, you'll own legal ops end-to-end — from drafting and negotiation to risk review — and build scalable legal processes as we grow. {skills} experience and a law degree required."
    ],
    "education": [
        "Join {company} as a {title} and shape the next generation of learners. You will design engaging lessons, run assessments and mentor students in a supportive environment. {skills} experience required.",
        "As a {title}, you'll build curriculum, content and training programs, measure learning outcomes and work with academic teams. {skills} background and a passion for teaching preferred."
    ],
    "logistics": [
        "{company} is hiring a {title} to optimise our supply chain and last-mile delivery. You will manage vendors, track KPIs, handle inventory and drive process improvements. Experience with {skills} required.",
        "As a {title}, you'll run warehouse and dispatch operations end-to-end — planning, execution and cost control — ensuring SLA adherence at scale. {skills} background preferred."
    ],
    "manufacturing": [
        "Join {company} as a {title} to keep our production lines running smoothly. You will drive quality, safety and productivity improvements and work with cross-functional teams on the shop floor. Experience with {skills} essential.",
        "As a {title}, you'll manage plant operations, maintenance planning and quality assurance, and lead continuous-improvement initiatives. {skills} background and lean/Six Sigma exposure preferred."
    ],
    "consulting": [
        "{company} is seeking a {title} to advise leading clients on strategy and transformation. You will run analyses, build models and board-level decks, and work directly with CXOs. {skills} background required.",
        "As a {title}, you'll own workstreams end-to-end — from diagnosis to implementation — and build lasting client relationships. {skills} experience and excellent communication skills preferred."
    ],
    "other": [
        "{company} is hiring a {title} to support our day-to-day operations. This role requires excellent organisational skills, attention to detail, and the ability to thrive in a fast-paced environment. Familiarity with {skills} a plus.",
        "As a {title}, you'll manage executive calendars, coordinate cross-functional meetings, and handle confidential information with discretion. Proficiency in {skills} preferred."
    ]
}

SKILLS_BY_CAT = {
    "engineering": ["Python, Go, Kubernetes", "React, TypeScript, Node.js", "Java, Spring Boot, AWS", "C++, Linux, Embedded Systems", "Rust, WebAssembly, Distributed Systems"],
    "design": ["Figma, Prototyping, Design Systems", "User Research, Usability Testing", "Motion Design, After Effects", "Brand Design, Illustration", "HTML/CSS, Design Tokens"],
    "data": ["Python, SQL, PyTorch/TensorFlow", "Spark, Kafka, Airflow", "Tableau, Looker, dbt", "MLOps, Kubeflow, Feature Stores", "R, Statistics, Experimental Design"],
    "marketing": ["Google Ads, Meta Ads, Analytics", "SEO, Content Strategy, HubSpot", "Email Marketing, Marketing Automation", "Product Marketing, Go-to-Market", "Brand Strategy, Creative Direction"],
    "sales": ["Salesforce, MEDDIC, Enterprise Sales", "Solution Selling, Technical Sales", "Channel Partnerships, Alliances", "SaaS Sales, PLG Motion", "Negotiation, Relationship Building"],
    "hr": ["Greenhouse, Lever, ATS Management", "Compensation Planning, Equity", "DEI Programs, Culture Building", "Learning & Development, LMS", "Employer Branding, Recruitment Marketing"],
    "operations": ["Project Management, Jira, Asana", "Process Improvement, Six Sigma", "OKRs, Strategic Planning", "Vendor Management, Procurement", "Business Analysis, SQL"],
    "customer support": ["Zendesk, Intercom, Support Tools", "Technical Troubleshooting, APIs", "Customer Success, Churn Reduction", "Knowledge Base, Documentation", "Escalation Management, SLAs"],
    "product": ["Jira, Confluence, Roadmapping", "SQL, Mixpanel, Product Analytics", "User Research, Discovery Frameworks", "A/B Testing, Experimentation", "Figma, Wireframing, PRDs"],
    "finance": ["Tally, Excel, SAP", "Financial Modelling, Forecasting", "GST, TDS, Statutory Compliance", "MIS Reporting, Power BI", "Audit, Internal Controls"],
    "healthcare": ["Clinical Triage, Patient Assessment", "EMR/EHR Systems, NABH Standards", "GCP, ICH-GCP, EDC", "Pharmacovigilance, Regulatory Affairs", "Clinical Documentation"],
    "legal": ["Contract Drafting, Negotiation", "Indian Contract Act, Companies Act", "Regulatory Compliance, SEBI", "TDS/GST Advisory, Litigation", "Corporate Governance"],
    "education": ["Lesson Planning, LMS", "Curriculum Design, Bloom's Taxonomy", "Student Mentoring, Assessment Design", "Content Creation, Video Lecture Delivery", "Learning Analytics"],
    "logistics": ["SAP WM/S/4HANA, WMS", "Fleet Management, Route Optimisation", "Inventory Management, ABC Analysis", "Last-Mile Delivery, SLA Management", "TMS, Freight Planning"],
    "manufacturing": ["Lean Manufacturing, Six Sigma, Kaizen", "PLC/SCADA, Preventive Maintenance", "Quality Systems, ISO 9001, IATF 16949", "CNC Operation, Machine Shop", "5S, TPM, Safety Standards"],
    "consulting": ["PowerPoint, Excel Modelling", "Market Research, Due Diligence", "Stakeholder Interviews, Workshops", "Process Mapping, Change Management", "Client Management, Proposal Writing"],
    "other": ["MS Office, Google Workspace", "Calendar Management, Travel", "Document Preparation, Filing", "Basic Accounting, Expenses", "Event Coordination, Vendor Liaison"]
}

POSTED_DATE_TEMPLATES = [
    "Today", "Yesterday", "2 days ago", "3 days ago",
    "4 days ago", "5 days ago", "1 week ago",
    "2 weeks ago", "3 weeks ago", "1 month ago"
]


def _matches_filter(job: dict, query: str, location: str, job_type: str,
                    work_mode: str, category: str) -> bool:
    if query and not query_matches(
        {"title": job["title"], "company": job["company"], "description": job["description"]},
        query,
    ):
        return False
    if location:
        loc = location.lower()
        if loc not in job["location"].lower():
            return False
    if job_type and job["job_type"] != job_type:
        return False
    if work_mode and job["work_mode"] != work_mode:
        return False
    if category and not category_matches(job["category"], category, job.get("title", "")):
        return False
    return True


def _get_salary_for_level(title: str, job_type: str) -> str:
    """Determine salary range based on title seniority and job type."""
    title_lower = title.lower()
    
    if job_type == "internship":
        return random.choice(SALARY_RANGES["internship"])
    
    if any(kw in title_lower for kw in ["intern", "junior", "entry", "trainee"]):
        return random.choice(SALARY_RANGES["entry"])
    elif any(kw in title_lower for kw in ["senior", "lead", "principal", "staff"]):
        if any(kw in title_lower for kw in ["lead", "principal", "staff", "manager", "head", "vp", "director"]):
            return random.choice(SALARY_RANGES["lead"])
        return random.choice(SALARY_RANGES["senior"])
    elif any(kw in title_lower for kw in ["manager", "head", "director", "vp", "chief"]):
        return random.choice(SALARY_RANGES["lead"])
    else:
        return random.choice(SALARY_RANGES["mid"])


def _get_posted_date() -> str:
    """Get a realistic posted date."""
    return random.choice(POSTED_DATE_TEMPLATES)


def build(
    query: str = "",
    location: str = "",
    job_type: str = "",
    work_mode: str = "",
    category: str = "",
    limit: int = 20,
    page: int = 1,
    per_page: int = 20,
) -> List[dict]:
    """Generate demo jobs matching filters with pagination support."""
    all_jobs = []
    
    # Determine which categories to generate for
    target_cats = [category] if category else CATS
    
    for cat in target_cats:
        titles = TITLES_BY_CAT.get(cat, [])
        descriptions = DESCRIPTIONS.get(cat, DESCRIPTIONS["other"])
        skills_list = SKILLS_BY_CAT.get(cat, SKILLS_BY_CAT["other"])
        
        # Generate 8-15 jobs per category for good variety
        num_jobs = random.randint(8, 15)
        
        for _ in range(num_jobs):
            title = random.choice(titles)
            company = random.choice(COMPANIES)
            mode = random.choice(MODES) if not work_mode else work_mode
            jtype = random.choice(TYPES) if not job_type else job_type
            
            # Location based on work mode
            if mode == "remote":
                loc = random.choice(LOCATIONS["remote"])
            elif mode == "onsite":
                loc = random.choice(LOCATIONS["onsite"])
            else:
                loc = random.choice(LOCATIONS["hybrid"])
            
            salary = _get_salary_for_level(title, jtype)
            desc_template = random.choice(descriptions)
            skills = random.choice(skills_list)
            description = desc_template.format(title=title, company=company["name"], skills=skills)
            
            # Generate a realistic job URL
            slug = f"{company['name'].lower().replace(' ', '-')}-{title.lower().replace(' ', '-')}-{uuid.uuid4().hex[:8]}"
            job_url = f"https://jobs.hireco.demo/{slug}"
            
            job = {
                "id": str(uuid.uuid4()),
                "title": title,
                "company": company["name"],
                "company_size": company["size"],
                "company_industry": company["industry"],
                "company_logo": company["logo"],
                "location": loc,
                "job_type": jtype,
                "work_mode": mode,
                "category": cat,
                "salary": salary,
                "description": description,
                "url": job_url,
                "source": "demo",
                "posted_date": _get_posted_date(),
                "skills": skills,
            }
            all_jobs.append(job)
    
    # Filter jobs
    filtered = [j for j in all_jobs if _matches_filter(j, query, location, job_type, work_mode, category)]
    
    # Sort by relevance (query match first), then by posted date
    def relevance_score(job):
        score = 0
        if query:
            q = query.lower()
            if q in job["title"].lower():
                score += 10
            if q in job["company"].lower():
                score += 5
            if q in job["description"].lower():
                score += 2
            if q in job["skills"].lower():
                score += 3
        return score
    
    filtered.sort(key=lambda j: (relevance_score(j), j["posted_date"]), reverse=True)
    
    # Pagination
    start = (page - 1) * per_page
    end = start + per_page
    return filtered[start:end], len(filtered)

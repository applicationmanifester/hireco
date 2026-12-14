"""Parent-to-subcategory aliases shared by the API and database search."""

from __future__ import annotations

from typing import Any


CATEGORY_FILTER_GROUPS = (
    ("Engineering & Technology", (
        ("engineering", "Engineering (all)"),
        ("software-development", "Software Development"),
        ("frontend", "Frontend"),
        ("fullstack", "Full Stack"),
        ("mobile", "Mobile Development"),
        ("devops-cloud", "Cloud & DevOps"),
        ("qa-testing", "QA & Testing"),
        ("cybersecurity", "Cybersecurity"),
        ("web3-crypto", "Web3 & Crypto"),
    )),
    ("Data & Research", (
        ("data", "Data & AI (all)"),
        ("data-science", "Data Science"),
        ("data-analytics", "Data Analytics"),
        ("machine-learning", "Machine Learning"),
        ("research-science", "Research & Science"),
    )),
    ("Product & Design", (
        ("product", "Product (all)"),
        ("product-management", "Product Management"),
        ("design", "Design & Creative"),
    )),
    ("Customer & Growth", (
        ("sales", "Sales (all)"),
        ("sales-bd", "Sales & Business Development"),
        ("devrel-sales", "Developer Relations"),
        ("marketing", "Marketing (all)"),
        ("customer-success", "Customer Success"),
        ("customer support", "Customer Support (all)"),
        ("customer-support", "Customer Support"),
    )),
    ("Business & Operations", (
        ("hr", "Human Resources (all)"),
        ("hr-recruitment", "HR & Recruiting"),
        ("finance", "Finance (all)"),
        ("finance-accounting", "Finance & Accounting"),
        ("operations", "Operations & BizOps"),
        ("consulting", "Consulting"),
        ("legal", "Legal & Compliance"),
        ("healthcare", "Healthcare"),
        ("education", "Education"),
        ("logistics", "Logistics & Supply Chain"),
        ("manufacturing", "Manufacturing"),
        ("other", "Other Roles"),
    )),
)

CATEGORY_FILTER_ALIASES: dict[str, tuple[str, ...]] = {
    "engineering": (
        "software-development", "backend", "frontend", "fullstack",
        "cloud-devops", "devops-cloud", "embedded-systems", "mobile",
        "qa-testing", "cybersecurity", "web3-crypto",
    ),
    "data": (
        "ai-ml", "data-engineering", "data-science", "data-analytics",
        "machine-learning",
    ),
    "data-ai": (
        "data", "ai-ml", "data-engineering", "data-science",
        "data-analytics", "machine-learning",
    ),
    "data & ai": (
        "data", "ai-ml", "data-engineering", "data-science",
        "data-analytics", "machine-learning",
    ),
    "ai-ml": (
        "data", "data-engineering", "data-science", "data-analytics",
        "machine-learning",
    ),
    "data-engineering": ("data-science", "data-analytics"),
    "product": ("product-management", "product-tech"),
    "product-tech": ("product", "product-management"),
    "pm": ("product", "product-management"),
    "design": ("design-ux",),
    "sales": ("sales-gtm", "sales-bd", "devrel-sales"),
    "gtm": ("sales", "sales-gtm", "sales-bd", "devrel-sales"),
    "sales-gtm": ("sales", "sales-bd", "devrel-sales"),
    "marketing": ("marketing-growth",),
    "growth": ("marketing", "marketing-growth"),
    "marketing-growth": ("marketing",),
    "hr": ("hr-talent", "hr-recruitment"),
    "people": ("hr", "hr-talent", "hr-recruitment"),
    "recruiting": ("hr", "hr-recruitment"),
    "hr-talent": ("hr", "hr-recruitment"),
    "finance": ("finance-accounting",),
    "accounting": ("finance", "finance-accounting"),
    "operations": ("operations-bizops",),
    "bizops": ("operations", "operations-bizops"),
    "operations-bizops": ("operations",),
    "customer support": ("customer-support",),
    "support": ("customer support", "customer-support"),
    "customer service": ("customer support", "customer-support"),
    "legal": ("legal-compliance",),
    "compliance": ("legal", "legal-compliance"),
    "legal-compliance": ("legal",),
    "security": ("cybersecurity",),
    "infosec": ("cybersecurity",),
    "cloud": ("cloud-devops", "devops-cloud"),
    "devops": ("cloud-devops", "devops-cloud"),
    "sre": ("cloud-devops", "devops-cloud"),
    "cloud-devops": ("devops-cloud",),
}


def categories_for_filter(category: str) -> tuple[str, ...]:
    """Return stored category values that belong to a selected parent/alias."""
    selected = str(category or "").strip().lower()
    if not selected:
        return ()
    return (selected, *CATEGORY_FILTER_ALIASES.get(selected, ()))


def all_category_filter_values() -> frozenset[str]:
    """Return recognized parent aliases and subcategory filter IDs."""
    values = set(CATEGORY_FILTER_ALIASES)
    values.update(child for children in CATEGORY_FILTER_ALIASES.values() for child in children)
    return frozenset(values)


def category_matches(job_category: Any, selected_category: str, title: str = "") -> bool:
    """Check a job category against a parent or exact subcategory selection."""
    selected = str(selected_category or "").strip().lower()
    if not selected:
        return True
    job_value = str(job_category or "").strip().lower()
    if job_value in categories_for_filter(selected):
        return True
    return selected in {"product", "product-tech", "pm"} and "product manager" in str(title or "").lower()

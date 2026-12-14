"""Parent category selections include their supported subcategories."""

from app.category_filters import (
    CATEGORY_FILTER_GROUPS,
    categories_for_filter,
    category_matches,
)
from app.persistence import Database


def test_parent_categories_include_child_roles():
    assert category_matches("software-development", "engineering")
    assert category_matches("data-science", "data")
    assert category_matches("product-management", "product")
    assert category_matches("sales-bd", "sales")
    assert category_matches("devops-cloud", "engineering")
    assert category_matches("web3-crypto", "engineering")


def test_category_groups_offer_distinct_subcategories():
    values = [value for _, options in CATEGORY_FILTER_GROUPS for value, _ in options]
    assert len(values) == 36
    assert len(values) == len(set(values))
    assert "software-development" in values
    assert "research-science" in values


def test_support_and_customer_success_remain_separate():
    assert category_matches("customer-support", "customer support")
    assert not category_matches("customer-success", "customer support")
    assert category_matches("customer-success", "customer-success")


def test_database_filter_values_include_parent_and_children():
    assert categories_for_filter("engineering") == (
        "engineering", "software-development", "backend", "frontend", "fullstack",
        "cloud-devops", "devops-cloud", "embedded-systems", "mobile", "qa-testing",
        "cybersecurity", "web3-crypto",
    )


def test_database_parent_search_returns_child_categories(tmp_path):
    database = Database(str(tmp_path / "category-filters.sqlite"))
    database.migrate()
    database.upsert_postings(
        [
            {"uid": "engineering-parent", "title": "Engineer", "category": "engineering"},
            {"uid": "engineering-child", "title": "Developer", "category": "software-development"},
            {"uid": "other-family", "title": "Analyst", "category": "data-analytics"},
        ]
    )

    results = database.search_postings(category="engineering")
    assert {job["uid"] for job in results} == {"engineering-parent", "engineering-child"}
    database.close()

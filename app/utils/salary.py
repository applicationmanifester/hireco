def parse_salary(salary_str):
    """Extract low and high salary numbers from a string.
    Returns a tuple (low, high) as floats, or (0, 0) if parsing fails."""
    if not salary_str:
        return 0.0, 0.0
    import re
    # Remove commas and non‑numeric characters
    cleaned = re.sub(r'[^0-9.\-]', ' ', salary_str)
    parts = cleaned.split()
    nums = []
    for part in parts:
        try:
            nums.append(float(part))
        except ValueError:
            continue
    if not nums:
        return 0.0, 0.0
    return min(nums), max(nums)

def parse_salary_number(salary_str, pick='high'):
    """Return the higher (default) or lower salary number from a string.
    pick='high' → max value,
    pick='low'  → min value.
    """
    low, high = parse_salary(salary_str)
    return high if pick == 'high' else low

def format_salary(value):
    """Format a numeric salary value for display.
    Accepts a number or a (low, high) tuple.
    """
    if isinstance(value, (int, float)):
        return f"₹{int(value):,} LPA"
    low, high = value
    return f"₹{int(low):,}–₹{int(high):,} LPA"

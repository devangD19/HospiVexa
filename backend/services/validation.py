import re
from services.errors import APIError

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PHONE_CLEAN_REGEX = re.compile(r"[\s\-().]")
_E164_PHONE_REGEX = re.compile(r"^\+[1-9]\d{7,14}$")
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value):
    """Neutralize spreadsheet formula injection in exported CSV cells."""
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    if text[0] in _FORMULA_PREFIXES:
        if text[0] == "+" and _E164_PHONE_REGEX.match(text):
            return text
        return f"'{text}"
    return text


def validate_required_fields(data, required_fields):
    """Ensure JSON payload is a dict containing non-empty required fields."""
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)

    missing = [
        field
        for field in required_fields
        if data.get(field) is None or (isinstance(data.get(field), str) and not data.get(field).strip())
    ]
    if missing:
        raise APIError(
            f"Missing required field(s): {', '.join(missing)}",
            400,
            {"missing_fields": missing},
        )


def validate_email(email):
    """Normalize and validate an email address."""
    normalized = (email or "").strip().lower()
    if not EMAIL_REGEX.match(normalized):
        raise APIError("Invalid email address format.", 400)
    return normalized


def normalize_phone_number(phone, default_country_code="+91"):
    """Normalize phone numbers to E.164-like format (+<country><number>)."""
    raw = PHONE_CLEAN_REGEX.sub("", (phone or "").strip())
    if not raw:
        raise APIError("Phone number is required.", 400)

    if raw.startswith("00"):
        raw = "+" + raw[2:]
    elif not raw.startswith("+"):
        if len(raw) == 10 and raw.isdigit():
            raw = f"{default_country_code}{raw}"
        elif raw.isdigit():
            raw = f"+{raw}"

    if not re.match(r"^\+[1-9]\d{7,14}$", raw):
        raise APIError(
            "Invalid phone number. Use international format such as +919876543210.",
            400,
        )
    return raw


def parse_pagination(args, default_limit=25, max_limit=100):
    """Extract and clamp page/limit query parameters safely."""
    try:
        page = int(args.get("page", 1))
        limit = int(args.get("limit", default_limit))
    except (TypeError, ValueError) as exc:
        raise APIError("Pagination parameters 'page' and 'limit' must be integers.", 400) from exc

    page = max(1, page)
    limit = max(1, min(limit, max_limit))
    offset = (page - 1) * limit
    return page, limit, offset


def parse_positive_int(raw_value, field_name, default=None, max_value=None):
    """Safely parse a positive integer query parameter or raise 400 APIError."""
    if raw_value is None or str(raw_value).strip() == "":
        return default
    try:
        value = int(raw_value)
    except (TypeError, ValueError) as exc:
        raise APIError(f"Query parameter '{field_name}' must be an integer.", 400) from exc
    if value < 1:
        raise APIError(f"Query parameter '{field_name}' must be at least 1.", 400)
    if max_value is not None:
        return min(value, max_value)
    return value

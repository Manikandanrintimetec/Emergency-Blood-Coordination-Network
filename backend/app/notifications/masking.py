def mask_contact(value: str | None) -> str:
    """Hide most of an email or phone number so logs never hold a full contact detail."""
    if not value:
        return "-"
    if "@" in value:
        name, _, domain = value.partition("@")
        return f"{name[:1]}***@{domain}"
    return f"***{value[-3:]}"

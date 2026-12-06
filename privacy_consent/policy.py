"""Closed field and purpose registry. Unknown combinations have no authority."""
import re

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict

ACTIVITIES = {"reading", "walking", "language_exchange"}
SUMMARIES = {
    "exchange": "愿意和同伴交流实践经验。",
    "practice": "希望找同伴一起练习。",
    "learn": "希望听听同伴的入门经验。",
}
CONTACTS = {"email", "phone", "display_name"}
FIELDS = {
    "manual": {"activity", "invitation", "summary"} | CONTACTS,
    "conversation": {"raw"},
    "report": {"text"},
}


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: str
    field: str
    permission: str
    purpose: str
    audience: str

    def check(self):
        if self.field not in FIELDS.get(self.source, set()):
            raise HTTPException(422, "Unsupported source or field")
        allowed = {("data_access", "import_context", "service")}
        if self.source in {"conversation", "report"}:
            allowed.add(("data_access", "understand", "service"))
        if self.source == "manual":
            if self.field in {"activity", "invitation"}:
                allowed.add(("matching", "discovery", "service"))
            if self.field == "summary":
                allowed.add(("disclosure", "recommendation", "recommended_peer"))
            if self.field in CONTACTS:
                allowed.add(("disclosure", "introduction", "mutually_accepted_peer"))
        if (self.permission, self.purpose, self.audience) not in allowed:
            raise HTTPException(422, "Unsupported permission scope")


def validate_value(source, field, value):
    if field not in FIELDS.get(source, set()) or not value.strip() or "\x00" in value:
        raise HTTPException(422, "Invalid field value")
    if source != "manual":
        return value
    value = value.strip()
    if field in {"activity", "invitation"} and value not in ACTIVITIES:
        raise HTTPException(422, "Unknown activity")
    if field == "summary" and value not in SUMMARIES:
        raise HTTPException(422, "Unknown preview")
    if field == "email" and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
        raise HTTPException(422, "Invalid email")
    if field == "phone" and not re.fullmatch(r"[+0-9 ()-]{3,32}", value):
        raise HTTPException(422, "Invalid phone")
    if len(value) > 254 or not value.isprintable():
        raise HTTPException(422, "Invalid field value")
    return value

"""Adapter to the discovery module's draft ContextView; no pairing logic lives here."""
from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import ValidationError

from connection_discovery.models import ContextView, Fact
from .context import InputIssue, Item


@dataclass(frozen=True)
class DiscoverySnapshot:
    """One owner's consistent read for the trusted host. Not a participant response."""
    view: ContextView
    version: int
    fact_versions: dict[str, int]
    unresolved_restriction: bool

    def with_previews(self, approved_previews: Mapping[str, str] | None) -> ContextView:
        if not approved_previews:
            return self.view
        facts = []
        for fact in self.view.facts:
            if fact.id in approved_previews:
                fact = Fact.model_validate({**fact.model_dump(), "preview": approved_previews[fact.id]})
            facts.append(fact)
        return self.view.model_copy(update={"facts": facts})


def mapped(item: Item, binding: dict, confirmed_on):
    from connection_discovery.models import Fact, Invitation
    source = dict(id=item.id, source_ref=item.id, confirmed=True, read=True, match=True,
                  confirmed_on=confirmed_on, detail=item.text)
    if item.intent == "none":
        allowed, model = {"role", "key", "method", "expires"}, Fact
    elif item.intent in ("seek", "explore"):
        allowed, model = {"scene", "topics", "channel", "window"}, Invitation
    else:
        from connection_discovery.models import Policy
        allowed = set(Policy.model_fields) - {"enabled", "source_ref"}
        if item.intent != "exclude" or not binding or not set(binding) <= allowed:
            raise InputIssue("这条限制无法完整映射，请暂缓发现。")
        policy = Policy.model_validate({"enabled": True, "source_ref": item.id, "excluded_scenes": [],
                                        "excluded_topics": [], "blocked_users": [], **binding})
        if not any(policy.model_dump(exclude={"enabled", "source_ref"}).values()):
            raise InputIssue("请指定实际排除范围。")
        return policy
    if not binding or not set(binding) <= allowed:
        raise InputIssue("发现参数含有缺失或不支持的字段。")
    return model.model_validate({**source, **binding})


def validate_binding(item, binding):
    from datetime import date
    try:
        mapped(item, binding, date.today())
    except ValidationError as exc:
        raise InputIssue("发现参数不符合关系引擎的字段、长度或日期要求。") from exc


def build_snapshot(owner, version, items, dates, revisions):
    from connection_discovery.models import Invitation
    facts, invitations = [], []
    policy = dict(source_ref=f"policy.v{version}", enabled=False, excluded_scenes=[],
                  excluded_topics=[], blocked_users=[], pause_new_through=None, pause_all_through=None)
    unresolved = False
    for item in items:
        eligible = item.confirmed and item.match_allowed and item.binding
        if not eligible:
            unresolved |= item.intent in ("exclude", "only")
            continue
        record = mapped(item, item.binding, dates[item.id])
        if isinstance(record, Fact):
            facts.append(record)
        elif isinstance(record, Invitation):
            invitations.append(record)
        else:
            for key in ("excluded_scenes", "excluded_topics", "blocked_users"):
                policy[key] = sorted(set(policy[key]) | set(getattr(record, key)))
            for key in ("pause_new_through", "pause_all_through"):
                end = getattr(record, key)
                if end:
                    policy[key] = max(policy[key] or end, end)
            for key in ("pause_new_until_resume", "pause_all_until_resume"):
                if getattr(record, key, False):
                    policy[key] = True
    policy["enabled"] = bool(facts or invitations) and not unresolved
    view = ContextView(user_id=owner, version=f"v{version}", policy=policy,
                       facts=facts if policy["enabled"] else [], invitations=invitations if policy["enabled"] else [])
    return DiscoverySnapshot(view, version, {f.id: revisions[f.id] for f in view.facts}, unresolved)


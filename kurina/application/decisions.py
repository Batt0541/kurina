"""Ephemeral grants for the observations actually authorised in one workflow."""
from dataclasses import dataclass
from hashlib import sha256
import json
import os


def policy_key(profile):
    keys = ("profile_name", "metadata", "original_language", "audio", "subtitles",
            "regional_preferences", "subtitle_name_rules", "audio_name_rules")
    payload = json.dumps({k: profile.get(k) for k in keys}, sort_keys=True, default=str)
    return sha256(payload.encode()).hexdigest()


@dataclass(frozen=True)
class Decision:
    session: str
    observation: str
    episode: tuple
    policy: str
    scope: str
    role: str
    candidates: tuple
    choice: str
    selected: tuple = ()

    @classmethod
    def capture(cls, plan, profile, scope, role, claims, choice, selected=()):
        return cls(os.environ.get("KURINA_SESSION_ID", ""), plan.observation_id or str(plan.source),
                   (plan.identity.season, plan.identity.episode), policy_key(profile), scope, role,
                   tuple(sorted(i.signature for i in claims)), choice, selected)

    def compatible(self, plan, profile):
        return (self.session == os.environ.get("KURINA_SESSION_ID", "")
                and self.observation == (plan.observation_id or str(plan.source))
                and self.episode == (plan.identity.season, plan.identity.episode)
                and self.policy == policy_key(profile))

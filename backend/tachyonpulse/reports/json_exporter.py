from __future__ import annotations

import json

from ..models.profile import ProfileSnapshot


def render_json(snapshot: ProfileSnapshot, analysis: dict) -> str:
    return json.dumps({"schema_version": 1, "profile": snapshot.model_dump(), "analysis": analysis},
                      indent=2, default=str)

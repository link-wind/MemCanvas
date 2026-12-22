from typing import Literal, TypedDict

type Scope = Literal["project", "user"]


class ComposerSkill(TypedDict):
    name: str
    description: str
    scope: Scope

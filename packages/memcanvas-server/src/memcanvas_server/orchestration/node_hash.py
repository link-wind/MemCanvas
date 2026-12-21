import hashlib
import json

from memcanvas.domain.models import Node


def content_hash(node: Node) -> str:
    data = node.model_dump(mode="json", exclude={"created_at", "updated_at"})
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

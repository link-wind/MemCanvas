"""Read-only, scoped transcript pagination. Cursors count UTF-16 code units."""
import unicodedata

from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.storage.project_repo import current_project, ownership
from memcanvas.storage.transcript import read_item
from pydantic import BaseModel


class ThreadRead(BaseModel):
    session_id: str
    item_id: str
    text_offset: int = 0
    max_chars: int = 24000


def page(text, offset, limit):
    raw = text.encode("utf-16-le")
    total = len(raw) // 2

    def boundary(pos):
        if 0 < pos < total and 0xDC <= raw[2 * pos + 1] <= 0xDF:
            return pos - 1
        return pos

    start = boundary(min(total, max(0, offset)))
    end = boundary(min(total, start + max(1, min(30720, limit))))
    if end == start < total:
        end += 2
    while end < total and end > start:
        next_char = raw[end * 2:end * 2 + 4].decode("utf-16-le", errors="ignore")[0]
        if not unicodedata.category(next_char).startswith("M"):
            break
        earlier = boundary(end - 1)
        if earlier == start:
            break
        end = earlier
    return dict(text=raw[start * 2:end * 2].decode("utf-16-le"), text_offset=start,
                next_text_offset=end if end < total else None, total_chars=total)


def thread_read(ws, actor_id, arguments):
    args = ThreadRead.model_validate(arguments)
    with ws.store.transaction() as db:
        session = ws.runs.get_session(args.session_id)
        pid = current_project.get()
        if pid and ownership(db, session.canvas_id) != pid:
            raise InvalidReferenceError("Session outside project")
        ws.store.get_canvas(session.canvas_id)
        ws.scope.require(actor_id, session.canvas_id, "read")
        item = read_item(ws, session, args.item_id)
    return dict(session_id=session.id, item_id=item.id, kind=item.kind,
                **page(item.render(), args.text_offset, args.max_chars))

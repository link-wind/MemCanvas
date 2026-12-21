"""Versioned task storage. Compound transitions use the workspace's BEGIN IMMEDIATE."""
import json
from datetime import UTC,datetime
from uuid import uuid4

from memcanvas.domain.errors import NotFoundError

def now():
    return datetime.now(UTC).isoformat()

def uid(kind):
    return f"{kind}_{uuid4().hex}"

def unpack(row):
    return {k[:-5] if k.endswith("_json") else k:
            json.loads(v) if k.endswith("_json") and v is not None else v
            for k,v in dict(row).items()}

def columns(fields):
    for key,value in fields.items():
        if isinstance(value,(list,dict)):
            yield key+"_json",json.dumps(value,ensure_ascii=False)
        else:
            yield key,value

class CoordinationRepository:
    def __init__(self,store):
        self.store=store
        self.db=store._conn

    def rows(self,sql,*args):
        return [unpack(r) for r in self.db.execute(sql,args).fetchall()]

    def one(self,sql,*args):
        row=self.db.execute(sql,args).fetchone()
        return unpack(row) if row else None

    def get(self,table,key):
        row=self.one(f"SELECT * FROM {table} WHERE id=?",key)
        if not row:
            raise NotFoundError(f"{table} record unavailable")
        return row

    def insert(self,table,**fields):
        data=dict(columns(fields))
        with self.store.transaction() as db:
            return db.execute(f"INSERT INTO {table} ({','.join(data)}) "
                       f"VALUES ({','.join('?' for _ in data)})",tuple(data.values())).lastrowid

    def update(self,table,key,**fields):
        data=dict(columns(dict(fields,updated_at=now())))
        with self.store.transaction() as db:
            db.execute(f"UPDATE {table} SET {','.join(k+'=?' for k in data)} WHERE id=?",
                       (*data.values(),key))

    def draft(self,task,revision=None):
        return self.one("SELECT * FROM task_drafts WHERE task_id=? AND revision=?",
                        task["id"],revision or task["active_draft_revision"])

    def items(self,pid):
        # A new immutable revision can reference an existing execution identity.
        # No run, verification or attempt is copied into a new execution.
        result=self.rows("SELECT * FROM plan_items WHERE plan_id=? ORDER BY position",pid)
        for i in result:
            if i["carried_item_id"]:
                i["id"]=i["carried_item_id"]
        return result

    def attempts(self,tid):
        return self.rows("""SELECT a.*,i.item_key,p.draft_revision AS plan_revision,
            r.status AS run_status,r.terminated_reason FROM plan_item_attempts a
            JOIN plan_items i ON i.id=a.item_id JOIN orchestration_plans p ON p.id=a.plan_id
            LEFT JOIN agent_runs r ON r.id=a.run_id WHERE p.task_id=? ORDER BY a.rowid""",tid)

    def latest(self,item_id):
        return self.one("SELECT * FROM plan_item_attempts WHERE item_id=? "
                        "ORDER BY attempt DESC LIMIT 1",item_id)

    def pending(self,pid,item_id,number=1):
        self.insert("plan_item_attempts",id=uid("attempt"),plan_id=pid,item_id=item_id,
                    attempt=number,dispatch_key=uid("dispatch"),status="pending",
                    created_at=now(),updated_at=now())

    def decisions(self,tid=None):
        return self.rows("SELECT * FROM coordination_decisions WHERE status='pending' "
                         "AND (? IS NULL OR task_id=?) ORDER BY rowid",tid,tid)

    def expire(self,attempt_id):
        self.db.execute("UPDATE coordination_decisions SET status='expired',version=version+1,"
                        "updated_at=? WHERE attempt_id=? AND status='pending'",(now(),attempt_id))

    def event(self,task,kind,attempt=None,**kwargs):
        a=attempt or {}
        pid=a.get("plan_id",task["active_plan_id"])
        rev=self.get("orchestration_plans",pid)["draft_revision"] if pid else task[
            "active_draft_revision"]
        fields=dict(event_id=uid("evt"),task_id=task["id"],canvas_id=task["canvas_id"],
                    plan_id=pid,plan_revision=rev,item_id=a.get("item_id"),attempt_id=a.get("id"),
                    sender_kind="system",sender_id="scheduler",recipient_kind="bot",
                    recipient_id=task["bot_id"],message_type=kind,delivery_status="recorded",
                    content="",payload={},evidence_refs=[],created_at=now())
        cursor=self.insert("coordination_events",**(fields|kwargs))
        return self.one("SELECT * FROM coordination_events WHERE cursor=?",cursor)

    def recover(self,owner_alive):
        with self.store.transaction():
            rows=self.rows("""SELECT a.*,p.task_id,r.status AS run_status
                FROM plan_item_attempts a JOIN orchestration_plans p ON p.id=a.plan_id
                LEFT JOIN agent_runs r ON r.id=a.run_id WHERE a.status IN ('claiming','running')""")
            for a in rows:
                if a["owner_instance_id"] and owner_alive(a["owner_instance_id"]):
                    continue
                task=self.get("coordination_tasks",a["task_id"])
                status="interrupted"
                if a["run_status"]=="completed":
                    status="awaiting_verification"
                elif not a["run_status"] and a["status"]=="claiming":
                    status="uncertain"
                self.update("plan_item_attempts",a["id"],status=status,
                            error="Review unknown launch outcome" if status=="uncertain" else None)
                self.expire(a["id"])
                self.event(task,status,a)
            for task in self.rows("""SELECT t.*,p.owner_instance_id FROM coordination_tasks t
                JOIN orchestration_plans p ON p.id=t.active_plan_id
                WHERE t.status IN ('running','ready','paused')"""):
                owner=task["owner_instance_id"]
                if not owner or not owner_alive(owner):
                    self.update("coordination_tasks",task["id"],status="paused")
                    self.update("orchestration_plans",task["active_plan_id"],
                                status="paused",owner_instance_id=None)

"""Offline app-server handoff negotiation and recovery probes."""
import sys


def next_turn(receive, send, event, method, mode, thread):
    turn = receive()
    injected = ""
    if turn["method"] == "thread/inject_items":
        assert method == "thread/start" and turn["params"]["threadId"] == thread
        if mode == "p2-inject":
            injected = turn["params"]["items"][0]["content"][0]["text"]
            send(id=turn["id"], result={})
        else:
            send(id=turn["id"], error={"code": -32601, "message": "not available"})
        turn = receive()
    assert turn["method"] == "turn/start"
    if mode == "p2-overflow" and method == "thread/resume":
        send(id=turn["id"], error={"code": -32000, "message": "context_length_exceeded"})
        sys.exit()
    assert turn["params"]["threadId"] == thread
    event("item/agentMessage/delta", itemId="old", turnId="expired", delta="ignore")
    text = turn["params"]["input"][0]["text"]
    if injected:
        assert "## Prior Conversation History" not in text
        send(id=turn["id"], result={"turn": {"id": "turn"}})
        event("item/agentMessage/delta", itemId="reply", delta=injected)
        event("turn/completed", turn={"id": "turn", "status": "completed"})
        sys.exit()
    if mode == "p2-long":
        send(id=turn["id"], result={"turn": {"id": "turn"}})
        event("item/completed", item={
            "id": "log", "type": "commandExecution", "command": "pytest",
            "aggregatedOutput": "first line" + "a" * 51000 + "Traceback: final error",
        })
        event("turn/completed", turn={"id": "turn", "status": "completed"})
        sys.exit()
    if "请概括问候函数的行为" in text:
        send(id=turn["id"], result={"turn": {"id": "turn"}})
        event("item/agentMessage/delta", itemId="reply", delta="greet() 返回固定字符串 hello。")
        event("turn/completed", turn={"id": "turn", "status": "completed"})
        sys.exit()
    return turn, text

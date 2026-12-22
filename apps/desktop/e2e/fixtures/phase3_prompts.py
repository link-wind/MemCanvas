"""Offline peers assert the exact native approval and question envelopes."""

import json


def claude_prompts(emit):
    def request(tool, args):
        emit(
            {
                "type": "control_request",
                "request_id": tool,
                "request": {"subtype": "can_use_tool", "tool_name": tool, "input": args},
            }
        )
        return json.loads(input())["response"]["response"]

    assert request("Bash", {"command": "git status"}) == {
        "behavior": "deny",
        "message": "The user denied this action and said:\n只检查文档",
    }
    result = request("AskUserQuestion", {"questions": [{"question": "请附带界面截图"}]})
    assert result["behavior"] == "allow"
    assert "review.png" in result["updatedInput"]["answers"]["请附带界面截图"]


def codex_prompts(send, scope, receive):
    send(
        id=77,
        method="item/commandExecution/requestApproval",
        params={**scope, "itemId": "status", "command": "git status"},
    )
    assert receive() == {"id": 77, "result": {"decision": "decline"}}
    send(
        id=78,
        method="item/tool/requestUserInput",
        params={**scope, "itemId": "ask", "questions": [{"question": "请附带界面截图", "id": "q"}]},
    )
    reply = receive()
    assert reply["id"] == 78
    assert "review.png" in reply["result"]["answers"]["q"]["answers"][-1]

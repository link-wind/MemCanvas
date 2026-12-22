#!/usr/bin/env python3
"""Scripted Claude CLI peer for offline E2E tests (zero paid model calls)."""

import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
if args == ["--version"]:
    print("2.1.317 (Claude Code)")
    sys.exit(0)
if args[:2] == ["auth", "status"]:
    print(json.dumps({
        "loggedIn": True,
        "authMethod": "oauth_token",
        "email": "claude@example.test",
        "subscriptionType": "Max",
    }))
    sys.exit(0)

def _arg(flag: str, default: str = "") -> str:
    if flag in args:
        idx = args.index(flag)
        if idx + 1 < len(args):
            return args[idx + 1]
    return default

model = _arg("--model", "claude-sonnet-4-6")
effort = _arg("--effort", "default")
session_id = _arg("--resume", f"claude-sess-{os.getpid()}")

def emit(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False), flush=True)

if "--input-format" in args and "stream-json" in args:
    emit({
        "type": "system",
        "subtype": "init",
        "session_id": session_id,
        "model": model,
    })
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        msg = json.loads(line)
        if msg.get("type") == "control_request":
            req = msg.get("request") or {}
            subtype = req.get("subtype")
            if subtype in ("list_models", "get_settings"):
                body = {"applied": {"model": "sonnet", "effort": "medium"}}
                if subtype == "list_models":
                    body = {
                        "models": [
                            {
                                "value": "sonnet",
                                "displayName": "Claude Sonnet",
                                "isDefault": True,
                                "resolvedModel": "claude-sonnet-4-6",
                                "supportedEffortLevels": ["medium", "high"],
                            },
                            {
                                "value": "opus",
                                "displayName": "Claude Opus",
                                "resolvedModel": "claude-opus-5-5",
                                "supportedEffortLevels": ["medium", "high", "max"],
                            },
                            {"value": "claude-opus-5-5", "displayName": "Claude Opus"},
                        ]
                    }
                emit({"type": "control_response", "response": {
                    "subtype": "success", "request_id": msg["request_id"], "response": body,
                }})
            elif subtype == "initialize":
                emit({
                    "type": "control_response",
                    "response": {
                        "subtype": "success",
                        "request_id": msg["request_id"],
                        "response": {
                            "supportedModels": [
                                {
                                    "value": "claude-sonnet-4-6",
                                    "displayName": "Claude Sonnet 4.6",
                                    "isDefault": True,
                                    "supportedEffortLevels": ["medium", "high"],
                                    "defaultEffortLevel": "medium",
                                },
                                {
                                    "value": "claude-opus-4-6",
                                    "displayName": "Claude Opus 4.6",
                                    "supportedEffortLevels": ["medium", "high", "max"],
                                    "defaultEffortLevel": "high",
                                },
                            ]
                        },
                    },
                })
            elif subtype == "interrupt":
                emit({
                    "type": "result",
                    "subtype": "error_during_execution",
                    "is_error": True,
                    "session_id": session_id,
                    "result": "Interrupted",
                })
                sys.exit(0)
        elif msg.get("type") == "user":
            content = (msg.get("message") or {}).get("content") or ""
            if "PHASE3_REVIEW" in content:
                from phase3_prompts import claude_prompts

                claude_prompts(emit)
            if "ORCA_MIX" in content and "--permission-mode" in args:
                pm = _arg("--permission-mode")
                if pm in ("acceptEdits", "bypassPermissions"):
                    Path("claude_mix.txt").write_text(
                        f"model={model} effort={effort}\n", encoding="utf-8"
                    )
            answer = (
                f"Claude 完成 · model={model} · effort={effort} · {content.splitlines()[-1][:40]}"
            )
            emit({
                "type": "assistant",
                "session_id": session_id,
                "message": {"role": "assistant", "content": [{"type": "text", "text": answer}]},
            })
            emit({
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "session_id": session_id,
                "result": answer,
                "usage": {"input_tokens": 1200, "output_tokens": 300},
                "modelUsage": {model: {"contextWindow": 200000}},
            })
            sys.exit(0)
else:
    prompt = sys.stdin.read().strip()
    answer = f"Claude 单向完成 · model={model} · effort={effort}"
    emit(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "session_id": session_id,
            "result": answer,
        }
    )

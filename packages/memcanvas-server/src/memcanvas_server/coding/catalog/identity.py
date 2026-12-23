"""Inputs shared by read-only catalog and account probes."""

import hashlib
import json
import os
import shlex
import stat
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

SCHEMA_VERSION = 2
PROBE_VERSION = 2

_OS = {
    "PATH",
    "HOME",
    "USERPROFILE",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "TEMP",
    "TMP",
    "SystemRoot",
    "SYSTEMROOT",
}
_PROVIDER = {
    "codex": {
        "CODEX_HOME",
        "CODEX_SQLITE_HOME",
        "CODEX_API_KEY",
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "OPENAI_ORG_ID",
        "OPENAI_PROJECT_ID",
    },
    "claude": {
        "CLAUDE_CONFIG_DIR",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_MODEL",
        "ANTHROPIC_DEFAULT_OPUS_MODEL",
        "ANTHROPIC_DEFAULT_SONNET_MODEL",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL",
        "CLAUDE_CODE_EFFORT_LEVEL",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
        "CLAUDE_CODE_USE_FOUNDRY",
    },
    "gemini": {
        "GEMINI_API_KEY",
        "GEMINI_CLI_HOME",
        "GOOGLE_API_KEY",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "GOOGLE_CLOUD_PROJECT",
        "GOOGLE_CLOUD_LOCATION",
        "GOOGLE_GENAI_USE_VERTEXAI",
        "GOOGLE_GEMINI_BASE_URL",
    },
    "agy": {
        "GEMINI_HOME",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "ANTIGRAVITY_HOME",
        "ANTIGRAVITY_API_KEY",
        "ANTIGRAVITY_BASE_URL",
        "AGY_HOME",
    },
}


def probe_env(driver):
    allowed = _OS.union(_PROVIDER.get(driver.id, ()))
    return driver.process_env(
        {k: v for k, v in os.environ.items() if k in allowed or k.startswith("XDG_")}
    )


def classify_codex_account(reply):
    if reply.get("requiresOpenaiAuth") is False:
        return "custom"
    account = reply.get("account")
    if "account" in reply and account is None:
        return "signed_out"
    if isinstance(account, dict) and account.get("type") in ("chatgpt", "apiKey"):
        return account["type"]
    return "unavailable"


@dataclass(frozen=True)
class Identity:
    cache_key: str
    input_stamp: str
    verifiable: bool


_AUTH = {
    "codex": ("CODEX_API_KEY", "OPENAI_API_KEY"),
    "claude": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "agy": ("ANTIGRAVITY_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"),
}


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _stat(path):
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            return None
        return (
            os.path.realpath(path),
            info.st_ino,
            info.st_mtime_ns,
            info.st_size,
            info.st_ctime_ns,
        )
    except (OSError, ValueError):
        return None


def _read(path, limit):
    stamp = _stat(path)
    if stamp and stamp[3] <= limit:
        try:
            with path.open("rb") as stream:
                return stream.read(limit + 1)
        except OSError:
            pass
    return None


def _install(command):
    for arg in command:
        if not os.path.isabs(arg):
            continue
        path = Path(os.path.realpath(arg))
        yield _stat(path)
        # Statically follow simple shell/npm launchers. Never evaluate a wrapper.
        content = _read(path, 65536)
        if not content or not content.startswith(b"#!"):
            continue
        for line in content.decode(errors="replace").splitlines():
            if line.lstrip().startswith("exec "):
                try:
                    words = shlex.split(line)
                except ValueError:
                    continue
                for word in words[1:6]:
                    target = word.replace("${basedir}", str(path.parent)).replace(
                        "$basedir", str(path.parent)
                    )
                    if os.path.isabs(target):
                        yield _stat(Path(target))
                break


def catalog_identity(driver, command=None, *, instance=None):
    if instance:
        from ..instances import Registry

        driver = Registry().bind(driver, instance)
    agent = driver.id
    env = probe_env(driver)
    home = Path(env.get("HOME") or env.get("USERPROFILE") or os.path.expanduser("~"))
    configs, credentials = [], []
    if agent == "codex":
        root = Path(env.get("CODEX_HOME") or home / ".codex")
        configs = [root / "config.toml"]
        credentials = [root / "auth.json"]
    elif agent == "claude":
        root = Path(env.get("CLAUDE_CONFIG_DIR") or home / ".claude")
        configs = [root / "settings.json", root / "gateway-models.json"]
        credentials = [root / ".credentials.json"]
    elif agent == "gemini":
        base = Path(env.get("GEMINI_CLI_HOME") or home)
        for root in (base, base / ".gemini"):
            configs.append(root / "settings.json")
            credentials.extend([root / "oauth_creds.json", root / "google_accounts.json"])
        if env.get("GOOGLE_APPLICATION_CREDENTIALS"):
            credentials.append(Path(env["GOOGLE_APPLICATION_CREDENTIALS"]))
    elif agent == "agy":
        root = Path(env.get("ANTIGRAVITY_HOME") or env.get("AGY_HOME") or home / ".antigravity")
        configs = [root / name for name in ("settings.json", "config.json", "config.toml")]
        configs.extend(
            [home / ".gemini/antigravity-cli/settings.json", home / ".gemini/config/config.json"]
        )
        credentials = [root / "auth.json", root / "credentials.json"]

        if driver.profile:
            root = driver.profile / "antigravity-acp"
            configs = [root / "settings.json"]
            credentials = [
                root / ("antigravity-oauth-token" + suffix)
                for suffix in ("", "-unified", "-unified-session")
            ]

    auth = [_stat(path) for path in credentials]
    explicit = any(env.get(k, "").strip() for k in _AUTH.get(agent, ()))
    verified = sys.platform != "darwin" or explicit or any(s and s[3] for s in auth)
    inputs = []
    for index, path in enumerate(configs):
        data = _read(path, 4 << 20)
        if data is None:
            inputs.append((str(path), _stat(path)))
            continue
        inputs.append((os.path.realpath(path), hashlib.sha256(data).hexdigest()))
        if agent == "codex" and index == 0:
            try:
                ref = tomllib.loads(data.decode()).get("model_catalog_json")
                if isinstance(ref, str) and ref and "\0" not in ref:
                    configs.append(path.parent / os.path.expanduser(ref))
            except (ValueError, RecursionError):
                verified = False

    command = driver.executable() if command is None else command
    provider = {
        k: v for k, v in env.items() if k in _PROVIDER.get(agent, ()) or k.startswith("XDG_")
    }
    key = _digest([driver.provider_instance_id, str(home), provider, auth])
    stamp = _digest([SCHEMA_VERSION, PROBE_VERSION, key, command, list(_install(command)), inputs])
    return Identity(key, stamp, bool(verified))


def private_values(driver):
    return tuple(v for k, v in probe_env(driver).items() if k in _PROVIDER.get(driver.id, ()))

"""User-owned CLI profiles. Workspace configuration never supplies a profile path."""

import hashlib
import json
import os
import shutil
import tempfile
from copy import copy
from pathlib import Path
from typing import Annotated

from memcanvas.domain.errors import InvalidReferenceError
from pydantic import BaseModel, Field, StringConstraints, TypeAdapter

from ..file_lock import lock_exclusive
from .driver import CodingAgentId, get_dialect, list_dialects

ProviderInstanceId = Annotated[
    str, Field(pattern=r"^[a-z][a-z0-9_-]*(?::[a-z0-9][a-z0-9_-]{0,31})?$")
]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
MANAGED = {"codex", "claude", "agy", "gemini"}


class RenameInstance(BaseModel):
    label: Label


class CreateInstance(RenameInstance):
    driver_id: CodingAgentId
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,31}$")


class ProviderInstance(RenameInstance):
    id: ProviderInstanceId
    driver_id: CodingAgentId
    is_default: bool


def config_dir(state=None):
    return (
        Path(
            getattr(state, "config_dir", None)
            or os.getenv("MEMCANVAS_CONFIG_DIR")
            or Path.home() / ".memcanvas"
        )
        .expanduser()
        .resolve()
    )


def _private_dir(path):
    if path.is_symlink():
        raise InvalidReferenceError("Unsafe provider directory")
    path.mkdir(mode=0o700, exist_ok=True)
    if os.name == "posix":
        path.chmod(0o700)


def _profile(root, driver, instance_id):
    digest = hashlib.sha256(instance_id.encode()).hexdigest()[:16]
    folder = root / "instances" / driver / digest
    for path in (folder.parent.parent, folder.parent, folder):
        _private_dir(path)
    return folder


class Registry:
    def __init__(self, state=None):
        self.root = config_dir(state)
        self.file = self.root / "provider-instances.json"

    def _read(self):
        if not self.file.exists():
            return {}
        if self.file.is_symlink():
            raise InvalidReferenceError("Unsafe provider registry")
        try:
            rows = TypeAdapter(list[CreateInstance]).validate_json(self.file.read_bytes())
        except ValueError:
            raise InvalidReferenceError("Invalid provider registry") from None
        return {f"{r.driver_id}:{r.slug}": r for r in rows}

    def list(self):
        defaults = [
            ProviderInstance(id=k, driver_id=k, label=get_dialect(k).name, is_default=True)
            for k in list_dialects()
        ]
        return defaults + [
            ProviderInstance(id=k, driver_id=row.driver_id, label=row.label, is_default=False)
            for k, row in self._read().items()
        ]

    def change(self, key, request):
        if ":" not in key or key.partition(":")[0] not in MANAGED:
            raise InvalidReferenceError("Only named local provider instances can be managed")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.root / "provider-instances.lock").open("a+b") as lock:
            lock_exclusive(lock)
            rows = self._read()
            if isinstance(request, CreateInstance):
                if key in rows:
                    raise InvalidReferenceError("Instance already exists")
                rows[key] = request
            elif key not in rows:
                raise InvalidReferenceError("Unknown instance")
            elif request:
                rows[key].label = request.label
            else:
                row = rows.pop(key)
                shutil.rmtree(_profile(self.root, row.driver_id, key))
            with tempfile.NamedTemporaryFile(dir=self.root, mode="w", delete=False) as tmp:
                json.dump([r.model_dump() for r in rows.values()], tmp)
            os.replace(tmp.name, self.file)
            if request:
                return ProviderInstance(
                    id=key, driver_id=rows[key].driver_id, label=request.label, is_default=False
                )

    def validate(self, driver, key):
        if not key or key == driver:
            return driver
        if driver not in MANAGED or not key.startswith(driver + ":") or key not in self._read():
            raise InvalidReferenceError("Unknown instance for this provider")
        return key

    def bind(self, driver, key):
        key = self.validate(driver.id, key)
        if key == driver.id:
            return driver
        profile = _profile(self.root, driver.id, key)
        scoped = copy(driver)
        scoped.instance_id = key
        scoped.profile = profile
        if driver.id == "codex":
            base = codex_home()
            base.mkdir(mode=0o700, parents=True, exist_ok=True)
            for name in ("sessions", "sqlite", "skills", "worktrees", "logs"):
                target = base / name
                target.mkdir(mode=0o700, exist_ok=True)
                link = profile / name
                try:
                    link.symlink_to(target, target_is_directory=True)
                except FileExistsError:
                    if not link.is_symlink() or link.resolve() != target.resolve():
                        raise InvalidReferenceError("Unsafe shared Codex directory") from None
            for path in (profile / "auth.json", *profile.glob("models_cache*.json")):
                if path.is_symlink() or (path.exists() and path.stat().st_nlink != 1):
                    raise InvalidReferenceError("Unsafe Codex credentials")
            config = profile / "config.toml"
            if config.is_symlink():
                raise InvalidReferenceError("Unsafe Codex configuration")
            if not config.exists():
                # Do not copy user secrets, provider overrides or keyring settings.
                try:
                    with config.open("x") as stream:
                        stream.write('cli_auth_credentials_store = "file"\n')
                except FileExistsError:
                    pass
        if driver.id == "agy":
            acp_dir = profile / "antigravity-acp"
            cli_gemini = profile / ".cli-home" / ".gemini"
            for directory in (acp_dir, cli_gemini.parent, cli_gemini):
                _private_dir(directory)
            link = cli_gemini / "antigravity-cli"
            try:
                link.symlink_to(acp_dir, target_is_directory=True)
            except FileExistsError:
                if not link.is_symlink() or link.resolve() != acp_dir.resolve():
                    raise InvalidReferenceError("Unsafe Antigravity profile directory") from None
            scoped.profile_args = (
                "--gemini-dir",
                str(profile),
                "--app-data-dir",
                "antigravity-acp",
            )
        return scoped


def codex_home():
    return Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").expanduser().resolve()


def profile_env(driver, env):
    from .catalog.identity import _PROVIDER

    root = driver.profile
    if driver.id == "claude":
        for key in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID"):
            env.pop(key, None)
    if not root:
        if driver.id == "codex":
            env.setdefault("CODEX_SQLITE_HOME", str(codex_home() / "sqlite"))
        return env
    for key in set().union(
        *_PROVIDER.values(),
        {
            "CODEX_AUTH_TOKEN",
            "CLAUDE_CODE_OAUTH_TOKEN_FILE_DESCRIPTOR",
            "CLAUDE_CODE_SESSION_ACCESS_TOKEN",
            "CLOUD_ML_REGION",
            "GOOGLE_CLOUD_PROJECT_ID",
            "GEMINI_CLI_SYSTEM_SETTINGS_PATH",
            "GOOGLE_OAUTH_ACCESS_TOKEN",
        },
    ):
        env.pop(key, None)
    if driver.id == "codex":
        env.update(CODEX_HOME=str(root), CODEX_SQLITE_HOME=str(codex_home() / "sqlite"))
    elif driver.id == "agy":
        env.update(
            GEMINI_HOME=str(root),
            AGY_ACP_FORCE_FILE_STORAGE="1",
            AGY_CLI_FORCE_FILE_TOKEN_STORAGE="1",
            SSH_CONNECTION="127.0.0.1 0 127.0.0.1 0",
            BROWSER="false",
            NO_BROWSER="true",
        )
    elif driver.id == "claude":
        env["CLAUDE_CONFIG_DIR"] = str(root)
    elif driver.id == "gemini":
        env["GEMINI_CLI_HOME"] = str(root)
    return env


def agy_cli_env(driver, env):
    """Non-ACP `agy` subcommands read `$HOME/.gemini/antigravity-cli`, ignoring `GEMINI_HOME`."""
    if driver.id != "agy" or not driver.profile:
        return env
    scoped = dict(env)
    real_home = scoped.get("HOME")
    if os.name == "posix" and real_home:
        scoped.setdefault(
            "MISE_CONFIG_DIR",
            f"{scoped.get('XDG_CONFIG_HOME') or f'{real_home}/.config'}/mise",
        )
        scoped.setdefault(
            "MISE_DATA_DIR",
            f"{scoped.get('XDG_DATA_HOME') or f'{real_home}/.local/share'}/mise",
        )
    cli_home = str(driver.profile / ".cli-home")
    scoped["HOME"] = cli_home
    scoped["USERPROFILE"] = cli_home
    return scoped

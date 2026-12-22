"""Preserve each executable agy model variant verbatim."""

from ..models import MAX_MODELS, parse_models
from .process import Listing, ProbeError, isolated


async def discover_agy(driver, command):
    async with isolated(driver, [*command, "models"]) as peer:
        peer.stdin.close()
        rows = []
        while line := await peer.stdout.readline():
            fields = line.decode().rstrip("\r\n").split("\t")
            if len(fields) != 2:
                continue
            key, label = (s.strip() for s in fields)
            if (
                key
                and label
                and key.isprintable()
                and label.isprintable()
                and not key.startswith("-")
            ):
                rows.append({"id": key, "name": label})
                if len(rows) > MAX_MODELS:
                    raise ProbeError("model_limit")
        if await peer.process.wait():
            raise ProbeError("process_failed")
        return Listing(parse_models({"data": rows}, "agy"))

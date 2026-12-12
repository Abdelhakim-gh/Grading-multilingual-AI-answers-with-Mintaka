"""Record the inputs and outputs of a study command."""

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import file_digest
from importlib import metadata
import json
from pathlib import Path
import platform
from tempfile import NamedTemporaryFile
from time import perf_counter


def sha256(path):
    with Path(path).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read_jsonl(path):
    with Path(path).open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


@contextmanager
def atomic_text(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
    )
    temporary = Path(stream.name)
    try:
        with stream:
            yield stream
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_json(path, data):
    with atomic_text(path) as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def write_jsonl(path, rows):
    with atomic_text(path) as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def checksums(paths):
    return {str(path): sha256(path) for path in paths if Path(path).is_file()}


@contextmanager
def run_log(command, config, *, inputs=(), outputs=()):
    started = datetime.now(timezone.utc)
    clock = perf_counter()
    counts = {}
    record = {
        "command": command,
        "start_utc": started.isoformat(),
        "config_path": str(config.source),
        "config": config.data,
        "inputs": checksums((config.source, *inputs)),
    }
    try:
        yield counts
    except BaseException as error:
        record["status"] = "failed"
        record["error"] = f"{type(error).__name__}: {error}"
        raise
    else:
        record["status"] = "complete"
        record["outputs"] = checksums(outputs)
    finally:
        record["end_utc"] = datetime.now(timezone.utc).isoformat()
        record["duration_s"] = perf_counter() - clock
        record["counts"] = counts
        record["versions"] = {"python": platform.python_version()}
        for name in ("mgrade", "numpy", "requests", "PyYAML"):
            try:
                record["versions"][name] = metadata.version(name)
            except metadata.PackageNotFoundError:
                pass
        stamp = started.strftime("%Y%m%dT%H%M%S%fZ")
        write_json(config.paths["logs"] / f"{command}-{stamp}.json", record)

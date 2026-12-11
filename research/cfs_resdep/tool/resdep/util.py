"""Small shared helpers: errors, JSON and JSON Lines input/output, hashing."""

import hashlib
import json
import os


class ResdepError(Exception):
    """An input problem that stops a command; the message names the file and the field."""


def load_json(path, what="file"):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise ResdepError(f"{what} not found: {path}")
    except json.JSONDecodeError as e:
        raise ResdepError(f"{path}: not valid JSON: {e}")


def write_json(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=False, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def read_jsonl(path, what="file"):
    out = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError as e:
                    raise ResdepError(f"{path}:{n}: not valid JSON: {e}")
    except FileNotFoundError:
        raise ResdepError(f"{what} not found: {path}")
    return out


def write_jsonl(path, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=False, ensure_ascii=False))
            f.write("\n")
    os.replace(tmp, path)


def canon(x):
    """Canonical text of a JSON value, used to compare abstract values and locations."""
    return json.dumps(x, sort_keys=True, separators=(",", ":"))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def require(obj, key, where):
    """Return obj[key] or raise a clear error naming the missing field."""
    if not isinstance(obj, dict):
        raise ResdepError(f"{where}: expected an object, found {type(obj).__name__}")
    if key not in obj:
        raise ResdepError(f"{where}: missing field '{key}'")
    return obj[key]


def bump(counter, key, n=1):
    counter[key] = counter.get(key, 0) + n

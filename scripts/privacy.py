"""Offline EasyDNS privacy checks. Never print matched values or unsafe paths."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import quote_from_bytes

# Always check the current tree. Earlier immutable releases contain workstation
# paths, so inspect intermediate revisions only after the cleanup commit.
BASE = "c00b373faccc0a16e83d931f0e60f980c7e28c95"
RULES = Path.home() / ".config/easydns-terraform/privacy-fingerprints.json"
HOME_PATH = re.compile(rb"(?i)(?:/(?:users|home|var/home|private/var/folders)/|[a-z]:/users/)(?!\{user\})[\w.~-]+")
EMAIL = re.compile(rb"[\w.+%-]{1,64}@([\w-]+(?:\.[\w-]+)*\.[a-zA-Z]{2,})")
EXAMPLES = (b"example.com", b"example.net", b"example.org", b"example", b"test", b"invalid")
PRIVATE_KEY = re.compile(rb"-----BEGIN (?:[A-Z0-9 ]*PRIVATE KEY|PGP PRIVATE KEY BLOCK)-----")
TOKEN_PATTERN = re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[\w]{30,}|(?:AKIA|ASIA)[A-Z0-9]{16})\b"
                   rb"|(?i:authorization[\"']?\s*[:=,]\s*[\"']?(?:basic|bearer)\s+[\w+/=.-]{12,})")
ASSIGN = re.compile(
    rb"""(?ix)\b((?:easydns[_-]?)?api[_-]?(?:token|key)|password|passphrase|secret|token|key)
        ["']?\s*(?::=|:|=)[ \t]*(?:"([^"\r\n]+)"|'([^'\r\n]+)'|`([^`]+)`|([^\s,;}\]"'`]+))""")
PLACEHOLDERS = {b"...", b"xxx", b"your-key", b"your-token", b"sandbox-key", b"sandbox-token"}
MOCKS = {b"token", b"key", b"test-token", b"test-key", b"synthetic-token", b"synthetic-key",
         b"synthetic-token-123456", b"customer-secret-response-data"}


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def digest(value):
    return hashlib.sha256(value.lower()).hexdigest()


def load_rules():
    encoded = os.environ.get("EASYDNS_PRIVACY_FINGERPRINTS") or None
    if encoded is None and RULES.exists():
        if RULES.is_symlink() or RULES.stat().st_mode & 0o077:
            raise ValueError("unsafe permissions")
        encoded = RULES.read_bytes()
    if encoded is None:
        return {}
    raw = json.loads(encoded)
    if not isinstance(raw, dict) or not raw:
        raise ValueError("invalid rules")
    rules = {}
    for size, entries in raw.items():
        n = int(size)
        if not 4 <= n <= 1024 or not isinstance(entries, list) or not entries:
            raise ValueError("invalid size")
        if not all(re.fullmatch("[a-f0-9]{64}", h) for h in entries):
            raise ValueError("invalid digest")
        rules[n] = set(entries)
    return rules


def configure():
    if "EASYDNS_PRIVACY_FINGERPRINTS" in os.environ:
        raise ValueError("cannot merge CI rules")
    values = {v.strip() for v in sys.stdin.buffer if v.strip()}
    for name in ("EASYDNS_API_TOKEN", "EASYDNS_API_KEY", "EASYDNS_USERNAME"):
        if os.environ.get(name):
            values.add(os.environ[name].encode())
    if os.environ.get("EASYDNS_API_TOKEN") and os.environ.get("EASYDNS_API_KEY"):
        values.add((os.environ["EASYDNS_API_TOKEN"] + ":" + os.environ["EASYDNS_API_KEY"]).encode())
    if not values or any(not 4 <= len(v) <= 1024 for v in values):
        raise ValueError("invalid input")
    rules = load_rules()
    for value in values:
        for variant in (value, quote_from_bytes(value, safe="").encode(), base64.b64encode(value)):
            if len(variant) <= 1024:
                rules.setdefault(len(variant), set()).add(digest(variant))
    RULES.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=RULES.parent, delete=False) as f:
        json.dump({n: sorted(entries) for n, entries in rules.items()}, f)
    os.replace(f.name, RULES)
    print("Updated private fingerprints outside Git.")


def protected(data, rules):
    # Do not split on punctuation in keys, addresses or encoded values.
    if not rules:
        return False
    for line in data.lower().splitlines():
        for n, hashes in rules.items():
            for i in range(len(line) - n + 1):
                if hashlib.sha256(line[i:i+n]).hexdigest() in hashes:
                    return True
    return False


def forbidden(path):
    parts = path.lower().split(b"/")
    name = parts[-1]
    return (bool(set(parts) & {b".terraform", b"credentials", b".secrets", b"private-artifacts"})
            or name in {b".env", b".netrc", b"tfplan", b"privacy-fingerprints.json"}
            or name.startswith((b".env.", b"tfplan."))
            or any(ext in name for ext in (b".tfvars", b".tfstate", b".tfplan"))
            or name.endswith((b".log", b".pem", b".key", b".p12", b".pfx", b".crt", b".plan")))


def personal_email(path, data):
    for match in EMAIL.finditer(data.lower()):
        domain = match[1]
        if any(domain == d or domain.endswith(b"." + d) for d in EXAMPLES):
            continue
        if domain == b"users.noreply.github.com" or match[0] == b"noreply@github.com":
            continue
        if path == b"project/api/openapi/easydns-v1.1.1.yaml" and match[0] in (
                b"easyapi" + b"@easydns.com", b"support" + b"@easydns.com"):
            continue
        if path == b"internal/provider/acceptance_safety_test.go" and match[0] == b"pass" + b"@sandbox.rest.easydns.net":
            continue
        return True
    return False


def literal_credential(path, data):
    for m in ASSIGN.finditer(data):
        value = m[2] or m[3] or m[4] or m[5]
        if value in PLACEHOLDERS or value.startswith((b"$", b"var.", b"local.", b"data.")):
            continue
        if path.endswith(b"_test.go") and value in MOCKS:
            continue
        if m[5] and path.endswith(b".go"):
            continue  # Unquoted Go expressions.
        return True
    return False


def reason(path, data, rules):
    if data.startswith(b"PK\x03\x04"):
        return "archive or saved plan"
    if protected(data, rules):
        return "protected account information"
    if HOME_PATH.search(data.replace(b"\\", b"/").replace(b"//", b"/")):
        return "workstation path"
    if personal_email(path, data):
        return "personal email"
    if PRIVATE_KEY.search(data) or TOKEN_PATTERN.search(data) or literal_credential(path, data):
        return "possible credential"
    if (data.lstrip().startswith(b"{") and b'"terraform_version"' in data and
            any(key in data for key in (b'"serial"', b'"planned_values"', b'"resource_changes"', b'"values"'))):
        return "Terraform state or plan"
    return None


def check_blob(path, oid, rules, size=None):
    if forbidden(path) or reason(b"", path, rules):
        return "restricted filename (path withheld)"
    if int(size or git("cat-file", "-s", oid)) > 8 << 20:
        return "oversize file (contents withheld)"
    finding = reason(path, git("cat-file", "blob", oid), rules)
    if finding:
        return f"{ascii(os.fsdecode(path))} ({finding})"
    return None


def files(entries, rules, seen):
    for entry in entries.rstrip(b"\0").split(b"\0"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        _, kind, oid, size = meta.split()
        if kind != b"blob":
            raise ValueError("unsupported Git object")
        if (path, oid) not in seen:
            seen.add((path, oid))
            finding = check_blob(path, oid, rules, size)
            if finding:
                yield finding


def staged(rules):
    changed = git("diff", "--cached", "--no-renames", "--diff-filter=AMT", "--name-only", "-z")
    for path in changed.split(b"\0"):
        if path:
            finding = check_blob(path, b":" + path, rules)
            if finding:
                yield finding


def revisions(tip, rules, seen):
    if git("rev-parse", "--is-shallow-repository").strip() == b"true":
        raise ValueError("full history required")
    if git("cat-file", "-t", tip).strip() == b"tag":
        finding = reason(b"", git("cat-file", "tag", tip), rules)
        if finding:
            yield "tag metadata (" + finding + ")"
    head = git("rev-parse", "--verify", tip + "^{commit}").strip()
    args = [head]
    if subprocess.run(["git", "cat-file", "-e", BASE], capture_output=True).returncode == 0:
        args.append("^" + BASE)
    # Also scan the tip if it equals or predates the cleanup boundary.
    for commit in dict.fromkeys([head] + git("rev-list", *args).splitlines()):
        label = commit[:10].decode()
        meta = git("show", "-s", "--format=%an <%ae>%n%cn <%ce>%n%B", commit)
        finding = reason(b"", meta, rules)
        if finding:
            yield f"{label} commit metadata ({finding})"
        for finding in files(git("ls-tree", "-rlz", commit), rules, seen):
            yield f"{label} {finding}"


def findings(args, rules):
    if args.staged:
        yield from staged(rules)
    elif args.message:
        data = b"\n".join((args.message.read_bytes(), git("var", "GIT_AUTHOR_IDENT"),
                           git("var", "GIT_COMMITTER_IDENT")))
        finding = reason(b"", data, rules)
        if finding:
            yield "commit metadata (" + finding + ")"
    elif args.push:
        seen = set()
        for line in sys.stdin.buffer:
            local, oid, remote, _ = line.split()
            if not oid.strip(b"0"):
                continue
            if reason(b"", local + b"\n" + remote, rules):
                yield "restricted reference name"
            yield from revisions(oid.decode("ascii"), rules, seen)
    else:
        yield from revisions(args.ref, rules, set())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--configure", action="store_true")
    modes.add_argument("--staged", action="store_true")
    modes.add_argument("--message", type=Path)
    modes.add_argument("--push", action="store_true")
    modes.add_argument("--ref", default="HEAD")
    parser.add_argument("--require-private", action="store_true")
    args = parser.parse_args()
    try:
        if args.configure:
            configure()
            return 0
        rules = load_rules()
        if args.require_private and not rules:
            sys.exit("Private fingerprints unavailable. Configure them before continuing.")
        issues = list(findings(args, rules))
        if issues:
            for issue in issues[:20]:
                print("Privacy check failed:", issue, file=sys.stderr)
            return 1
        print("Privacy checks passed", "(including private fingerprints)." if rules else "(generic rules only).")
        return 0
    except (OSError, ValueError, TypeError, subprocess.CalledProcessError):
        print("Privacy inspection failed. Check Git history, configuration and file permissions. Details withheld.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

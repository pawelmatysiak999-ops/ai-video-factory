"""Check publishable files for common credentials, private paths and large files."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES = {
    "credential": re.compile(r"(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16})"),
    "private-key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "user-path": re.compile(r"(?:[A-Za-z]:[\\/](?:Users|Documents and Settings)[\\/][^\\/\s]+|/(?:Users)/[^/\s]+/|/(?:home)/[^/\s]+/)"),
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
}

def main():
    result = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            cwd=ROOT, capture_output=True, check=True)
    paths = sorted(set(result.stdout.decode("utf-8").split("\0")) - {""})
    issues = []
    for name in paths:
        path = ROOT / name
        if not path.is_file():
            continue
        if path.stat().st_size > 5 * 1024 * 1024:
            issues.append(f"{name}: file exceeds 5 MiB")
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            if path.suffix.lower() not in {".png"}:
                issues.append(f"{name}: unexpected binary")
            continue
        for line_no, line in enumerate(content.splitlines(), 1):
            for rule, pattern in RULES.items():
                if pattern.search(line):
                    issues.append(f"{name}:{line_no}: {rule}")
    print("\n".join(issues) if issues else f"PASS: {len(paths)} publishable files checked")
    return bool(issues)

if __name__ == "__main__":
    raise SystemExit(main())

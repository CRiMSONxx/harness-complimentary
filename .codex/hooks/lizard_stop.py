"""Report Lizard complexity for changed C/C++ files at Codex turn end."""
import json
import os
from pathlib import Path
import subprocess
import sys

LIMIT = 15
EXTENSIONS = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".ipp", ".inl", ".tpp"}


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True)


def check(cwd):
    probe = git(cwd, "rev-parse", "--is-inside-work-tree")
    if probe.returncode and b"not a git repository" in probe.stderr.lower():
        return {}
    probe.check_returncode()
    names = set()
    for args in [
        ("ls-files", "-z", "--modified", "--others", "--exclude-standard", "--", "."),
        ("diff", "--cached", "--name-only", "--relative", "--diff-filter=ACMRT", "-z", "--", "."),
    ]:
        result = git(cwd, *args)
        result.check_returncode()
        names.update(os.fsdecode(item) for item in result.stdout.split(b"\0") if item)
    files = sorted(name for name in names if Path(name).suffix.lower() in EXTENSIONS
                   and (cwd / name).is_file() and not (cwd / name).is_symlink())
    if not files:
        return {}
    import lizard
    findings = []
    count = maximum = 0
    for name in files:
        for fn in lizard.analyze_file(str(cwd / name)).function_list:
            count += 1
            score = fn.cyclomatic_complexity
            maximum = max(maximum, score)
            if score > LIMIT:
                findings.append((score, name, fn.start_line, fn.name))
    lines = [f"Lizard checked {len(files)} changed C/C++ file(s), {count} function(s). "
             f"Highest CCN {maximum}. {len(findings)} above {LIMIT}."]
    for score, name, line, func in sorted(findings, key=lambda item: -item[0])[:20]:
        lines.append(f"{name}:{line}  {func}  CCN {score}")
    if len(findings) > 20:
        lines.append(f"{len(findings) - 20} more above the limit.")
    return {"systemMessage": "\n".join(lines)}


if __name__ == "__main__":
    try:
        response = check(Path(json.load(sys.stdin)["cwd"]))
    except Exception as error:
        response = {"systemMessage": f"Lizard check could not finish: {error}"}
    print(json.dumps(response))

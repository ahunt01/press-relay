"""Offline integrity check for a published Press Relay evidence bundle.

Run from the repository root with Python 3.11+: python3 verify_release.py
Reads the archived proofs into a temporary workspace. No network or third-party package is needed.
"""
from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile
from zipfile import ZipFile, BadZipFile

ROOT = Path(__file__).resolve().parent
MAX_ARCHIVE = 8 * 1024 * 1024
MAX_MEMBER = 16 * 1024
MAX_TOTAL = 2 * 1024 * 1024
EXPECTED = {
    f"evidence/{scenario}{mode}/proofs/PR-{ticket}.csv"
    for scenario in ("", "repeat/", "sequential/")
    for mode in ("share", "control")
    for ticket in range(310, 346)
}
MODES = (
    ("evidence/share", "evidence/control", "paired"),
    ("evidence/sequential/share", "evidence/sequential/control", "sequential"),
    ("evidence/repeat/share", "evidence/repeat/control", "repeat"),
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def collect_proofs(archive: Path) -> dict[str, bytes]:
    require(archive.is_file(), f"Missing archive: {archive}")
    require(archive.stat().st_size <= MAX_ARCHIVE, "Proof archive exceeds size limit")
    try:
        with ZipFile(archive, "r") as bundle:
            infos = bundle.infolist()
            names = [entry.filename for entry in infos]
            require(len(names) == len(set(names)), "Archive contains duplicate member names")
            require(set(names) == EXPECTED,
                    f"Proof member list differs: {len(set(names) ^ EXPECTED)} unexpected or missing paths")
            total = 0
            result: dict[str, bytes] = {}
            for item in infos:
                name = item.filename
                path = PurePosixPath(name)
                require(not item.is_dir() and not path.is_absolute() and
                        ".." not in path.parts and "\\" not in name and
                        re.fullmatch(r"evidence/(?:repeat/|sequential/)?(?:share|control)/proofs/PR-3[1-4][0-9]\.csv", name),
                        f"Unsafe proof member path: {name!r}")
                require(item.file_size <= MAX_MEMBER, f"Proof member too large: {name}")
                require(item.compress_size <= MAX_MEMBER, f"Compressed proof member too large: {name}")
                total += item.file_size
                require(total <= MAX_TOTAL, "Expanded proof size exceeds limit")
                with bundle.open(item, "r") as stream:
                    data = stream.read(MAX_MEMBER + 1)
                require(len(data) == item.file_size and len(data) <= MAX_MEMBER,
                        f"Invalid proof size: {name}")
                result[name] = data
            return result
    except BadZipFile as exc:
        raise ValueError("Invalid proof archive") from exc


def verify(root: Path) -> dict:
    root = root.resolve()
    proofs = collect_proofs(root / "proofs.zip")
    required = [root / name for name in (
        "audit.py", "preflight.py", "run.py", "viewer.html", "localmeko.py",
        "evidence/summary.json", "docs/report.html")]
    require(all(path.is_file() for path in required), "Release is missing a required verifier or report file")
    try:
        summary = json.loads((root / "evidence/summary.json").read_text(encoding="utf-8"))
        require(set(summary) == {"paired", "sequential", "repeat"},
                "Summary must describe exactly three benchmark designs")
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid evidence/summary.json") from exc

    import audit
    import run as runner
    with tempfile.TemporaryDirectory(prefix="press-relay-verify-") as temporary:
        work = Path(temporary)
        for shared, control, _ in MODES:
            for source in (shared, control):
                rel = Path(source)
                source_log = root / rel / "run.json"
                require(source_log.is_file(), f"Missing run log: {rel}/run.json")
                destination = work / rel / "run.json"
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source_log, destination)
                proof_dir = destination.parent / "proofs"
                proof_dir.mkdir()
                prefix = rel.as_posix() + "/proofs/"
                for name, data in proofs.items():
                    if name.startswith(prefix):
                        (proof_dir / PurePosixPath(name).name).write_bytes(data)

        for shared, control, key in MODES:
            report = audit.compare(work / shared, work / control)
            require(report == summary[key], f"Published summary differs from audited {key} results")

        paired = work / MODES[0][0]
        runner.render(json.loads((paired / "run.json").read_text("utf-8")),
                      paired, work / MODES[0][1])
        expected_report = (root / "docs/report.html").read_bytes()
        require((paired / "report.html").read_bytes() == expected_report,
                "Rendered report differs from docs/report.html")
        return {"proof_files": len(proofs), "designs": len(MODES),
                "report_bytes": len(expected_report), "summary": summary}


def main() -> int:
    try:
        result = verify(ROOT)
    except (OSError, ValueError, KeyError, TypeError, AssertionError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(f"PASS: {result['proof_files']} proof files, {result['designs']} audited comparisons, "
          f"rendered report matches ({result['report_bytes']} bytes).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

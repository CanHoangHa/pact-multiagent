#!/usr/bin/env python3
"""Verify and build a publication source ZIP without changing its content."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path, PurePosixPath

from prepare_staging_revision import digest_file, json_bytes


def verify(archive: Path, output: Path, *, compile_tex: bool = True) -> dict:
    archive, output = archive.resolve(), output.resolve()
    if output.exists():
        raise FileExistsError("paper verification output must be new")
    with zipfile.ZipFile(archive) as bundle:
        files = [item for item in bundle.infolist() if not item.is_dir()]
        mains = [item.filename for item in files if item.filename.endswith("/main.tex")]
        if len(mains) != 1:
            raise ValueError("expected one publication main.tex")
        prefix = mains[0].removesuffix("main.tex")
        payloads = {}
        folded = set()
        for item in files:
            if not item.filename.startswith(prefix):
                raise ValueError("file outside publication source root")
            relative = item.filename[len(prefix):]
            path = PurePosixPath(relative)
            if path.is_absolute() or ".." in path.parts or "\\" in relative or ":" in relative:
                raise ValueError("unsafe paper ZIP path")
            if relative.casefold() in folded or item.file_size > 32 * 1024**2:
                raise ValueError("duplicate/oversized publication source member")
            folded.add(relative.casefold())
            payloads[relative] = bundle.read(item)
    sums = {}
    for line in payloads["SOURCE_SHA256SUMS.txt"].decode().splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})\s+\*?(?:\./)?(.+)", line)
        if not match or match[2] in sums:
            raise ValueError("invalid/duplicate publication checksum")
        sums[match[2]] = match[1]
    if set(sums) != set(payloads) - {"SOURCE_SHA256SUMS.txt"}:
        raise ValueError("publication checksum inventory differs from ZIP payload")
    for name, digest in sums.items():
        if hashlib.sha256(payloads[name]).hexdigest() != digest:
            raise ValueError(f"publication source hash mismatch: {name}")
    output.mkdir(parents=True)
    source = output / "source"
    source.mkdir()
    for name, data in payloads.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as sink:
            sink.write(data)
    report = {"schema": "pact.publication-source-verification/v1", "archive_sha256": digest_file(archive),
              "source_checksums_verified": len(sums), "source_unchanged": True,
              "status": "SOURCE_VERIFIED_NOT_BUILT", "commands": [], "visual_review_performed": False}
    if compile_tex:
        pdflatex, bibtex = shutil.which("pdflatex"), shutil.which("bibtex")
        if not pdflatex or not bibtex:
            report["status"] = "BUILD_UNAVAILABLE"
        else:
            build = output / "build"
            build.mkdir()
            environment = os.environ.copy()
            environment["BIBINPUTS"] = str(source) + os.pathsep + environment.get("BIBINPUTS", "")
            environment["BSTINPUTS"] = str(source) + os.pathsep + environment.get("BSTINPUTS", "")
            tex = [pdflatex, "-disable-installer", "-no-shell-escape", "-halt-on-error", "-interaction=nonstopmode", "-recorder", f"-output-directory={build}", "main.tex"]
            for number, (argv, cwd) in enumerate(((tex, source), ([bibtex, "main"], build), (tex, source), (tex, source)), 1):
                with (output / f"command-{number}.log").open("wb") as log:
                    result = subprocess.run(argv, cwd=cwd, env=environment, stdout=log, stderr=subprocess.STDOUT, timeout=180, check=False)
                report["commands"].append({"argv": argv, "exit_code": result.returncode})
                if result.returncode:
                    report["status"] = "BUILD_FAILED"
                    break
            else:
                pdf = build / "main.pdf"
                if not pdf.is_file():
                    raise ValueError("compiler returned success but PDF is absent")
                report.update(status="BUILD_PASS_VISUAL_REVIEW_PENDING", pdf_sha256=digest_file(pdf))
    (output / "report.json").write_bytes(json_bytes(report))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--no-compile", action="store_true")
    args = parser.parse_args()
    report = verify(args.archive, args.output_root, compile_tex=not args.no_compile)
    print(json.dumps(report, indent=2))
    return 0 if report["status"] in {"SOURCE_VERIFIED_NOT_BUILT", "BUILD_PASS_VISUAL_REVIEW_PENDING"} else 2


if __name__ == "__main__":
    raise SystemExit(main())

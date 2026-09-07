from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class FileChange:
    path: str
    additions: int | None = None
    deletions: int | None = None
    kind: str = "modify"


@dataclass(frozen=True)
class CommitRecord:
    commit: str
    timestamp: str
    parents: tuple[str, ...]
    changes: tuple[FileChange, ...]

    @property
    def is_merge(self) -> bool:
        return len(self.parents) > 1


def _num(value: str) -> int | None:
    return None if value == "-" else int(value)


def expand_rename_path(path: str) -> tuple[str, ...]:
    """Expand Git rename notation while preserving literal braces.

    Handles both:

        old/path => new/path

    and Git compact rename notation:

        prefix/{old => new}/suffix

    The old/new fragments may themselves contain balanced braces,
    as occurs in Cookiecutter/Jinja template paths.
    """
    marker = " => "

    if marker not in path:
        return (path,)

    arrow = path.find(marker)

    # Track unmatched opening braces immediately before the arrow.
    # Balanced literal braces disappear from the stack; an unmatched
    # brace containing the arrow is Git's compact-rename wrapper.
    stack: list[int] = []

    for index, char in enumerate(path[:arrow]):
        if char == "{":
            stack.append(index)
        elif char == "}" and stack:
            stack.pop()

    if stack:
        open_index = stack[-1]

        # Find the matching closing brace, respecting nested literal
        # braces in the new path fragment.
        depth = 0
        close_index = None

        for index in range(open_index, len(path)):
            char = path[index]

            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1

                if depth == 0:
                    close_index = index
                    break

        if close_index is not None and close_index > arrow:
            inside = path[
                open_index + 1:
                close_index
            ]

            if marker in inside:
                old, new = inside.split(
                    marker,
                    1,
                )

                prefix = path[:open_index]
                suffix = path[
                    close_index + 1:
                ]

                return (
                    prefix + old + suffix,
                    prefix + new + suffix,
                )

    # Non-compact rename. Any braces are literal path content.
    old, new = path.split(
        marker,
        1,
    )

    return old, new

def parse_numstat_line(line: str) -> tuple[FileChange, ...] | None:
    parts = line.split("\t", 2)
    if len(parts) != 3:
        return None
    add, delete, path = parts
    try:
        additions, deletions = _num(add), _num(delete)
    except ValueError:
        return None
    paths = expand_rename_path(path)
    kind = "rename" if " => " in path else "modify"
    if len(paths) == 1:
        return (FileChange(paths[0], additions, deletions, kind),)
    return (FileChange(paths[0], 0, 0, kind), FileChange(paths[1], additions, deletions, kind))


def parse_raw_line(line: str) -> tuple[str, tuple[str, ...]] | None:
    if not line.startswith(":") or "\t" not in line:
        return None
    meta, path_text = line[1:].split("\t", 1)
    fields = meta.split()
    if len(fields) < 5:
        return None
    status = fields[4][0]
    paths = tuple(path_text.split("\t"))
    return status, paths


def parse_commit_header(line: str) -> tuple[str, str, tuple[str, ...]] | None:
    if not line.startswith("@@@\t"):
        return None
    fields = line.split("\t", 3)
    if len(fields) != 4:
        raise ValueError(f"malformed commit header: {line!r}")
    commit, timestamp, parent_text = fields[1:]
    return commit, timestamp, tuple(parent_text.split()) if parent_text else ()


def parse_commit_block(header: tuple[str, str, tuple[str, ...]], lines: Iterable[str]) -> CommitRecord:
    raw: list[tuple[str, tuple[str, ...]]] = []
    numstats: list[tuple[FileChange, ...]] = []
    for line in lines:
        parsed_raw = parse_raw_line(line)
        if parsed_raw:
            raw.append(parsed_raw)
            continue
        parsed_num = parse_numstat_line(line)
        if parsed_num:
            numstats.append(parsed_num)
    changes: list[FileChange] = []
    for index, entries in enumerate(numstats):
        status = raw[index][0] if index < len(raw) else "M"
        kind = "rename" if status == "R" else "copy" if status == "C" else entries[0].kind
        changes.extend(FileChange(x.path, x.additions, x.deletions, kind) for x in entries)
    return CommitRecord(header[0], header[1], header[2], tuple(changes))


def parse_log(lines: Iterable[str]) -> Iterable[CommitRecord]:
    header = None
    block: list[str] = []
    for raw_line in lines:
        line = raw_line.rstrip("\r\n")
        parsed = parse_commit_header(line)
        if parsed is not None:
            if header is not None:
                yield parse_commit_block(header, block)
            header, block = parsed, []
        elif header is not None:
            block.append(line)
    if header is not None:
        yield parse_commit_block(header, block)

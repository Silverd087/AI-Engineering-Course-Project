"""edit_file: replace exact text in one allowed file (task B6)."""

from fnmatch import fnmatch
from pathlib import Path

from pydantic import Field, ValidationError

from agent.tools.base import ErrorType, StrictArgs, ToolResult
from sandbox.manager import PathEscapeError, resolve_in_workspace


class EditFileArgs(StrictArgs):
    path: str
    old: str = Field(min_length=1)
    new: str


def make_edit_file(allowed_files: list[str]):
    """Build edit_file for one migration. allowed_files are glob patterns from the spec, e.g. ['src/**']."""

    def edit_file(workspace: str, args: dict) -> ToolResult:
        try:
            parsed = EditFileArgs.model_validate(args)
        except ValidationError as e:
            return ToolResult.failure(
                ErrorType.BAD_ARGUMENTS,
                f"Invalid arguments: {e.errors()[0]['msg']}. Use 'path', 'old' and 'new'.",
            )

        if parsed.old in parsed.new:
            return ToolResult.failure(
                ErrorType.BAD_ARGUMENTS,
                "The new text contains the old text, so repeating this edit would keep changing the file. "
                "Use an 'old' text that does not appear inside 'new'.",
            )

        root = Path(workspace).resolve()
        try:
            target = resolve_in_workspace(root, parsed.path)
        except PathEscapeError:
            return ToolResult.failure(
                ErrorType.OUTSIDE_WORKSPACE,
                f"'{parsed.path}' is outside the workspace. Edit only files inside the repository.",
            )

        rel = target.relative_to(root).as_posix()
        if not any(fnmatch(rel, pattern) for pattern in allowed_files):
            return ToolResult.failure(
                ErrorType.NOT_ALLOWED,
                f"'{parsed.path}' is not a file this migration may edit. Allowed: {', '.join(allowed_files)}.",
            )

        if not target.is_file():
            return ToolResult.failure(
                ErrorType.NOT_FOUND,
                f"File '{parsed.path}' not found. Use list_files to see available paths.",
            )

        # newline="" reads \r\n line endings exactly as they are on disk. read_file shows the model
        # \n line endings, so match on \n text and write the file back in its own style. Otherwise
        # any multi-line `old` copied from read_file can never match a CRLF file.
        with target.open("r", encoding="utf-8", newline="") as f:
            raw = f.read()
        crlf = "\r\n" in raw
        text = raw.replace("\r\n", "\n")
        old = parsed.old.replace("\r\n", "\n")
        new = parsed.new.replace("\r\n", "\n")

        count = text.count(old)
        if count == 0:
            if new in text:
                return ToolResult.success({"changed": False, "note": "The change was already applied."})
            return ToolResult.failure(
                ErrorType.NO_MATCH,
                f"The 'old' text was not found in '{parsed.path}'. Use read_file to copy the exact current text.",
            )
        if count > 1:
            return ToolResult.failure(
                ErrorType.AMBIGUOUS_MATCH,
                f"The 'old' text appears {count} times in '{parsed.path}'. Include more surrounding lines so it matches once.",
            )

        updated = text.replace(old, new, 1)
        if crlf:
            updated = updated.replace("\n", "\r\n")
        with target.open("w", encoding="utf-8", newline="") as f:
            f.write(updated)
        return ToolResult.success({"changed": True, "path": rel})

    return edit_file
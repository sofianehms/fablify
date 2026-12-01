"""Match repository-relative POSIX paths against segment-based globs."""

from fnmatch import fnmatchcase


def match(path, pattern):
    """Match * and ? within a segment, and ** across zero or more segments."""
    segments = str(path).split("/")
    positions = {0}
    for part in pattern.split("/"):
        if not positions:
            return False
        if part == "**":
            positions = set(range(min(positions), len(segments) + 1))
        else:
            positions = {
                index + 1 for index in positions
                if index < len(segments) and fnmatchcase(segments[index], part)
            }
    return len(segments) in positions

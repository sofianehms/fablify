"""Track files seen in this session and check edits."""

from os.path import relpath
import re
import shlex

from . import config, hookio, paths, proc, refs, state, symbols


EDIT_TOOLS = {"Edit", "Write", "MultiEdit"}
LINT_TIMEOUT = 20


def event_file(event, root):
    """Return the edited or read path if it can be tracked."""
    name = event["tool_input"].get("file_path")
    if name:
        path = root / name
        if not paths.is_sensitive(path):
            return path.resolve()
    return None


def _added_text(event):
    tool_input = event["tool_input"]
    if event["tool_name"] == "Write":
        return (tool_input["content"],)
    if event["tool_name"] == "MultiEdit":
        return (edit["new_string"] for edit in tool_input["edits"])
    return (tool_input["new_string"],)


def _display(path, root):
    return str(path.relative_to(root) if path.is_relative_to(root) else path)


def findings(event, root, path, session, reads):
    """Return up to ten findings and record the pairs emitted this session."""
    flags_path = session / "flagged.json"
    flagged = {tuple(pair) for pair in state.read_json(flags_path, [])}
    messages = []
    for text in _added_text(event):
        for reference, exists in refs.local_refs(path, text, root):
            pair = str(path), str(reference)
            if pair in flagged or reference == path or (exists and str(reference) in reads):
                continue
            reason = "used but not read in this session" if exists else "not found (invented?)"
            messages.append(f"{_display(reference, root)}: {reason}")
            flagged.add(pair)
            if len(messages) == 10:
                break
        if len(messages) < 10:
            for reference, reason in symbols.import_findings(path, text, root):
                pair = str(path), "import", reference
                if pair in flagged:
                    continue
                messages.append(f"{reference}: {reason}")
                flagged.add(pair)
                if len(messages) == 10:
                    break
        if len(messages) == 10:
            break
    if messages:
        state.write_json(flags_path, sorted(flagged))
    return messages


def _lint(command, root, path):
    file_arg = relpath(path, root)
    argv = shlex.split(command)
    if any("{file}" in arg for arg in argv):
        argv = [arg.replace("{file}", file_arg) for arg in argv]
    else:
        argv.append(file_arg)
    result = proc.run(argv, cwd=root, timeout_s=LINT_TIMEOUT)
    if result.timed_out:
        return "Lint command timed out after 20 s."
    if result.code:
        names = "|".join(re.escape(name) for name in (str(path), file_arg, f"./{file_arg}"))
        mention = re.compile(rf"(?<![\w./-])(?:{names})(?![\w./-])")
        matching = "\n".join(line for line in result.output.splitlines() if mention.search(line))
        if matching:
            return proc.fence(proc.excerpt(matching, max_lines=30, max_chars=2000), "lint")
    return None


def handle(event):
    tool = event.get("tool_name")
    if tool != "Read" and tool not in EDIT_TOOLS:
        return None
    root = paths.project_root(event["cwd"])
    path = event_file(event, root)
    if path is None:
        return None

    session = state.session_dir(root, event["session_id"])
    reads_path = session / "reads.json"
    settings = config.load_config(root)[0] if tool in EDIT_TOOLS else None
    messages = []
    with state.locked(reads_path, blocking=True):
        reads = set(state.read_json(reads_path, []))
        if str(path) not in reads:
            reads.add(str(path))
            state.write_json(reads_path, sorted(reads))
        if settings and settings["read_guard"] == "warn":
            messages = findings(event, root, path, session, reads)

    if settings and settings["lint_cmd"]:
        lint = _lint(settings["lint_cmd"], root, path)
        if lint:
            messages.append(lint)
    if messages:
        return {"hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": "\n".join(messages),
        }}
    return None


def main(argv):
    return hookio.run_hook("post_edit", handle)

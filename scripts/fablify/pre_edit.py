"""Request confirmation before edits that trigger a configured read, import, or test guard."""

from . import config, globs, hookio, paths, state, tdd
from .post_edit import EDIT_TOOLS, event_file, findings


def handle(event):
    if event.get("tool_name") not in EDIT_TOOLS:
        return None
    root = paths.project_root(event["cwd"])
    settings, _ = config.load_config(root)
    strict = settings["tdd"]["strict"]
    ask = settings["read_guard"] == "ask"
    if not strict and not ask:
        return None
    file_path = event["tool_input"].get("file_path")
    if not file_path:
        return None

    messages = []
    if strict:
        path = (root / file_path).resolve()
        name = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.as_posix()
        window = settings["tdd"]["red_window_s"]
        if (not any(globs.match(name, pattern) for pattern in settings["can_fail"]["test_globs"])
                and not tdd.recent_red(root, window)):
            messages.append(f"no failing test in the last {window / 60:g} min")
    if ask:
        path = event_file(event, root)
        if path is not None:
            session = state.session_dir(root, event["session_id"])
            reads_path = session / "reads.json"
            with state.locked(reads_path, blocking=True):
                reads = set(state.read_json(reads_path, []))
                messages.extend(findings(event, root, path, session, reads))
    if messages:
        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": "\n".join(messages),
        }}
    return None


def main(argv):
    return hookio.run_hook("pre_edit", handle)

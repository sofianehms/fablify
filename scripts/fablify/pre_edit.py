"""Request confirmation before edits that reference unknown files."""

from . import config, hookio, paths, state
from .post_edit import EDIT_TOOLS, event_file, findings


def handle(event):
    if event.get("tool_name") not in EDIT_TOOLS:
        return None
    root = paths.project_root(event["cwd"])
    if config.load_config(root)[0]["read_guard"] != "ask":
        return None
    path = event_file(event, root)
    if path is None:
        return None

    session = state.session_dir(root, event["session_id"])
    reads_path = session / "reads.json"
    with state.locked(reads_path, blocking=True):
        reads = set(state.read_json(reads_path, []))
        messages = findings(event, root, path, session, reads)
    if messages:
        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": "\n".join(messages),
        }}
    return None


def main(argv):
    return hookio.run_hook("pre_edit", handle)

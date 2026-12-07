"""Finish the registered harness_setup projection when an older CLI performed the upgrade."""

from pathlib import Path

from tbook import template


def migrate(root: Path) -> list[str]:
    path = template.WORKFLOW_OPTIONS["harness_setup"]
    source = Path(__file__).resolve().parents[2]
    cfg = template.TemplateConfig.load(root)
    if cfg.protects(path):
        return []
    manifest = template.Manifest.load(source)
    if manifest is None or path not in manifest.files:
        return []
    up = template.Upstream(source, str(source), "", "", cfg, manifest, manifest)
    choice = template.Action(path, template.ADD, upstream=up.manifest.files[path])
    template.select_workflow_hosts(root, None, up, [choice])
    gate = template.WORKFLOW_GATE.search(choice.content)
    if not gate or not gate[1]:
        return []
    # The old CLI projected the repository prefix alone. Touch only its exact managed output.
    canonical = (source / path).read_bytes()
    old_gate = template.WORKFLOW_GATE.search(canonical)
    if old_gate is None:
        return []
    previous = canonical[:old_gate.start(1)] + gate[1] + canonical[old_gate.end(1):]
    actions = []
    for suffix, kind in (("", template.UPDATE), (template.CONFLICT_SUFFIX, template.CONFLICT)):
        dest = root / (path + suffix)
        if template._inside(root, dest) and not dest.is_symlink() and dest.is_file() and dest.read_bytes() == previous:
            actions.append(template.Action(path, kind, upstream=choice.upstream, content=choice.content))
    errors = template.apply_plan(root, up, actions)
    if errors:
        raise template.TemplateError("\n".join(errors))
    return [f"Projected the declared installation host in {path}"] if actions else []

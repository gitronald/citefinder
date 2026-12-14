---
paths:
  - "citefinder/prompts/**"
  - "citefinder/host.py"
  - ".claude/skills/**"
---

# Skill packaging

The `use-citefinder` skill is packaged with
[pkgskills](https://pypi.org/project/pkgskills/), declared in `host.py`: the
body lives only in `citefinder/prompts/skills/use-citefinder/SKILL.md` and is
printed by `uv run citefinder skill`; each file in `references/` is a declared `Doc`
printed by `uv run citefinder doc use-citefinder/<name>`. Prompts write commands as
`{cli} ...`, rendered to the mode-correct invocation, and `tests/test_host.py`
checks every such mention resolves.

`.claude/skills/use-citefinder/SKILL.md` is a **generated stub**: frontmatter
triggers plus a pointer to that command, written by `uv run citefinder install
--local`. Edit the prompt body, never the stub. The stub does not need
regenerating unless the frontmatter or the stub template itself changes.
`uv run citefinder install --check` reports stub drift. Bump the body's
`metadata.version` when its instructions change materially.

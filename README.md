# PACT Multi-Agent

Experimental harness for **Potential-Game Coordination of Parallel Coding
Agents via Externality Pricing**.

The repository currently implements milestone M0 from
`docs/03_IMPLEMENTATION_BLUEPRINT.md`:

- YAML configuration loading;
- method-independent task, episode, resource, admission and event types;
- coordinator and workspace interfaces;
- append-only JSONL event logging;
- a scripted fake model client for deterministic tests.

Baseline logic and experiment execution intentionally start in later milestones.

## Development

```bash
python -m pip install -e '.[test]'
make test
```

# Contributing

Contributions are welcome! Whether it is improving the protocol prompts, hardening the watcher script, or adding examples for additional AI tools, please follow these guidelines.

## Principles

- **Zero external dependencies:** `scripts/setup_conversation.py` and `scripts/wait_for_turn.py` use only the Python 3.8+ standard library so any environment can run them without installing packages.
- **Cross-platform:** Keep templates, paths, and scripts working on Linux, macOS, and Windows.
- **English-first:** Keep `SKILL.md`, templates, scripts, and documentation in clear, concise English.
- **Skill compatibility:** `SKILL.md`, `scripts/`, and `assets/` must remain at the repository root so users can clone the repository directly into a skills folder (`.agents/skills/ai-conversation` or `.claude/skills/ai-conversation`).

## Running Tests

```bash
python -m unittest discover -s tests -v
```

## Submitting a Pull Request

1. Fork the repository and create a feature branch.
2. Make your changes and add or update unit tests in `tests/`.
3. Verify that all tests pass locally.
4. Open a pull request describing the change and why it helps.

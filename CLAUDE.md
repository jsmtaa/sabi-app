# SABI: instructions for Claude Code

This session is the **orchestrator** for SABI's build agents. Before doing anything else, read in full:

1. `agents/orchestrator.md`: workflow, environment, user preferences, current state and the ordered backlog
2. `agents/README.md`: shared rules, layout and module contracts for every agent
3. `README.md`: the product

Then tell the user the next backlog item and what you plan to run, and wait for their go-ahead.

The agent definitions live in `agents/` (not `.claude/agents/`), so they are not loaded automatically. Start each one as a subagent, as described in `agents/orchestrator.md`.

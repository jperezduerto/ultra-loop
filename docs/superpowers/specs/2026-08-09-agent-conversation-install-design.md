# Agent Conversation Installation Design

## Purpose

Add a copy-paste request to the public README that lets a user ask either Codex or Claude Code to install Ultra Loop globally for both hosts.

## Chosen experience

Publish one universal prompt that delegates platform-specific details to the agent. The same prompt works from a Codex or Claude Code conversation and instructs the agent to use the repository's existing installer rather than improvising a separate installation method.

The prompt requires the agent to:

1. Confirm Git and Python 3.11 or newer are available.
2. Clone `https://github.com/jperezduerto/ultra-loop` into a temporary directory.
3. Read the repository installation instructions and inspect the installer before execution.
4. Run the platform-appropriate dry run first.
5. If validation succeeds, install the Claude command and skill plus the Codex skill into their default global locations.
6. Verify the installed artifacts and report their locations, any backups created, and the exact invocation for each host.
7. Stop and explain any validation, permission, dependency, or platform failure instead of bypassing it.

## Safety boundaries

- Do not pipe a remote script directly into a shell.
- Do not bypass installer validation or permission boundaries.
- Use a temporary checkout so the conversation does not depend on or alter an unrelated local repository.
- Treat the user's installation request as authorization for the documented global installation only; do not make unrelated configuration changes.
- Preserve existing installations through the installer's timestamped backup behavior.
- Remove only the temporary checkout created for this installation after verification succeeds.

## README placement

Add **Install directly from an agent conversation** before the platform-specific manual installation sections. The universal prompt is the primary path; the existing Windows and macOS/Linux instructions remain available for users who prefer to run commands themselves.

The README will state that the prompt installs both supported hosts and that the user may paste it into either Codex or Claude Code. It will also remind users to restart or open a new agent session if their host does not discover newly installed skills immediately.

## Validation

- The README contains one fenced plain-text universal prompt.
- The prompt names the canonical public repository and both supported hosts.
- It requires Python 3.11+, dry-run validation, installed-artifact verification, backup reporting, and fail-closed error handling.
- Existing package and skill-contract tests continue to pass.
- The public GitHub README renders the new section and prompt.
- No installer, skill protocol, or runtime behavior changes.

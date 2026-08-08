#!/usr/bin/env bash
set -euo pipefail

source_root=""
claude_dir="${HOME}/.claude"
codex_dir="${CODEX_HOME:-${HOME}/.codex}"
dry_run=false

usage() {
  printf '%s\n' "Usage: $0 --source-root PATH [--claude-dir PATH] [--codex-dir PATH] [--dry-run]"
}

while (($#)); do
  case "$1" in
    --source-root) source_root="$2"; shift 2 ;;
    --claude-dir) claude_dir="$2"; shift 2 ;;
    --codex-dir) codex_dir="$2"; shift 2 ;;
    --dry-run) dry_run=true; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
done

if [[ -z "$source_root" || ! -d "$source_root" ]]; then
  printf '%s\n' "--source-root must name an existing directory" >&2
  exit 2
fi
source_root="$(cd -- "$source_root" && pwd -P)"

absolute_path() {
  local value="$1"
  [[ -n "$value" ]] || { printf '%s\n' "destination path must not be empty" >&2; exit 2; }
  case "$value" in
    /*) printf '%s\n' "$value" ;;
    *) printf '%s/%s\n' "$(pwd -P)" "$value" ;;
  esac
}

assert_skill_layout() {
  local skill_path="$1"
  local required
  for required in SKILL.md agents/openai.yaml scripts/model_policy.py scripts/run_state.py; do
    [[ -f "$skill_path/$required" ]] || {
      printf 'Required skill file is missing: %s\n' "$skill_path/$required" >&2
      exit 1
    }
  done
}

skill_source="$source_root/skills/ultra-loop"
command_source="$source_root/commands/ultra-loop.md"
assert_skill_layout "$skill_source"
[[ -f "$command_source" ]] || { printf 'Required command shim is missing: %s\n' "$command_source" >&2; exit 1; }

claude_dir="$(absolute_path "$claude_dir")"
codex_dir="$(absolute_path "$codex_dir")"
claude_skill_parent="$claude_dir/skills"
codex_skill_parent="$codex_dir/skills"
claude_command_parent="$claude_dir/commands"
claude_destination="$claude_skill_parent/ultra-loop"
codex_destination="$codex_skill_parent/ultra-loop"
command_destination="$claude_command_parent/ultra-loop.md"

if [[ "$dry_run" == true ]]; then
  printf 'Dry run: would install %s to %s and %s\n' "$skill_source" "$claude_destination" "$codex_destination"
  printf 'Dry run: would copy %s to %s\n' "$command_source" "$command_destination"
  exit 0
fi

claude_stage=""
codex_stage=""
command_stage=""

safe_remove_stage_dir() {
  local stage="$1" parent="$2"
  [[ -n "$stage" && "$stage" == "$parent"/.ultra-loop.stage.* && -d "$stage" ]] || return 0
  rm -rf -- "$stage"
}

safe_remove_stage_file() {
  local stage="$1" parent="$2"
  [[ -n "$stage" && "$stage" == "$parent"/.ultra-loop.command.stage.* && -f "$stage" ]] || return 0
  rm -f -- "$stage"
}

cleanup() {
  safe_remove_stage_dir "$claude_stage" "$claude_skill_parent"
  safe_remove_stage_dir "$codex_stage" "$codex_skill_parent"
  safe_remove_stage_file "$command_stage" "$claude_command_parent"
}
trap cleanup EXIT

mkdir -p -- "$claude_skill_parent" "$codex_skill_parent" "$claude_command_parent"
claude_stage="$(mktemp -d "$claude_skill_parent/.ultra-loop.stage.XXXXXX")"
codex_stage="$(mktemp -d "$codex_skill_parent/.ultra-loop.stage.XXXXXX")"
command_stage="$(mktemp "$claude_command_parent/.ultra-loop.command.stage.XXXXXX")"
cp -R -- "$skill_source/." "$claude_stage/"
cp -R -- "$skill_source/." "$codex_stage/"
cp -- "$command_source" "$command_stage"
assert_skill_layout "$claude_stage"
assert_skill_layout "$codex_stage"
[[ -f "$command_stage" ]] || { printf 'Failed to stage command shim: %s\n' "$command_stage" >&2; exit 1; }

install_skill() {
  local stage="$1" destination="$2" stamp backup index=1
  if [[ -e "$destination" || -L "$destination" ]]; then
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    backup="$destination.backup-$stamp"
    while [[ -e "$backup" || -L "$backup" ]]; do
      backup="$destination.backup-$stamp-$index"
      ((index += 1))
    done
    mv -- "$destination" "$backup"
    printf 'Backed up existing skill to: %s\n' "$backup"
  fi
  mv -- "$stage" "$destination"
}

install_skill "$claude_stage" "$claude_destination"
claude_stage=""
install_skill "$codex_stage" "$codex_destination"
codex_stage=""
cp -- "$command_stage" "$command_destination"
safe_remove_stage_file "$command_stage" "$claude_command_parent"
command_stage=""

printf 'Installed Claude skill: %s\n' "$claude_destination"
printf 'Installed Claude command: %s\n' "$command_destination"
printf 'Installed Codex skill: %s\n' "$codex_destination"
printf '%s\n' 'Invoke with Claude: /ultra-loop'
printf '%s\n' 'Invoke with Codex: use the ultra-loop skill from $CODEX_HOME/skills.'

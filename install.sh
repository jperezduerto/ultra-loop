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

canonical_path() {
  local value="$1" candidate base part
  local -a tail=() normalized=()
  [[ -n "$value" ]] || { printf '%s\n' "destination path must not be empty" >&2; exit 2; }
  case "$value" in
    /*) candidate="$value" ;;
    *) candidate="$PWD/$value" ;;
  esac
  while [[ ! -e "$candidate" && ! -L "$candidate" ]]; do
    tail=("$(basename -- "$candidate")" "${tail[@]}")
    candidate="$(dirname -- "$candidate")"
  done
  if [[ ! -d "$candidate" ]]; then
    tail=("$(basename -- "$candidate")" "${tail[@]}")
    candidate="$(dirname -- "$candidate")"
  fi
  base="$(cd -P -- "$candidate" && pwd)"
  for part in "${tail[@]}"; do
    case "$part" in
      ''|.) ;;
      ..)
        if ((${#normalized[@]})); then
          unset "normalized[${#normalized[@]}-1]"
        else
          base="$(cd -P -- "$base/.." && pwd)"
        fi
        ;;
      *) normalized+=("$part") ;;
    esac
  done
  for part in "${normalized[@]}"; do
    base="$base/$part"
  done
  printf '%s\n' "$base"
}

if [[ -z "$source_root" || ! -d "$source_root" ]]; then
  printf '%s\n' "--source-root must name an existing directory" >&2
  exit 2
fi
source_root="$(canonical_path "$source_root")"

assert_skill_layout() {
  local skill_path="$1" required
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

claude_dir="$(canonical_path "$claude_dir")"
codex_dir="$(canonical_path "$codex_dir")"
claude_skill_parent="$claude_dir/skills"
codex_skill_parent="$codex_dir/skills"
claude_command_parent="$claude_dir/commands"
claude_destination="$claude_skill_parent/ultra-loop"
codex_destination="$codex_skill_parent/ultra-loop"
command_destination="$claude_command_parent/ultra-loop.md"

backup_path() {
  local destination="$1" stamp backup index=1
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  backup="$destination.backup-$stamp"
  while [[ -e "$backup" || -L "$backup" ]]; do
    backup="$destination.backup-$stamp-$index"
    ((index += 1))
  done
  printf '%s\n' "$backup"
}

if [[ "$dry_run" == true ]]; then
  printf 'Dry run: would install %s to %s and %s\n' "$skill_source" "$claude_destination" "$codex_destination"
  printf 'Dry run: would promote staged command to %s\n' "$command_destination"
  for destination in "$claude_destination" "$codex_destination" "$command_destination"; do
    if [[ -e "$destination" || -L "$destination" ]]; then
      printf 'Dry run: would back up %s to %s\n' "$destination" "$(backup_path "$destination")"
    fi
  done
  exit 0
fi

claude_stage=""
codex_stage=""
command_stage=""
declare -a promotion_destinations=() promotion_backups=() promotion_backup_created=() promotion_promoted=()

safe_remove_stage() {
  local stage="$1" parent="$2"
  case "$stage" in
    "$parent"/.ultra-loop.stage.*|"$parent"/.ultra-loop.command.stage.*)
      [[ -e "$stage" || -L "$stage" ]] && rm -rf -- "$stage"
      ;;
  esac
}

rollback_promotions() {
  local index destination backup
  for ((index=${#promotion_destinations[@]} - 1; index >= 0; index--)); do
    destination="${promotion_destinations[index]}"
    backup="${promotion_backups[index]}"
    if [[ "${promotion_promoted[index]}" == true && ( -e "$destination" || -L "$destination" ) ]]; then
      rm -rf -- "$destination"
    fi
    if [[ "${promotion_backup_created[index]}" == true && ! -e "$destination" && ! -L "$destination" && ( -e "$backup" || -L "$backup" ) ]]; then
      mv -- "$backup" "$destination"
    fi
  done
}

cleanup() {
  safe_remove_stage "$claude_stage" "$claude_skill_parent"
  safe_remove_stage "$codex_stage" "$codex_skill_parent"
  safe_remove_stage "$command_stage" "$claude_command_parent"
}

on_exit() {
  local status=$?
  trap - EXIT
  if ((status != 0)); then
    rollback_promotions
  fi
  cleanup
  exit "$status"
}
trap on_exit EXIT

new_stage_dir() {
  mktemp -d "$1/.ultra-loop.stage.XXXXXX"
}

new_stage_file() {
  mktemp "$1/.ultra-loop.command.stage.XXXXXX"
}

promote_stage() {
  local stage="$1" destination="$2" index backup=""
  index=${#promotion_destinations[@]}
  promotion_destinations[index]="$destination"
  promotion_backups[index]=""
  promotion_backup_created[index]=false
  promotion_promoted[index]=false
  if [[ -e "$destination" || -L "$destination" ]]; then
    backup="$(backup_path "$destination")"
    promotion_backups[index]="$backup"
    mv -- "$destination" "$backup"
    promotion_backup_created[index]=true
    printf 'Backed up existing item to: %s\n' "$backup"
  fi
  mv -- "$stage" "$destination"
  promotion_promoted[index]=true
}

mkdir -p -- "$claude_skill_parent" "$codex_skill_parent" "$claude_command_parent"
claude_stage="$(new_stage_dir "$claude_skill_parent")"
cp -R -- "$skill_source/." "$claude_stage/"
assert_skill_layout "$claude_stage"
codex_stage="$(new_stage_dir "$codex_skill_parent")"
cp -R -- "$skill_source/." "$codex_stage/"
assert_skill_layout "$codex_stage"
command_stage="$(new_stage_file "$claude_command_parent")"
cp -- "$command_source" "$command_stage"
[[ -f "$command_stage" ]] || { printf 'Failed to stage command shim: %s\n' "$command_stage" >&2; exit 1; }

promote_stage "$claude_stage" "$claude_destination"
claude_stage=""
promote_stage "$codex_stage" "$codex_destination"
codex_stage=""
promote_stage "$command_stage" "$command_destination"
command_stage=""

printf 'Installed Claude skill: %s\n' "$claude_destination"
printf 'Installed Claude command: %s\n' "$command_destination"
printf 'Installed Codex skill: %s\n' "$codex_destination"
printf '%s\n' 'Invoke with Claude: /ultra-loop'
printf '%s\n' 'Invoke with Codex: use the ultra-loop skill from $CODEX_HOME/skills.'

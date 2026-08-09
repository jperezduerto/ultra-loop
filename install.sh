#!/usr/bin/env bash
set -euo pipefail

source_root=""
claude_dir="${HOME}/.claude"
codex_dir="${CODEX_HOME:-${HOME}/.codex}"
hermes_dir=""
dry_run=false

usage() {
  printf '%s\n' "Usage: $0 --source-root PATH [--claude-dir PATH] [--codex-dir PATH] [--hermes-dir PATH] [--dry-run]"
}

while (($#)); do
  case "$1" in
    --source-root) (($# >= 2)) || { usage >&2; exit 2; }; source_root="$2"; shift 2 ;;
    --claude-dir) (($# >= 2)) || { usage >&2; exit 2; }; claude_dir="$2"; shift 2 ;;
    --codex-dir) (($# >= 2)) || { usage >&2; exit 2; }; codex_dir="$2"; shift 2 ;;
    --hermes-dir) (($# >= 2)) || { usage >&2; exit 2; }; hermes_dir="$2"; shift 2 ;;
    --dry-run) dry_run=true; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
done

script_dir="$(cd -P -- "$(dirname -- "$0")" && pwd)"
validator="$script_dir/tools/validate_package.py"
[[ -f "$validator" && ! -L "$validator" ]] || {
  printf 'Packaged validator is missing or unsafe: %s\n' "$validator" >&2
  exit 1
}
if command -v python3 >/dev/null 2>&1; then
  python_cmd="$(command -v python3)"
elif command -v python >/dev/null 2>&1; then
  python_cmd="$(command -v python)"
else
  printf '%s\n' 'Python 3.11 or newer is required to validate the Ultra Loop package safely.' >&2
  exit 1
fi
if ! "$python_cmd" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
  printf '%s\n' 'Python 3.11 or newer is required to validate the Ultra Loop package safely.' >&2
  exit 1
fi

run_validator() {
  "$python_cmd" -B "$validator" "$@"
}

lexical_path() {
  local value="$1"
  [[ -n "$value" ]] || { printf '%s\n' 'path must not be empty' >&2; return 2; }
  case "$value" in
    /*) printf '%s\n' "$value" ;;
    *) printf '%s\n' "$PWD/$value" ;;
  esac
}

safe_source_path() {
  run_validator safe-path "$(lexical_path "$1")" --directory --recursive
}

safe_target_path() {
  run_validator safe-path "$(lexical_path "$1")" --allow-missing
}

identity() {
  run_validator identity "$1"
}

package_digest() {
  local skill_path="$1" command_path="$2" output digest
  output="$(run_validator validate --skill-root "$skill_path" --command-shim "$command_path")" || return 1
  digest="${output##*Package is valid: }"
  [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || {
    printf '%s\n' 'Package validator did not return a canonical digest.' >&2
    return 1
  }
  printf '%s\n' "$digest"
}

assert_package_digest() {
  local skill_path="$1" command_path="$2" expected="$3" purpose="$4" actual
  actual="$(package_digest "$skill_path" "$command_path")" || return 1
  [[ "$actual" == "$expected" ]] || {
    printf 'Package digest changed for %s: expected %s, found %s\n' "$purpose" "$expected" "$actual" >&2
    return 1
  }
}

assert_identity() {
  local path="$1" expected="$2" purpose="$3" actual
  actual="$(identity "$path")" || return 1
  [[ "$actual" == "$expected" ]] || {
    printf 'Filesystem identity changed for %s: %s\n' "$purpose" "$path" >&2
    return 1
  }
}

paths_overlap() {
  local first="${1%/}" second="${2%/}"
  [[ "$first" == "$second" || "$first" == "$second/"* || "$second" == "$first/"* ]]
}

assert_disjoint_paths() {
  local source="$1"; shift
  local -a destinations=("$@")
  local left right
  for right in "${destinations[@]}"; do
    if paths_overlap "$source" "$right"; then
      printf 'Source and destination paths overlap: %s ; %s\n' "$source" "$right" >&2
      return 1
    fi
  done
  for ((left=0; left<${#destinations[@]}; left++)); do
    for ((right=left + 1; right<${#destinations[@]}; right++)); do
      if paths_overlap "${destinations[left]}" "${destinations[right]}"; then
        printf 'Promotion targets overlap: %s ; %s\n' "${destinations[left]}" "${destinations[right]}" >&2
        return 1
      fi
    done
  done
}

[[ -n "$source_root" ]] || {
  printf '%s\n' '--source-root must name an existing directory' >&2
  exit 2
}
source_root="$(safe_source_path "$source_root")"
source_identity="$(identity "$source_root")"
skill_source="$source_root/skills/ultra-loop"
command_source="$source_root/commands/ultra-loop.md"
source_digest="$(package_digest "$skill_source" "$command_source")"

claude_dir="$(safe_target_path "$claude_dir")"
codex_dir="$(safe_target_path "$codex_dir")"
claude_skill_parent="$claude_dir/skills"
codex_skill_parent="$codex_dir/skills"
claude_command_parent="$claude_dir/commands"
claude_destination="$claude_skill_parent/ultra-loop"
codex_destination="$codex_skill_parent/ultra-loop"
command_destination="$claude_command_parent/ultra-loop.md"
hermes_destination=""
if [[ -n "$hermes_dir" ]]; then
  hermes_dir="$(safe_target_path "$hermes_dir")"
  hermes_destination="$hermes_dir/skills/ultra-loop"
fi
destinations=("$claude_destination" "$codex_destination" "$command_destination")
if [[ -n "$hermes_destination" ]]; then
  destinations+=("$hermes_destination")
fi
assert_disjoint_paths "$source_root" "${destinations[@]}"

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
  printf '%s\n' 'Dry run: source package passed semantic validation.'
  printf 'Dry run: would install %s to %s and %s\n' "$skill_source" "$claude_destination" "$codex_destination"
  printf 'Dry run: would promote staged command to %s\n' "$command_destination"
  if [[ -n "$hermes_destination" ]]; then
    printf 'Dry run: would install %s to %s\n' "$skill_source" "$hermes_destination"
  fi
  for destination in "${destinations[@]}"; do
    if [[ -e "$destination" || -L "$destination" ]]; then
      printf 'Dry run: would back up %s to %s\n' "$destination" "$(backup_path "$destination")"
    fi
  done
  printf '%s\n' 'Invoke with Claude: /ultra-loop'
  printf '%s\n' 'Invoke with Codex: $ultra-loop <task>'
  if [[ -n "$hermes_destination" ]]; then
    printf '%s\n' 'Invoke with Hermes: ask for ultra-loop by name (explicit invocation)'
  fi
  exit 0
fi

declare -a created_parent_paths=() created_parent_ids=()
declare -a promotion_destinations=() promotion_backups=() promotion_backup_created=()
declare -a promotion_backup_ids=() promotion_promoted=() promotion_promoted_ids=()
claude_stage=""; claude_stage_id=""
codex_stage=""; codex_stage_id=""
command_stage=""; command_stage_id=""
hermes_stage=""; hermes_stage_id=""

ensure_directory() {
  local path="$1" probe="$1" parent directory
  local -a missing=()
  while [[ ! -e "$probe" && ! -L "$probe" ]]; do
    missing=("$probe" "${missing[@]}")
    parent="$(dirname -- "$probe")"
    [[ "$parent" != "$probe" ]] || { printf 'Cannot resolve destination parent: %s\n' "$path" >&2; return 1; }
    probe="$parent"
  done
  run_validator safe-path "$probe" --directory >/dev/null
  for directory in "${missing[@]}"; do
    mkdir -- "$directory"
    created_parent_paths+=("$directory")
    created_parent_ids+=("$(identity "$directory")")
  done
}

cleanup_created_parents() {
  local index current
  for ((index=${#created_parent_paths[@]} - 1; index>=0; index--)); do
    [[ -d "${created_parent_paths[index]}" && ! -L "${created_parent_paths[index]}" ]] || continue
    current="$(identity "${created_parent_paths[index]}" 2>/dev/null)" || continue
    if [[ "$current" == "${created_parent_ids[index]}" ]]; then
      rmdir -- "${created_parent_paths[index]}" 2>/dev/null || true
    fi
  done
}

safe_remove_stage() {
  local stage="$1" expected="$2" current
  [[ -n "$stage" && ( -e "$stage" || -L "$stage" ) ]] || return 0
  current="$(identity "$stage" 2>/dev/null)" || return 0
  if [[ "$current" == "$expected" ]]; then
    rm -rf -- "$stage"
  else
    printf 'Preserving stage whose identity changed: %s\n' "$stage" >&2
  fi
}

rollback_promotions() {
  local index destination backup current
  for ((index=${#promotion_destinations[@]} - 1; index>=0; index--)); do
    destination="${promotion_destinations[index]}"
    backup="${promotion_backups[index]}"
    if [[ "${promotion_promoted[index]}" == true && ( -e "$destination" || -L "$destination" ) ]]; then
      current="$(identity "$destination" 2>/dev/null)" || current=""
      if [[ "$current" == "${promotion_promoted_ids[index]}" ]]; then
        rm -rf -- "$destination"
      else
        printf 'Preserving concurrently replaced destination: %s\n' "$destination" >&2
      fi
    fi
    if [[ "${promotion_backup_created[index]}" == true && ! -e "$destination" && ! -L "$destination" && ( -e "$backup" || -L "$backup" ) ]]; then
      current="$(identity "$backup" 2>/dev/null)" || current=""
      if [[ "$current" == "${promotion_backup_ids[index]}" ]]; then
        mv -- "$backup" "$destination" || true
      else
        printf 'Preserving backup whose identity changed: %s\n' "$backup" >&2
      fi
    fi
  done
}

on_exit() {
  local status=$?
  trap - EXIT
  set +e
  if ((status != 0)); then rollback_promotions; fi
  safe_remove_stage "$claude_stage" "$claude_stage_id"
  safe_remove_stage "$codex_stage" "$codex_stage_id"
  safe_remove_stage "$command_stage" "$command_stage_id"
  safe_remove_stage "$hermes_stage" "$hermes_stage_id"
  if ((status != 0)); then cleanup_created_parents; fi
  exit "$status"
}
trap on_exit EXIT

promote_stage() {
  local stage="$1" stage_id="$2" destination="$3" parent="$4" parent_id="$5"
  local index backup="" destination_id
  assert_identity "$source_root" "$source_identity" 'source root'
  assert_identity "$parent" "$parent_id" 'destination parent'
  assert_identity "$stage" "$stage_id" 'staged item'
  index=${#promotion_destinations[@]}
  promotion_destinations[index]="$destination"
  promotion_backups[index]=""
  promotion_backup_created[index]=false
  promotion_backup_ids[index]=""
  promotion_promoted[index]=false
  promotion_promoted_ids[index]=""
  if [[ -e "$destination" || -L "$destination" ]]; then
    run_validator safe-path "$destination" >/dev/null
    destination_id="$(identity "$destination")"
    backup="$(backup_path "$destination")"
    promotion_backups[index]="$backup"
    assert_identity "$destination" "$destination_id" 'existing destination'
    mv -- "$destination" "$backup"
    promotion_backup_created[index]=true
    promotion_backup_ids[index]="$destination_id"
    printf 'Backed up existing item to: %s\n' "$backup"
  fi
  assert_identity "$source_root" "$source_identity" 'source root'
  assert_identity "$parent" "$parent_id" 'destination parent'
  assert_identity "$stage" "$stage_id" 'staged item'
  if [[ -e "$destination" || -L "$destination" ]]; then
    printf 'Destination appeared concurrently before promotion: %s\n' "$destination" >&2
    return 1
  fi
  mv -- "$stage" "$destination"
  promotion_promoted[index]=true
  promotion_promoted_ids[index]="$(identity "$destination")"
  assert_identity "$destination" "$stage_id" 'promoted item'
}

ensure_directory "$claude_skill_parent"
ensure_directory "$codex_skill_parent"
ensure_directory "$claude_command_parent"
claude_parent_id="$(identity "$claude_skill_parent")"
codex_parent_id="$(identity "$codex_skill_parent")"
command_parent_id="$(identity "$claude_command_parent")"
hermes_parent_id=""
if [[ -n "$hermes_destination" ]]; then
  ensure_directory "$hermes_dir/skills"
  hermes_parent_id="$(identity "$hermes_dir/skills")"
fi

claude_stage="$(mktemp -d "$claude_skill_parent/.ultra-loop.stage.XXXXXX")"
claude_stage_id="$(identity "$claude_stage")"
cp -R -- "$skill_source/." "$claude_stage/"
codex_stage="$(mktemp -d "$codex_skill_parent/.ultra-loop.stage.XXXXXX")"
codex_stage_id="$(identity "$codex_stage")"
cp -R -- "$skill_source/." "$codex_stage/"
command_stage="$(mktemp "$claude_command_parent/.ultra-loop.command.stage.XXXXXX")"
command_stage_id="$(identity "$command_stage")"
cp -- "$command_source" "$command_stage"
if [[ -n "$hermes_destination" ]]; then
  hermes_stage="$(mktemp -d "$hermes_dir/skills/.ultra-loop.stage.XXXXXX")"
  hermes_stage_id="$(identity "$hermes_stage")"
  cp -R -- "$skill_source/." "$hermes_stage/"
fi

claude_stage_digest="$(package_digest "$claude_stage" "$command_stage")"
codex_stage_digest="$(package_digest "$codex_stage" "$command_stage")"
if [[ "$claude_stage_digest" != "$source_digest" || "$codex_stage_digest" != "$source_digest" ]]; then
  printf '%s\n' 'A staged package digest does not match the validated source package.' >&2
  exit 1
fi
hermes_stage_digest=""
if [[ -n "$hermes_destination" ]]; then
  hermes_stage_digest="$(package_digest "$hermes_stage" "$command_stage")"
  if [[ "$hermes_stage_digest" != "$source_digest" ]]; then
    printf '%s\n' 'A staged package digest does not match the validated source package.' >&2
    exit 1
  fi
fi

assert_package_digest "$claude_stage" "$command_stage" "$claude_stage_digest" 'Claude staged package before promotion'
promote_stage "$claude_stage" "$claude_stage_id" "$claude_destination" "$claude_skill_parent" "$claude_parent_id"
assert_package_digest "$claude_destination" "$command_stage" "$claude_stage_digest" 'installed Claude skill after promotion'
claude_stage=""

assert_package_digest "$codex_stage" "$command_stage" "$codex_stage_digest" 'Codex staged package before promotion'
promote_stage "$codex_stage" "$codex_stage_id" "$codex_destination" "$codex_skill_parent" "$codex_parent_id"
assert_package_digest "$codex_destination" "$command_stage" "$codex_stage_digest" 'installed Codex skill after promotion'
codex_stage=""

if [[ -n "$hermes_destination" ]]; then
  assert_package_digest "$hermes_stage" "$command_stage" "$hermes_stage_digest" 'Hermes staged package before promotion'
  promote_stage "$hermes_stage" "$hermes_stage_id" "$hermes_destination" "$hermes_dir/skills" "$hermes_parent_id"
  assert_package_digest "$hermes_destination" "$command_stage" "$hermes_stage_digest" 'installed Hermes skill after promotion'
  hermes_stage=""
fi

assert_package_digest "$claude_destination" "$command_stage" "$claude_stage_digest" 'Claude package before command promotion'
assert_package_digest "$codex_destination" "$command_stage" "$codex_stage_digest" 'Codex package before command promotion'
if [[ -n "$hermes_destination" ]]; then
  assert_package_digest "$hermes_destination" "$command_stage" "$hermes_stage_digest" 'Hermes package before command promotion'
fi
promote_stage "$command_stage" "$command_stage_id" "$command_destination" "$claude_command_parent" "$command_parent_id"
assert_package_digest "$claude_destination" "$command_destination" "$claude_stage_digest" 'final installed Claude package'
assert_package_digest "$codex_destination" "$command_destination" "$codex_stage_digest" 'final installed Codex package'
if [[ -n "$hermes_destination" ]]; then
  assert_package_digest "$hermes_destination" "$command_destination" "$hermes_stage_digest" 'final installed Hermes package'
fi
command_stage=""

printf 'Installed Claude skill: %s\n' "$claude_destination"
printf 'Installed Claude command: %s\n' "$command_destination"
printf 'Installed Codex skill: %s\n' "$codex_destination"
if [[ -n "$hermes_destination" ]]; then
  printf 'Installed Hermes skill: %s\n' "$hermes_destination"
fi
printf '%s\n' 'Invoke with Claude: /ultra-loop'
printf '%s\n' 'Invoke with Codex: $ultra-loop <task>'
if [[ -n "$hermes_destination" ]]; then
  printf '%s\n' 'Invoke with Hermes: ask for ultra-loop by name (explicit invocation)'
fi

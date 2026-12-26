# shellcheck shell=bash
# Sourced by dev/new-automation.sh, which copies dev/automation-template/, and
# by dev/check-repo.sh, which looks for the same files in every Automation.

AUTOMATION_TEMPLATE=dev/automation-template
# Marks the text that whoever creates an Automation must replace.
# shellcheck disable=SC2034 # read by the scripts that source this file
AUTOMATION_TODO='TODO(template)'

# automation_part <template file> <name>: where the file goes in
# orca/automations/<name>/. The template's test is not named test-*.sh, because
# run-all.sh would run it there.
automation_part() {
  local part="${1#"$AUTOMATION_TEMPLATE"/}"
  part="${part//my-automation/$2}"
  part="${part//my_automation/${2//-/_}}"
  [[ "$part" != tests/test.sh ]] || part="tests/test-$2.sh"
  printf '%s\n' "$part"
}

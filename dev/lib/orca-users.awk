# Finds the tests that changes under orca/ need, for dev/select-tests.sh.
#
# Reads the changed paths under orca/, a blank line, then repo_files. Prints
# "<prefix><TAB><reason>" lines: run the entry points whose path starts with
# <prefix>. For an entry point several lines match, the first one's reason
# is the closest.
#
# orca/ is split into units (unit_of): one per module or package in orca/lib/,
# one per bot, one per plugin, and one for each shared tests/ folder. A unit
# uses another when one of its files has a name of that unit (add_names) as a
# word, in code, a path, or a shell call. Markdown, images, and comment lines
# do not count. A file that builds a module name at run time (COMPUTED) uses
# every unit. A change needs the tests of its unit and of every unit that uses
# it, directly or through others.
#
# When the users of a path cannot be found, such as those of a deleted module,
# every test under orca/ runs.
#
# Runs under gawk, mawk, busybox awk, and BSD awk.

function unit_of(path,    part, n) {
  n = split(path, part, "/")
  if (part[2] == "lib" && n == 3 && part[3] ~ /\.py$/) return "orca/lib/" stem(part[3])
  if (part[2] ~ /^(lib|automations|plugins)$/ && n > 3) return "orca/" part[2] "/" part[3]
  return ""
}

function stem(path) {
  sub(/.*\//, "", path)
  sub(/\.[^.]*$/, "", path)
  return path
}

function tests_of(unit) {
  return unit ~ /^orca\/lib\// ? "orca/lib/" : unit "/"
}

# add_names <path> <unit>: the names other units call <unit> by.
function add_names(path, unit) {
  if (unit == "orca/automations/tests") return
  if (unit != "orca/lib/tests") add_name(substr(unit, match(unit, /[^\/]*$/)), unit)
  else if (path ~ /\.py$/) add_name(stem(path), unit)
}

function add_name(name, unit) {
  if ((name, unit) in named) return
  named[name, unit] = 1
  name_text[++names] = name
  name_unit[names] = unit
}

function has_word(text, name,    at) {
  text = " " text " "
  while ((at = index(text, name)) > 0) {
    if (at > 1 && substr(text, at - 1, 1) !~ /[A-Za-z0-9_]/ && substr(text, at + length(name), 1) !~ /[A-Za-z0-9_]/) return 1
    text = substr(text, at + 1)
  }
  return 0
}

# scan <path>: records the units the file uses.
function scan(path,    unit, text, got, i) {
  unit = unit_of(path)
  while ((got = (getline text < path)) > 0) {
    text = "\n" text
    gsub(/\n[ \t]*(#|\/\/)[^\n]*/, "", text)
    if (!(unit in computes) && text ~ COMPUTED) computes[unit] = path
    for (i = 1; i <= names; i++) {
      if (name_unit[i] == unit || (unit, name_unit[i]) in uses) continue
      if (has_word(text, name_text[i])) uses[unit, name_unit[i]] = path " names " name_text[i]
    }
  }
  if (got < 0) {
    print "orca-users: cannot read " path > "/dev/stderr"
    exit 1
  }
  close(path)
}

# reach <unit> <reason>: selects the unit's tests, once.
function reach(unit, reason) {
  if (unit in reason_of) return
  reason_of[unit] = reason
  queue[++queued] = unit
  print tests_of(unit) "\t" reason
}

BEGIN {
  COMPUTED = "importlib|__import__|runpy|pkgutil" \
    "|([}\"'$*]|%s|[$][A-Za-z_][A-Za-z0-9_]*)[.]py([^A-Za-z0-9_]|$)" \
    "|lib/[\"']?[${*]"
}

!listing && $0 == "" { listing = 1; next }
!listing { changed[++changes] = $0; next }
/^orca\// {
  files[++file_count] = $0
  exists[$0] = 1
  unit = unit_of($0)
  if (unit == "") next
  if (!(unit in known)) {
    known[unit] = 1
    units[++unit_count] = unit
  }
  add_names($0, unit)
}

END {
  # No file holds this byte, so getline reads a whole file at once.
  RS = "\001"
  for (i = 1; i <= file_count; i++) {
    if (unit_of(files[i]) != "" && files[i] !~ /\.(md|png|webp|jpe?g|gif|svg|ico)$/) scan(files[i])
  }

  for (i = 1; i <= changes; i++) {
    path = changed[i]
    unit = unit_of(path)
    reason = ((path in exists) ? "changed " : "deleted ") path
    # These check that the orca/ files a skill and the auto-merge gate name exist.
    if (!(path in exists)) {
      print "plugins/mstack/tests/test-add-formal-verification-oracle.sh\t" reason
      print "dev/test-auto-merge.sh\t" reason
    }
    # No test reads these.
    if (path ~ /^orca\/README(\.ja)?\.md$/) continue
    if (!(unit in known) || (path ~ /^orca\/lib\// && !(path in exists))) {
      unknown[++unknowns] = "cannot tell what uses it; " reason
      continue
    }
    reach(unit, reason)
    # These list orca/automations/ and check every bot they find.
    if (unit ~ /^orca\/automations\// && unit != "orca/automations/tests") {
      print "orca/automations/tests/\t" reason
      print "orca/lib/tests/\t" reason
    }
  }
  for (i = 1; i <= queued; i++) {
    for (j = 1; j <= unit_count; j++) {
      if ((units[j], queue[i]) in uses) reach(units[j], uses[units[j], queue[i]] "; " reason_of[queue[i]])
      else if (units[j] in computes) reach(units[j], computes[units[j]] " computes a module name; " reason_of[queue[i]])
    }
  }
  for (i = 1; i <= unknowns; i++) print "orca/\t" unknown[i]
}

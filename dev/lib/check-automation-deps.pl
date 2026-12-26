#!/usr/bin/perl
# AGENTS.md rules 15 and 16 for dev/check-repo.sh: orca/lib and orca/plugins
# depend on no automation, and no automation depends on another one.
#
#   perl dev/lib/check-automation-deps.pl <file>...
#
# It finds another automation's folder name as a whole string or a part of a
# path, an import of a module only other automations have (a bot's scripts/ is
# on sys.path when it loads orca/lib, so that works without a path), and a path
# into orca/automations/ that computes the folder.
#
# Both have one way in: listing "automations/*/settings.py". That names no
# automation, so shared code treats all of them alike and a new one needs no
# edit there, and settings.py is the file an automation writes for it to read.
#
# It skips on purpose:
# - tests/: they do not ship to a bot, and some run two automations together.
# - YAML, and a state file whose path the config names: the owner connects the
#   two bots there, and neither runs the other's code.
# - comment lines, docstrings, and Markdown other than SKILL.md and prompt.md,
#   which only mention an automation.
# - the folder install.sh passes to orca/lib/install.py: it is the automation's
#   own.
#
# It misses, because it reads one line at a time and runs nothing:
# - a folder name put together from parts, or found by listing "../..".
# - a computed path whose join() call is split over lines.
# - what orca/lib opens beside a settings.py it found.
# - an import that does not start its line, as in "if x: import harvest".
# - a folder name that starts or ends a path without a quote, as in
#   "cd ../harvest && ls".
#
# Prints one problem per line and exits 0; check-repo.sh counts the lines.
use strict;
use warnings;

my (%automations, %lib_modules, %module_owners);
for (@ARGV) {
  next if m{/tests/};
  $automations{$1} = 1 if m{^orca/automations/([^/]+)/};
  $lib_modules{$1} = 1 if m{^orca/lib/([^/]+?)(\.py|/.*\.py)$};
  $module_owners{$2}{$1} = 1 if m{^orca/automations/([^/]+)/scripts/([^/]+?)(\.py|/.*\.py)$};
}

# imported($line): the top-level modules a Python line imports.
sub imported {
  my ($line) = @_;
  return $1 if $line =~ /\b(?:import_module|__import__)\(\s*["'](\w+)/;
  return $1 if $line =~ /^\s*from\s+(\w+)[\w.]*\s+import\b/;
  return unless $line =~ /^\s*import\s+([^#;]+)/;
  return map { /^\s*(\w+)/ ? $1 : () } split /,/, $1;
}

# computed_path($line, $own): whether the line opens a path into
# orca/automations/, other than to $own. config/automations/ is a folder of
# the bot home.
sub computed_path {
  my ($line, $own) = @_;
  $line =~ s{\bautomations(["']?[,/]\s*["']?)\*\1settings\.py\b}{} if $own eq '';
  return 1 if grep { $_ ne $own } $line =~ m{(?<![\w-])(?<!config/)automations/([^\s"'`<][\w-]*)}g;
  while ($line =~ m{(["'])([^"'\s]*/)?automations\1}g) {
    my $before = substr $line, 0, $-[0];
    next if ($2 // '') =~ m{(^|/)config/$};
    next if $before =~ m{(["'])config\1\s*[,/]\s*$};
    return 1 if $before =~ m{/\s*$};
    # Without its closed parentheses, what is left shows the call still open.
    1 while $before =~ s/\([^()]*\)//;
    return 1 if $before =~ /\bjoin(path)?\([^()]*$/;
  }
  return 0;
}

for my $f (@ARGV) {
  next if $f =~ m{/tests/|\.test\.[jt]s$|\.ya?ml$} || ($f =~ /\.md$/ && $f !~ m{/(SKILL|prompt)\.md$});
  my $own = $f =~ m{^orca/automations/([^/]+)/} ? $1 : '';
  next unless $own || $f =~ m{^orca/(lib|plugins)/};
  open my $fh, '<:raw', $f or die "check-automation-deps: cannot read $f: $!\n";
  my $text = do { local $/; <$fh> } // '';
  close $fh;
  next if index($text, "\0") >= 0;
  my $python = $f =~ /\.py$/;
  if ($python) {
    # Comments match first, so that quotes in one do not open a string.
    $text =~ s{^[ \t]*\#[^\n]*|(^[ \t]*)?[rbuf]*("""|''').*?\2}{
      my $all = $&;
      defined $1 ? "\n" x ($all =~ tr/\n//) : $all;
    }gemsi;
  }
  my %names = map { my $re = s/[-_]/[-_]/gr; $_ => qr{["'/]$re(?:/|\.[a-z]|["'](?![A-Za-z]))} }
    grep { $_ ne $own } keys %automations;

  my ($n, %lines) = (0);    # automation, or '*' for one the line does not name => its lines
  for my $line (split /\n/, $text) {
    $n++;
    next if $line =~ m{^\s*(#|//)};
    my %targets = map { $_ => 1 } grep { $line =~ $names{$_} } keys %names;
    for my $module ($python ? imported($line) : ()) {
      my $owners = $module_owners{$module};
      next if !$owners || $owners->{$own} || $lib_modules{$module};
      $targets{keys %$owners == 1 ? (keys %$owners)[0] : '*'} = 1;
    }
    $targets{'*'} = 1 if computed_path($line, $own);
    delete $targets{'*'} if keys %targets > 1;
    push @{ $lines{$_} }, $n for keys %targets;
  }

  my $fix = $f =~ m{^orca/lib/}
    ? 'orca/lib must not read an automation: take what it needs as an argument from the automation, or move the shared code into orca/lib/ (AGENTS.md rule 15). What Bot Config shows of an automation belongs in its settings.py (AGENTS.md rule 16)'
    : $f =~ m{^orca/plugins/}
    ? 'A plugin must not know an automation: put the setting, its choices, and its text in the settings.py of the automation (AGENTS.md rule 16)'
    : "An automation must not read another one: move the code both need into orca/lib/, or hand the data over in a state file whose path the config names, as moody-blues reads crazy-diamond's outlook.json through crazy_diamond_outlook (AGENTS.md rule 15)";
  for my $target (sort keys %lines) {
    my $on = $target eq '*' ? 'an automation it does not name' : $target;
    print "$f:" . join(',', @{ $lines{$target} }) . " depends on $on. $fix.\n";
  }
}

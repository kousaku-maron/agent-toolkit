#!/usr/bin/perl
# AGENTS.md rule 9 for dev/check-repo.sh: README.md and README.ja.md, and
# CONTRIBUTING.md and CONTRIBUTING.ja.md, come in pairs, and Japanese text
# (hiragana, katakana, kanji) stays in *.ja.md files, tests, a SKILL.md
# frontmatter description line, and the paths that dev/japanese-allowlist.txt
# names with a reason.
#
#   perl dev/lib/check-language.pl <allowlist> <file>...
#
# Prints one problem per line and exits 0; check-repo.sh counts the lines.
# Perl ships with macOS and Linux and, unlike BSD grep, matches Unicode code points.
use strict;
use warnings;
use Encode qw(decode FB_DEFAULT);

binmode STDOUT, ':encoding(UTF-8)';
my $RULE = '(AGENTS.md rule 9)';
# Code point blocks, not \p{Han}: script properties change with the Unicode
# version perl ships (macOS perl 5.34 counts U+00B7 as Han; 5.40 does not).
# Hiragana, Katakana and its extensions, half-width katakana, and the CJK
# ideographs with their extensions and compatibility forms.
my $JA = qr/[\x{3041}-\x{30FF}\x{31F0}-\x{31FF}\x{FF66}-\x{FF9F}\x{3005}\x{3400}-\x{4DBF}\x{4E00}-\x{9FFF}\x{F900}-\x{FAFF}\x{20000}-\x{3134F}]/;
my $EXEMPT = qr{\.ja\.md$|(^|/)(test|tests|fixtures)/|(^|/)dev/test-[^/]*$};

my ($allowlist, @files) = @ARGV;
my %tracked = map { $_ => 1 } @files;

for my $f (@files) {
  next unless $f =~ m{^(.*/)?(README|CONTRIBUTING)(\.ja)?\.md$};
  my $want = ($1 // '') . $2 . ($3 ? '.md' : '.ja.md');
  next if $tracked{$want};
  print "$want is missing. Every README.md and CONTRIBUTING.md needs a Japanese .ja.md beside it, and every such .ja.md an English .md $RULE.\n";
}

# Each entry: <glob> | <reason> [| <text>]. With <text>, only that text may
# be Japanese, and only on lines that hold it; without it, the whole file.
my @entries;
open my $al, '<:encoding(UTF-8)', $allowlist or die "check-language: cannot read $allowlist: $!\n";
while (my $line = <$al>) {
  chomp $line;
  next if $line =~ /^\s*(#|$)/;
  my ($glob, $reason, $text) = map { s/^\s+|\s+$//gr } split /\s\|\s/, $line, 3;
  if (!defined $reason || $reason eq '') {
    print "$allowlist:$. has no reason. Write each entry as '<glob> | <reason>' or '<glob> | <reason> | <text>' $RULE.\n";
    next;
  }
  my $re = join '', map { $_ eq '*' ? '.*' : $_ eq '?' ? '[^/]' : quotemeta } split /(\*|\?)/, $glob;
  push @entries, { line => $., glob => $glob, re => qr/^$re$/, text => $text, used => 0 };
}
close $al;

for my $f (@files) {
  next if $f =~ $EXEMPT || $f eq $allowlist;
  open my $fh, '<:raw', $f or next;
  my $data = do { local $/; <$fh> };
  close $fh;
  next if index($data, "\0") >= 0;
  my $content = decode('UTF-8', $data, FB_DEFAULT);
  next unless $content =~ $JA;
  my @mine = grep { $f =~ $_->{re} } @entries;
  my ($whole) = grep { !defined $_->{text} } @mine;
  if ($whole) { $whole->{used} = 1; next; }
  my $skill = $f =~ m{(^|/)SKILL\.md$};
  my $front = 0;
  my $n = 0;
  for my $line (split /\r?\n/, $content) {
    $n++;
    if ($skill && $line eq '---' && ($n == 1 || $front)) { $front = $n == 1; next; }
    next if $front && $line =~ /^description:/;
    for my $e (@mine) {
      next if index($line, $e->{text}) < 0;
      $e->{used} = 1;
      $line =~ s/\Q$e->{text}\E//g;
    }
    next unless $line =~ $JA;
    print "$f:$n has Japanese text. Write it in English or move it to a .ja.md file; a SKILL.md may keep Japanese only on its frontmatter description: line. If it must stay Japanese, add '<path> | <why>' to $allowlist $RULE.\n";
  }
}

for my $e (@entries) {
  next if $e->{used};
  print "$allowlist:$e->{line} allows $e->{glob}, which holds no Japanese text it covers. Delete the entry so the allowlist stays minimal $RULE.\n";
}

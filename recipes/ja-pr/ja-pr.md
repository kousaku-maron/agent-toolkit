---
extends: opening-a-pr
when: Opening, editing or commenting on a pull request in a repository whose team writes pull requests in Japanese.
---

- **Replace** "Title: `type(scope): subject`, naming a real symbol when one carries the change." with: タイトルは、変更が何をするかを言う日本語の一文にする。`feat(scope):` や `fix:` のような conventional commits の英語の接頭辞は付けない。変更の中心になる実在のシンボルがあれば、その名前を入れる。例: `プランの決済画面を開始できるようにする`。
- **Replace** "Body: a one-minute briefing under 40 lines with these `##` headings in order, dropping empty ones:" with: 本文は 40 行以内、1 分で読める説明にする。見出しは次の英語の `##` 見出しをこの順に、訳さずそのまま使い、空になる見出しは省く。各見出しの下の文は日本語で書く:
- **After** "Opening a PR does not start a babysit." PR へのコメントとレビューへの返信も日本語で書く。PreToolUse hook の `ja-pr-gate.sh` が登録されている環境では、hook が英語のタイトルや本文、コメントを止める。止められたら、メッセージのとおりに日本語で書き直す。

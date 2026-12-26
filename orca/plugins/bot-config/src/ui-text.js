export const UI = {
  title: 'Bot 設定',
  noHostAvailable: '接続できるサーバーが見つかりません。',
  localHostLabel: 'local',
  reload: '再読み込み',
  loadingSnapshot: '読み込み中',
  saving: '保存中',
  deleting: '削除中',

  conflictTitle: '競合',
  conflictError: '外部で変更されました。再読み込みしてください',
  validationErrorTitle: '検証エラー',
  connectionErrorTitle: '接続エラー',
  fileErrorTitle: 'ファイルエラー',
  saveSuccess: (path, action) => {
    if (action === 'delete') return `削除しました: ${path}`
    if (action === 'noop') return `変更なし: ${path}`
    return `保存しました: ${path}`
  },
  emptySnapshot: 'Bot 設定が見つかりません。',
  emptyBots: 'Bot が見つかりません。',
  dismiss: '閉じる',

  botSelectLabel: '対象 Bot',
  botSelectPlaceholder: 'Bot を選択',

  serverSectionTitle: 'サーバー',
  botSectionTitle: 'Bot',
  automationsSectionTitle: 'Automations',
  automationNoModelConfig: 'モデル設定なし',
  automationNoConfig: '設定なし',
  automationDefaultLabel: '既定',
  automationWorkerModelsLabel: 'Worker モデル',

  settingToggleLabel: (label) => `${label} の切り替え`,
  settingAddItemLabel: (label) => `${label} に項目を追加`,
  settingRemoveItemLabel: (label, item) => `${label} から ${item} を削除`,
  settingAddMapEntryLabel: (label) => `${label} にアカウントを追加`,
  settingAddMapEntryTitle: (label) => `${label} を追加`,
  settingRemoveMapEntryLabel: (label, key) => `${label} から ${key} を削除`,
  settingEditMapEntryLabel: (label, key) => `${label} の ${key} を編集`,
  settingMapKeyLabel: 'アカウント',
  settingMapKeyPlaceholder: 'alice / review-bot[bot]',
  settingMapKeyHint: '小文字化され、末尾の [bot] は自動で除かれます。',
  settingMapValueLabel: '上限回数',
  settingMapValuePlaceholder: '1 以上の整数',
  settingDefaultHint: '既定',
  settingEmptyValue: '未設定',
  settingEmptyList: 'なし',
  settingValuePlaceholder: '値を入力...',
  settingListItemPlaceholder: '追加する値を入力...',
  settingAddItemButton: '追加',
  settingNotAllowedBadge: '選べない値',
  settingNotAllowedNotice: (value) =>
    `いま保存されている値は「${value}」です。この値はここでは選べません。下から選び直してください。`,
  settingSkillNameLabel: 'スキル名',
  settingRequiredError: '値を入力してください。',
  settingDuplicateError: 'すでに登録されています。',
  settingInvalidNumberError: '整数を入力してください。',
  settingMinNumberError: (min) => `${min} 以上の整数を入力してください。`,
  settingPatternError: (pattern) => `形式が一致しません (${pattern})`,

  settingEnumLabel: (value) => {
    if (value.startsWith('skill:')) {
      return `スキル実行 (skill:${value.slice('skill:'.length) || '<name>'})`
    }
    const labels = {
      auto: '自動 (auto)',
      ask: '確認 (ask)',
      notify: '通知 (notify)',
      ignore: '無視 (ignore)',
      fix: '修正 (fix)',
      triage_fix: '仕分けて修正 (triage_fix)',
      github: 'GitHub',
      tracker: 'Tracker',
    }
    return Object.prototype.hasOwnProperty.call(labels, value) ? labels[value] : value
  },

  settingOptionDescription: (automationName, key, value) => {
    const standardJobs = {
      'crazy-diamond': {
        'actions.conflict': 'ベースブランチを取り込んで、コンフリクトを解消する',
        'actions.ci_failed': '失敗したログを読んで、原因を直す',
        'actions.comment': '指摘を仕分けて、直すか返信する',
        'actions.verifier': '指摘ごとに、直す・見送る・オーナーに聞くを決めて対応する',
      },
    }
    const standardJob = standardJobs[automationName]?.[key]
    if (!standardJob) return null
    const shared = {
      notify: 'worker は動かさず、Needs you で知らせる',
      ignore: '記録だけして、何もしない',
      'skill:': '指定したプロジェクトのスキルで対応する',
    }
    return shared[value] ?? standardJob
  },

  settingFieldLabel: (automationName, key) => {
    const shared = {
      state_dir: '状態ディレクトリ',
      max_parallel_workers: '最大並列 Worker',
      repositories: '対象リポジトリ',
      repository: '対象リポジトリ',
      'exclude.drafts': 'Draft PR を除外',
      'exclude.labels': '除外ラベル',
      'exclude.branches': '除外ブランチ',
      publish_pr_artifact: 'PR Artifact を公開',
    }
    const perAutomation = {
      harvest: {
        'fix_status.github_moved': 'ステータス修正: GitHub 移動',
        'fix_status.owner_changed': 'ステータス修正: 本人変更',
        'fix_status.other_changed': 'ステータス修正: 他者変更',
        'actions.ticket_missing': '通知: チケット未作成',
        'actions.merged_without_ticket': '通知: チケットなしでマージ',
        'actions.issue_missing': '通知: Issue 未作成',
        'actions.ticket_gone': '通知: チケット消失',
        'actions.status_mismatch': '通知: ステータス不一致',
        'actions.all_prs_closed': '通知: 全 PR クローズ',
        'actions.issue_left_open': '通知: Issue 未クローズ',
        'actions.pr_link_missing': '通知: PR リンク未記載',
        'actions.link_ai_unconfirmed': '通知: AI リンク未確認',
        'actions.link_conflict': '通知: リンク競合',
        follow_parent_pr: '親 PR に追従',
        'tracker.append_links': '本文にリンクを追記',
        'masters.existence': '存在の正本',
        landed_bases: '反映先ブランチ',
        untracked_statuses: '対象外ステータス',
        ask_from: '確認開始日',
        'tracker.scope.view_url': 'Notion View URL',
        'tracker.url_properties': 'URL プロパティ',
      },
      'crazy-diamond': {
        'actions.conflict': '対応: コンフリクト',
        'actions.ci_failed': '対応: CI 失敗',
        'actions.comment': '対応: コメント',
        'actions.verifier': '対応: 検証指摘',
        comment_authors: '対象コメント投稿者',
        'round_limits.conflict': 'ラウンド上限: コンフリクト',
        'round_limits.ci_failed': 'ラウンド上限: CI 失敗',
        'round_limits.comment.machine': 'ラウンド上限: コメント (Bot)',
        'round_limits.comment.human': 'ラウンド上限: コメント (人間)',
        'round_limits.verifier': 'ラウンド上限: 検証指摘',
        'round_limits.total': 'ラウンド上限: 合計',
        'round_limits.comment.overrides': 'ラウンド上限: コメント (アカウント別)',
        verifier_artifacts_dir: '検証結果の読み込み元',
      },
      aerosmith: {
        'merge.draft': '統合: Draft PR',
        'merge.review': '統合: レビュー中 PR',
        'merge.approved': '統合: 承認済み PR',
        post_fix_comments: '既存 PR に修正箇所をコメント',
        'jev.enabled': 'Jev ラベル判定',
        'jev.timeout_seconds': 'Jev タイムアウト (秒)',
        'jev.api_key_file': 'Jev API キーファイル',
        'notion.exclude_statuses': '除外ステータス',
        'notion.url_properties': 'URL プロパティ',
        'notion.data_source_id': 'Notion Data Source ID',
        'notion.assignee_user_id': '担当者 User ID',
        adapter: 'カスタムアダプタ',
      },
      'hierophant-green': {
        reply_to_owner: 'デフォルト: 自分の投稿にも反応',
        ignore_users: '無視するユーザー ID',
        max_active: '最大アクティブスレッド',
        'poll.quiet_after': '静穏判定までの時間',
        'poll.quiet_every': '静穏時の確認間隔',
        'slack.codex.home': 'Codex Home',
      },
      'moody-blues': {
        'checks.interrogate': '検証: interrogate',
        'checks.blast_radius': '検証: blast-radius',
        'checks.thermos': '検証: thermos',
        require_ci_green: 'CI 成功後に検証',
        path_globs: '対象パス',
        artifacts_dir: '検証結果の保存先',
        crazy_diamond_outlook: 'crazy-diamond の状態の読み込み元',
      },
    }
    const table = perAutomation[automationName]
    if (table && Object.prototype.hasOwnProperty.call(table, key)) {
      return table[key]
    }
    if (Object.prototype.hasOwnProperty.call(shared, key)) {
      return shared[key]
    }
    return key
  },

  settingFieldHint: (automationName, key) =>
    automationName === 'hierophant-green' && key === 'reply_to_owner'
      ? '/emerald-splash でスレッドごとに変えられます。指定があればそちらが優先されます。'
      : null,

  workerRowLabel: (agentLabel) => `${agentLabel} の Worker`,
  addServerSetting: 'サーバー設定を追加',
  addBotSetting: 'Bot 設定を追加',
  addAutomationSetting: (name) => `${name} の設定を追加`,
  removeRowLabel: (label) => `${label} を削除`,

  modalTitleAddServer: 'サーバー設定を追加',
  modalTitleAddBot: 'Bot 設定を追加',
  modalTitleAddAutomation: (name) => `${name} の設定を追加`,
  modalAgentLabel: 'Agent',
  modalScopeLabel: '対象',
  modalScopeDefault: '既定 (default)',
  modalSearchPlaceholder: 'モデルを検索...',
  modalSearchLabel: 'モデルを検索',
  modalNoMatches: '一致するモデルがありません。',
  modalEffortLabel: 'Effort',
  modalFallbackSectionLabel: 'フォールバック',
  modalCloseLabel: 'モーダルを閉じる',

  effortUnset: '指定なし',
  fallbackModelSelectLabel: (rank) => `フォールバック ${rank}`,
  addFallbackPlaceholder: '+ フォールバックを追加',
  addFallbackLabel: 'フォールバックを追加',
  removeFallbackLabel: (rank) => `フォールバック ${rank} を削除`,
  moveFallbackUpLabel: (rank) => `フォールバック ${rank} を上へ移動`,
  moveFallbackDownLabel: (rank) => `フォールバック ${rank} を下へ移動`,
  minRemainingPercentLabel: '切り替え残量',
  minRemainingPercentHint:
    '週と 5 時間の利用枠のうち、少ないほうの残りがこの % を下回ると、次の候補に切り替えます。',
  minRemainingPercentDefaultOption: (percent) => `${percent}%（既定）`,
  minRemainingPercentOption: (percent) => `${percent}%`,

  currentValueOption: (value) => `(現在値: ${value})`,
  defaultModelBadge: '既定',
  defaultModelSuffix: ' (既定)',
  unknownValueBadge: 'カタログ外',
  catalogUnavailable: (agent, error) => `${agent} のモデル一覧を取得できませんでした: ${error}`,
  noModelSet: '未設定',
  noModelSelected: 'モデルを選択してください。',

  saveButton: '保存',
  cancelButton: 'キャンセル',
}

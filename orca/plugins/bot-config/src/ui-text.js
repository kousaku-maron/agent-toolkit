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
  automationDefaultLabel: '既定',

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

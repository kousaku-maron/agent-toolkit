"""What Bot Config shows and edits of aerosmith's config (orca/lib/automation_settings.py)."""
from automation_settings import AutomationSettingsSpec, SettingFieldSpec, WorkerModelsSpec, reader
import aerosmith

MERGE_LABELS = {
    "draft": "統合: Draft PR",
    "review": "統合: レビュー中 PR",
    "approved": "統合: 承認済み PR",
}

SETTINGS = AutomationSettingsSpec(
    fields=(
        SettingFieldSpec(
            key="repository",
            label="対象リポジトリ",
            group="general",
            field_type="string",
            default="",
            required=True,
        ),
        *(
            SettingFieldSpec(
                key=f"merge.{state}",
                label=MERGE_LABELS[state],
                group="merge",
                field_type="enum",
                default=aerosmith.DEFAULT_MERGE[state],
                options=(aerosmith.AUTO, aerosmith.ASK),
                option_labels={aerosmith.AUTO: "自動 (auto)", aerosmith.ASK: "確認 (ask)"},
            )
            for state in aerosmith.MERGE_STATES
        ),
        SettingFieldSpec(
            key="jev.enabled",
            label="Jev ラベル判定",
            group="jev",
            field_type="bool",
            default=False,
            quote_bool=False,
        ),
        SettingFieldSpec(
            key="jev.timeout_seconds",
            label="Jev タイムアウト (秒)",
            group="jev",
            field_type="number",
            default=aerosmith.JEV_TIMEOUT_SECONDS,
            min_value=1,
        ),
        SettingFieldSpec(
            key="jev.api_key_file",
            label="Jev API キーファイル",
            group="jev",
            field_type="string",
            default=aerosmith.JEV_KEY_FILE,
        ),
        SettingFieldSpec(
            key="max_parallel_workers",
            label="最大並列 Worker",
            group="general",
            field_type="number",
            default=aerosmith.DEFAULT_MAX_PARALLEL_WORKERS,
            min_value=1,
        ),
        SettingFieldSpec(
            key="post_fix_comments",
            label="既存 PR に修正箇所をコメント",
            group="general",
            field_type="bool",
            default=False,
            quote_bool=False,
        ),
        SettingFieldSpec(
            key="notion.exclude_statuses",
            label="除外ステータス",
            group="notion",
            field_type="string_list",
            default=(),
            quote_string=False,
        ),
        SettingFieldSpec(
            key="notion.url_properties",
            label="URL プロパティ",
            group="notion",
            field_type="string_list",
            default=(),
        ),
        SettingFieldSpec(
            key="notion.data_source_id",
            label="Notion Data Source ID",
            group="notion",
            field_type="string",
            default="",
            required=True,
        ),
        SettingFieldSpec(
            key="notion.assignee_user_id",
            label="担当者 User ID",
            group="notion",
            field_type="string",
            default="",
            required=True,
        ),
        SettingFieldSpec(key="adapter", label="カスタムアダプタ", group="general", field_type="string", default=""),
        SettingFieldSpec(
            key="state_dir",
            label="状態ディレクトリ",
            group="general",
            field_type="string",
            default=aerosmith.DEFAULT_STATE_DIR,
        ),
    ),
    read_config=reader(aerosmith.parse_config, aerosmith.ConfigError),
    worker_models=WorkerModelsSpec(aerosmith.parse_worker_models),
)

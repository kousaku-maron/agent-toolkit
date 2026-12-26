"""What Bot Config shows and edits of harvest's config (orca/lib/automation_settings.py)."""
from automation_settings import AutomationSettingsSpec, SettingFieldSpec, reader
import harvest

FIX_LABELS = {harvest.AUTO: "自動 (auto)", harvest.ASK: "確認 (ask)"}
CAUSE_LABELS = {
    harvest.GITHUB_MOVED: "ステータス修正: GitHub 移動",
    harvest.OWNER_CHANGED: "ステータス修正: 本人変更",
    harvest.OTHER_CHANGED: "ステータス修正: 他者変更",
}
ACTION_LABELS = {harvest.NOTIFY: "通知 (notify)", harvest.IGNORE: "無視 (ignore)"}
KIND_LABELS = {
    "ticket_missing": "通知: チケット未作成",
    "merged_without_ticket": "通知: チケットなしでマージ",
    "issue_missing": "通知: Issue 未作成",
    "ticket_gone": "通知: チケット消失",
    "status_mismatch": "通知: ステータス不一致",
    "all_prs_closed": "通知: 全 PR クローズ",
    "issue_left_open": "通知: Issue 未クローズ",
    "pr_link_missing": "通知: PR リンク未記載",
    "link_ai_unconfirmed": "通知: AI リンク未確認",
    "link_conflict": "通知: リンク競合",
}

SETTINGS = AutomationSettingsSpec(
    fields=(
        *(
            SettingFieldSpec(
                key=f"fix_status.{cause}",
                label=CAUSE_LABELS[cause],
                group="fix_status",
                field_type="enum",
                default=harvest.ASK,
                options=harvest.FIX_MODES,
                option_labels=FIX_LABELS,
            )
            for cause in harvest.FIX_CAUSES
        ),
        *(
            SettingFieldSpec(
                key=f"actions.{kind}",
                label=KIND_LABELS[kind],
                group="actions",
                field_type="enum",
                default=default_action,
                options=harvest.ACTIONS,
                option_labels=ACTION_LABELS,
            )
            for kind, (_, default_action) in harvest.KINDS.items()
        ),
        SettingFieldSpec(key="follow_parent_pr", label="親 PR に追従", group="general", field_type="bool", default=True),
        SettingFieldSpec(
            key="tracker.append_links",
            label="本文にリンクを追記",
            group="tracker",
            field_type="bool",
            default=False,
        ),
        SettingFieldSpec(
            key="masters.existence",
            label="存在の正本",
            group="masters",
            field_type="enum",
            default=harvest.DEFAULT_MASTERS["existence"],
            options=harvest.MASTERS["existence"],
            option_labels={"github": "GitHub", "tracker": "Tracker"},
        ),
        SettingFieldSpec(
            key="landed_bases",
            label="反映先ブランチ",
            group="general",
            field_type="string_list",
            default=("^main$",),
            empty_list_as_default=True,
        ),
        SettingFieldSpec(
            key="untracked_statuses",
            label="対象外ステータス",
            group="general",
            field_type="string_list",
            default=(),
        ),
        SettingFieldSpec(
            key="ask_from",
            label="確認開始日",
            group="general",
            field_type="string",
            default="",
            pattern=r"^\d{4}-\d{2}-\d{2}$",
        ),
        SettingFieldSpec(
            key="tracker.scope.view_url",
            label="Notion View URL",
            group="tracker",
            field_type="string",
            default="",
            required=True,
        ),
        SettingFieldSpec(
            key="tracker.url_properties",
            label="URL プロパティ",
            group="tracker",
            field_type="string_list",
            default=(),
        ),
        SettingFieldSpec(
            key="state_dir",
            label="状態ディレクトリ",
            group="general",
            field_type="string",
            default=harvest.DEFAULT_STATE_DIR,
        ),
    ),
    read_config=reader(harvest.parse_config, harvest.ConfigError),
)

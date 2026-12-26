"""What Bot Config shows and edits of crazy-diamond's config (orca/lib/automation_settings.py)."""
from automation_settings import AutomationSettingsSpec, SettingFieldSpec, WorkerModelsSpec, reader
import crazy_diamond

ACTION_FIELDS = {  # kind -> the field's label, and what its standard job does
    "conflict": ("対応: コンフリクト", "ベースブランチを取り込んで、コンフリクトを解消する"),
    "ci_failed": ("対応: CI 失敗", "失敗したログを読んで、原因を直す"),
    "comment": ("対応: コメント", "指摘を仕分けて、直すか返信する"),
    "verifier": ("対応: 検証指摘", "指摘ごとに、直す・見送る・オーナーに聞くを決めて対応する"),
}
ACTION_LABELS = {
    crazy_diamond.FIX: "修正 (fix)",
    crazy_diamond.TRIAGE_FIX: "仕分けて修正 (triage_fix)",
    crazy_diamond.NOTIFY: "通知 (notify)",
    crazy_diamond.IGNORE: "無視 (ignore)",
    crazy_diamond.SKILL_PREFIX: "スキル実行",
}
REPLY_LABELS = {
    "post": "投稿 (post)",
    "draft": "下書き (draft)",
    "react": "リアクションのみ (react)",
    "none": "返信なし (none)",
}


def action_field(kind):
    label, standard_job = ACTION_FIELDS[kind]
    return SettingFieldSpec(
        key=f"actions.{kind}",
        label=label,
        group="actions",
        field_type="enum",
        default=crazy_diamond.DEFAULT_ACTIONS[kind],
        options=crazy_diamond.fixed_actions(kind),
        option_labels=ACTION_LABELS,
        option_descriptions={
            crazy_diamond.DEFAULT_ACTIONS[kind]: standard_job,
            crazy_diamond.NOTIFY: "worker は動かさず、Needs you で知らせる",
            crazy_diamond.IGNORE: "記録だけして、何もしない",
            crazy_diamond.SKILL_PREFIX: "指定したプロジェクトのスキルで対応する",
        },
        extra_pattern=f"^{crazy_diamond.SKILL_ACTION_RE}$",
        extra_prefix=crazy_diamond.SKILL_PREFIX,
        extra_name_label="スキル名",
        quote_string=False,
    )


def allowed_reply_field(cls, who):
    """Whether a refusal that the person who raised the finding allowed is posted."""
    return SettingFieldSpec(
        key=f"replies.{cls}.{crazy_diamond.ALLOWED}",
        label=f"返信: 修正不要の指摘 ({who})",
        group="replies",
        field_type="enum",
        default=crazy_diamond.DEFAULT_REPLIES[cls][crazy_diamond.WONT_FIX],
        options=crazy_diamond.ALLOWED_VALUES,
        option_labels=REPLY_LABELS,
        option_descriptions={
            "post": "本人がそう書いたことを確かめて、オーナーに聞かずに投稿する。確かめられなければ下書き",
            "draft": "下書きにして、投稿してよいかを先にオーナーに聞く",
            "": "YAML に書かず、同じ分類の wont_fix の値に従う",
        },
        quote_string=False,
        inherits=f"replies.{cls}.{crazy_diamond.WONT_FIX}",
    )


def round_limit_field(key, label, bucket):
    return SettingFieldSpec(
        key=f"round_limits.{key}",
        label=f"ラウンド上限: {label}",
        group="round_limits",
        field_type="number",
        default=crazy_diamond.DEFAULT_ROUND_LIMITS[bucket],
        min_value=1,
    )


SETTINGS = AutomationSettingsSpec(
    fields=(
        SettingFieldSpec(
            key="repositories",
            label="対象リポジトリ",
            group="general",
            field_type="string_list",
            default=(),
            required=True,
            item_pattern=f"^{crazy_diamond.REPO_RE}$",
            quote_string=False,
        ),
        *(action_field(kind) for kind in crazy_diamond.KINDS),
        allowed_reply_field(crazy_diamond.HUMAN, "人間"),
        allowed_reply_field(crazy_diamond.MACHINE, "Bot"),
        SettingFieldSpec(
            key="max_parallel_workers",
            label="最大並列 Worker",
            group="general",
            field_type="number",
            default=crazy_diamond.DEFAULT_MAX_PARALLEL_WORKERS,
            min_value=1,
        ),
        SettingFieldSpec(key="exclude.drafts", label="Draft PR を除外", group="exclude", field_type="bool", default=False),
        SettingFieldSpec(
            key="exclude.labels",
            label="除外ラベル",
            group="exclude",
            field_type="string_list",
            default=(),
            quote_string=False,
        ),
        SettingFieldSpec(
            key="exclude.branches",
            label="除外ブランチ",
            group="exclude",
            field_type="string_list",
            default=(),
            quote_string=False,
        ),
        SettingFieldSpec(
            key="comment_authors",
            label="対象コメント投稿者",
            group="general",
            field_type="string_list",
            default=(),
            quote_string=False,
        ),
        round_limit_field("conflict", "コンフリクト", "conflict"),
        round_limit_field("ci_failed", "CI 失敗", "ci_failed"),
        round_limit_field("comment.machine", "コメント (Bot)", "comment_machine"),
        round_limit_field("comment.human", "コメント (人間)", "comment_human"),
        round_limit_field("verifier", "検証指摘", "verifier"),
        round_limit_field("total", "合計", "total"),
        SettingFieldSpec(
            key="round_limits.comment.overrides",
            label="ラウンド上限: コメント (アカウント別)",
            group="round_limits",
            field_type="int_map",
            default={},
            key_pattern=f"^{crazy_diamond.LOGIN_RE}$",
            min_value=1,
            normalize_key=crazy_diamond.norm_login,
        ),
        SettingFieldSpec(
            key="verifier_artifacts_dir",
            label="検証結果の読み込み元",
            group="general",
            field_type="string",
            default="",
            empty_removes_key=True,
        ),
        SettingFieldSpec(
            key="publish_pr_artifact",
            label="PR Artifact を公開",
            group="general",
            field_type="bool",
            default=crazy_diamond.DEFAULT_PUBLISH_PR_ARTIFACT,
            quote_bool=False,
        ),
        SettingFieldSpec(
            key="state_dir",
            label="状態ディレクトリ",
            group="general",
            field_type="string",
            default=crazy_diamond.DEFAULT_STATE_DIR,
        ),
    ),
    read_config=reader(crazy_diamond.parse_config, crazy_diamond.ConfigError),
    worker_models=WorkerModelsSpec(crazy_diamond.parse_worker_models, events=crazy_diamond.KINDS),
)

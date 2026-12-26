"""What Bot Config shows and edits of moody-blues' config (orca/lib/automation_settings.py)."""
from automation_settings import AutomationSettingsSpec, SettingFieldSpec, WorkerModelsSpec, reader
import moody_blues

SETTINGS = AutomationSettingsSpec(
    fields=(
        SettingFieldSpec(
            key="repositories",
            label="対象リポジトリ",
            group="general",
            field_type="string_list",
            default=(),
            required=True,
            item_pattern=moody_blues.REPO_RE.pattern,
            quote_string=False,
        ),
        *(
            SettingFieldSpec(
                key=f"checks.{check}",
                label=f"検証: {moody_blues.CHECK_TO_SKILL[check]}",
                group="checks",
                field_type="bool",
                default=moody_blues.DEFAULT_CHECKS[check],
                quote_bool=False,
            )
            for check in moody_blues.CHECKS
        ),
        SettingFieldSpec(
            key="require_ci_green",
            label="CI 成功後に検証",
            group="general",
            field_type="bool",
            default=moody_blues.DEFAULT_REQUIRE_CI_GREEN,
            quote_bool=False,
        ),
        SettingFieldSpec(
            key="path_globs",
            label="対象パス",
            group="general",
            field_type="string_list",
            default=(),
            empty_removes_key=True,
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
            key="max_parallel_workers",
            label="最大並列 Worker",
            group="general",
            field_type="number",
            default=moody_blues.DEFAULT_MAX_PARALLEL_WORKERS,
            min_value=1,
        ),
        SettingFieldSpec(
            key="crazy_diamond_outlook",
            label="crazy-diamond の状態の読み込み元",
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
            default=moody_blues.DEFAULT_PUBLISH_PR_ARTIFACT,
            quote_bool=False,
        ),
        SettingFieldSpec(
            key="artifacts_dir",
            label="検証結果の保存先",
            group="general",
            field_type="string",
            default=moody_blues.DEFAULT_ARTIFACTS_DIR,
            required=True,
        ),
        SettingFieldSpec(
            key="state_dir",
            label="状態ディレクトリ",
            group="general",
            field_type="string",
            default=moody_blues.DEFAULT_STATE_DIR,
            required=True,
        ),
    ),
    read_config=reader(moody_blues.parse_config, moody_blues.ConfigError),
    worker_models=WorkerModelsSpec(moody_blues.parse_worker_models),
    exhaustive_sections=("checks",),
)

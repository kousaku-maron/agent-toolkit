"""What Bot Config shows and edits of my-automation's config (orca/lib/automation_settings.py)."""
from automation_settings import AutomationSettingsSpec, SettingFieldSpec, reader
import my_automation

SETTINGS = AutomationSettingsSpec(
    fields=(
        SettingFieldSpec(
            key="repositories",
            label="対象リポジトリ",
            group="general",
            field_type="string_list",
            default=(),
            required=True,
            item_pattern=my_automation.REPO_RE.pattern,
            quote_string=False,
        ),
    ),
    read_config=reader(my_automation.parse_config, my_automation.ConfigError),
)

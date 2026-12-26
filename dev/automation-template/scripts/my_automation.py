"""The config of my-automation: <bot home>/config/automations/my-automation.yaml. Python standard library only."""
import dataclasses
import os
import re
import sys

SCRIPTS_DIR = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(SCRIPTS_DIR, "..", "..", "..", "lib")))
from yaml_subset import YamlError, parse_yaml  # noqa: E402

CONFIG_REL = os.path.join("config", "automations", "my-automation.yaml")
STATE_REL = os.path.join("state", "my-automation")
REPO_RE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


class ConfigError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class Config:
    repositories: tuple


def parse_config(data, _home):
    """Builds a Config from parsed YAML, or raises ConfigError naming every problem."""
    if not isinstance(data, dict):
        raise ConfigError("config must be a mapping")
    problems = [f"{key}: unknown key" for key in data if key != "repositories"]
    repos = data.get("repositories")
    if not isinstance(repos, list) or not repos:
        problems.append("repositories: must be a non-empty list of OWNER/REPO")
        repos = []
    problems += [f"repositories: {r!r} is not OWNER/REPO" for r in repos
                 if not isinstance(r, str) or not REPO_RE.fullmatch(r)]
    if problems:
        raise ConfigError("; ".join(problems))
    return Config(repositories=tuple(repos))


def load_config(home):
    path = os.path.join(home, CONFIG_REL)
    try:
        with open(path, encoding="utf-8") as f:
            return parse_config(parse_yaml(f.read()), home)
    except FileNotFoundError:
        raise ConfigError(f"{path} is missing; copy config.example.yaml there") from None
    except (YamlError, ConfigError) as e:
        raise ConfigError(f"{path}: {e}") from None

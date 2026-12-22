from pathlib import Path
from config.config import Config
from config.keyring_store import load_credential
from config.providers import PROVIDER_DEFAULTS, ProviderConfig, ProviderType
from platformdirs import user_config_dir
try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib
import json
import logging
from typing import Any

from utils.errors import ConfigError

logger = logging.getLogger(__name__)

CONFIG_FILE = 'config.toml'
AGENT_MD_FILE = 'AGENTS.md'
SKILLS_MD_FILE = 'SKILLS.md'


def get_config_dir() -> Path:
    return Path(user_config_dir('kryth'))


def get_data_dir() -> Path:
    return Path(user_config_dir('kryth'))


def get_system_config_path() -> Path:
    return get_config_dir() / CONFIG_FILE


def _parse_toml(path: Path):
    try:
        with open(path, 'rb') as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"Invalid TOML in {path}: {e}", config_file=str(path)) from e
    except (OSError, IOError) as e:
        raise ConfigError(f"Failed to read config file: {path}: {e}", config_file=str(path)) from e


def save_model_name(model_name: str, cwd: Path | None = None) -> None:
    """Persist the interactive model selection in the active config."""
    path = _get_project_config(cwd or Path.cwd()) if cwd else None
    path = path or get_system_config_path()
    try:
        content = path.read_text(encoding='utf-8') if path.is_file() else ''
        lines = content.splitlines(keepends=True)
        model_start = next(
            (index for index, line in enumerate(lines) if line.strip() == '[model]'),
            None,
        )

        if model_start is None:
            if content and not content.endswith('\n'):
                content += '\n'
            content += f'\n[model]\nname = {json.dumps(model_name)}\n'
        else:
            model_end = next(
                (
                    index
                    for index in range(model_start + 1, len(lines))
                    if lines[index].lstrip().startswith('[')
                ),
                len(lines),
            )
            name_index = next(
                (
                    index
                    for index in range(model_start + 1, model_end)
                    if lines[index].lstrip().startswith('name')
                    and '=' in lines[index]
                ),
                None,
            )
            replacement = f'name = {json.dumps(model_name)}\n'
            if name_index is None:
                lines.insert(model_start + 1, replacement)
            else:
                lines[name_index] = replacement
            content = ''.join(lines)

        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + '.tmp')
        temporary.write_text(content, encoding='utf-8')
        temporary.replace(path)
    except OSError as e:
        raise ConfigError(f"Failed to save config file: {path}: {e}", config_file=str(path)) from e


def _update_toml_section(
    section_key: str,
    section_value: dict[str, Any],
    cwd: Path | None = None,
) -> Path:
    """Atomically update a top-level table in config.toml using tomllib + tomli_w."""
    import tomli_w

    project_path = _get_project_config(cwd.resolve()) if cwd else None
    path = project_path or get_system_config_path()
    try:
        raw: dict[str, Any] = _parse_toml(path) if path.is_file() else {}
        if section_value:
            raw[section_key] = section_value
        else:
            raw.pop(section_key, None)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + '.tmp')
        tmp.write_text(tomli_w.dumps(raw), encoding='utf-8')
        tmp.replace(path)
        return path
    except OSError as e:
        raise ConfigError(f"Failed to save config file: {path}: {e}", config_file=str(path)) from e


def save_mcp_servers(mcp_servers: dict[str, Any], cwd: Path | None = None) -> Path:
    """Persist configured MCP servers into the active config.toml."""
    serialized: dict[str, Any] = {}
    for name, cfg in mcp_servers.items():
        data = cfg.model_dump(mode='json', exclude_none=True) if hasattr(cfg, 'model_dump') else dict(cfg)
        if data.get('cwd') is not None:
            data['cwd'] = str(data['cwd'])
        serialized[str(name)] = data
    return _update_toml_section('mcp_servers', serialized, cwd=cwd)


def save_skills_config(skills_cfg: Any, cwd: Path | None = None) -> Path:
    """Persist skills configuration (e.g., disabled skills list) into config.toml."""
    data = skills_cfg.model_dump(mode='json', exclude_none=True) if hasattr(skills_cfg, 'model_dump') else dict(skills_cfg)
    if 'search_paths' in data:
        data['search_paths'] = [str(p) for p in data['search_paths']]
    return _update_toml_section('skills', data, cwd=cwd)


def save_mcp_pool_config(max_active_mcp_servers: int, cwd: Path | None = None) -> Path:
    """Persist top-level `max_active_mcp_servers` cap atomically in config.toml."""
    import tomli_w

    project_path = _get_project_config(cwd.resolve()) if cwd else None
    path = project_path or get_system_config_path()
    try:
        raw: dict[str, Any] = _parse_toml(path) if path.is_file() else {}
        raw['max_active_mcp_servers'] = max(1, int(max_active_mcp_servers))
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + '.tmp')
        tmp.write_text(tomli_w.dumps(raw), encoding='utf-8')
        tmp.replace(path)
        return path
    except OSError as e:
        raise ConfigError(f"Failed to save config file: {path}: {e}", config_file=str(path)) from e


def _get_project_config(cwd: Path) -> Path:

    current = cwd.resolve()
    agent_dir = current / '.kryth'

    if agent_dir.is_dir():
        config_file = agent_dir / CONFIG_FILE
        if config_file.is_file():
            return config_file

    return None


def _get_agent_md(cwd: Path) -> str | None:
    current = cwd.resolve()

    search_dirs: list[Path] = []
    for directory in [current, *current.parents]:
        search_dirs.append(directory)
        if (directory / '.git').exists():
            break

    sections: list[str] = []
    for directory in reversed(search_dirs):
        agent_md_file = directory / AGENT_MD_FILE
        if not agent_md_file.is_file():
            continue
        try:
            content = agent_md_file.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            logger.warning(f"Failed to read {agent_md_file}", exc_info=True)
            continue
        if content.strip():
            sections.append(f"## From {agent_md_file}\n\n{content.strip()}")

    if not sections:
        return None

    return "\n\n".join(sections)


def _merge_dicts(
        base: dict[str, Any],
        override: dict[str, Any]) -> dict[str, Any]:
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _merge_dicts(result[key], value)
        else:
            result[key] = value

    return result


def load_config(cwd: Path | None) -> Config:
    cwd = cwd or Path.cwd()

    system_path = get_system_config_path()

    config_dict: dict[str, Any] = {}

    if system_path.is_file():
        try:
            config_dict = _merge_dicts(config_dict, _parse_toml(system_path))
        except ConfigError:
            logger.exception(f"Invalid system config: {system_path}")
            raise

    project_path = _get_project_config(cwd)
    if project_path:
        try:
            project_config_dict = _parse_toml(project_path)
            config_dict = _merge_dicts(config_dict, project_config_dict)
        except ConfigError:
            logger.exception(f"Invalid project config: {project_path}")
            raise

    if "cwd" not in config_dict:
        config_dict["cwd"] = cwd

    if "developer_instructions" not in config_dict:
        agent_md_content = _get_agent_md(cwd)

        if agent_md_content:
            config_dict['developer_instructions'] = agent_md_content

    try:
        config = Config(**config_dict)
    except Exception as e:
        raise ConfigError(f"Invalid config: {e}") from e

    # Setup credentials are stored separately from config.toml. Restore the
    # selected profile so config.api_key and model settings survive restarts.
    if not config.providers.active_name:
        active_provider = load_credential("_kryth", "active_provider")
        if active_provider:
            defaults = PROVIDER_DEFAULTS.get(active_provider, {})
            base_url = load_credential(active_provider, "base_url") or defaults.get("base_url", "")
            api_key = load_credential(active_provider, "api_key") or ""
            model = load_credential(active_provider, "model") or ""
            provider_type = defaults.get("type", ProviderType.CUSTOM)
            config.providers.add(
                ProviderConfig(
                    name=active_provider,
                    type=provider_type,
                    base_url=base_url,
                    api_key=api_key,
                    model=model,
                    is_default=True,
                )
            )
            config.model.name = model if not config.model.name else config.model.name

    return config

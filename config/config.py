from __future__ import annotations
from enum import Enum
import os
from pathlib import Path
from typing import Any, Literal
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from config.credentials import load_credentials
from config.keyring_store import load_credential, save_credential, clear_credential
from config.providers import ProviderConfig, ProviderRegistry, ProviderType

class ModelConfig(BaseModel):

    name: str = ''

    # Optional tiered routing: cheap/fast model for compaction, ranking, and
    # filtering; primary model stays the default when unset.
    fast_model: str | None = Field(default=None)
    reasoning_model: str | None = Field(default=None)

    temperature: float = Field(
        default=0.4,
        ge=0.0,
        le=2.0
    ) # clarity of the model

    context_window: int = Field(default=256_000, gt=0)
    max_output_tokens: int = Field(default=8_192, gt=0)

    # Capability metadata for the harness. Leave unset to classify from
    # `parameter_billions` / `context_window`; set it to pin a tier. No code
    # matches on model names.
    tier: Literal["compact", "standard", "frontier"] | None = Field(
        default=None,
        description="Explicit harness tier. Unset = classify from metadata.",
    )
    parameter_billions: float | None = Field(
        default=None,
        gt=0,
        description="Model size in billions of parameters, when known (e.g. 7, 32, 120).",
    )
    supports_vision: bool | None = Field(
        default=None,
        description="Whether screenshots may be sent to the model. Unset = tier default.",
    )
    send_temperature: bool = Field(
        default=True,
        description="Send the harness temperature in the request payload.",
    )

class ReasoningConfig(BaseModel):
    """How much the model thinks, and whether that thinking is shown."""

    enabled: bool = True

    # OpenRouter takes either an effort level or a token budget, never both.
    effort: Literal["minimal", "low", "medium", "high"] | None = None
    max_tokens: int | None = Field(default=None, gt=0)

    # Off means the model still reasons, we just do not render it.
    visible: bool = True

    def to_request_payload(self) -> dict[str, Any] | None:
        """The `reasoning` body OpenRouter expects, or None to leave it alone."""

        if not self.enabled:
            return None
        if self.max_tokens is not None:
            return {"max_tokens": self.max_tokens}
        if self.effort is not None:
            return {"effort": self.effort}
        return {"enabled": True}


class SessionConfig(BaseModel):
    """Saving the conversation to disk so it can be resumed later."""

    enabled: bool = True

    # Checkpoints are full transcripts, so the cap is what keeps a long
    # session from growing without bound on disk.
    max_checkpoints: int = Field(default=20, ge=1)

    # Oldest sessions are dropped once there are more than this many.
    max_sessions: int = Field(default=50, ge=1)


class BashEnvironmentConfig(BaseModel):
    ignore_default_excludes: bool = False # for filtering keys, secrets
    exclude_patterns: list[str] = Field(
        default_factory=lambda: ["*KEY*", "*TOKEN*", "*SECRET*"]
    )
    set_vars: dict[str, str] = Field(default_factory=dict)


class BrowserConfig(BaseModel):
    """Configuration for the managed KRYTH Browser (bsk) integration."""

    enabled: bool = True
    install_dir: Path | None = None
    preferred_browser: Literal["chrome", "edge", "auto"] = "auto"
    auto_update: bool = False
    connection_timeout: float = Field(default=30.0, gt=0)
    debug: bool = False
    manifest_url: str = (
        "https://github.com/navadeep0508/KRYTH-Browser/releases/latest/download/version.json"
    )
    min_version: str = "0.5.0"
    execution_target: Literal["internal", "external", "auto"] = "internal"
    edge_extension_id: str = "pdingipfcgbejbhdkobcfmdmdfblehan"
    edge_store_url: str = (
        "https://microsoftedge.microsoft.com/addons/detail/kryth-browser/pdingipfcgbejbhdkobcfmdmdfblehan"
    )
    chrome_extension_id: str = ""
    chrome_store_url: str = ""

class MCPServerConfig(BaseModel):

    enabled: bool = True
    startup_timeout: float = 10
    transport: Literal["auto", "stdio", "streamable_http", "sse"] = "auto"
    eager: bool = False
    idle_timeout_sec: int = Field(default=300, ge=0)

    # standard input transport
    command: str | None = None

    args: list[str] = Field(
        default_factory=list
    )

    env: dict[str, str] = Field(
        default_factory=dict
    )

    cwd: Path | None = None

    # Streamable HTTP / SSE transports
    url: str | None = None
    headers: dict[str, str] = Field(
        default_factory=dict
    )

    @model_validator(
        mode='after'
    )
    def validate_transport(self) -> MCPServerConfig:
        has_command = self.command is not None
        has_url = self.url is not None

        if not has_command and not has_url:
            raise ValueError(
                "MCP Servers must have either 'command' (stdio) or 'url' (http/sse)"
            )
        
        if has_command and has_url:
            raise ValueError(
                "MCP servers can't have both command and URL"
            )

        return self

class SkillsConfig(BaseModel):
    """Configuration for Open Agent Skills (`SKILL.md`) discovery and lazy loading."""

    enabled: bool = True
    lazy: bool = True
    disabled: list[str] = Field(default_factory=list)
    max_loaded_chars: int = Field(default=24_000, gt=0)
    search_paths: list[Path] = Field(default_factory=list)


class ApprovalPolicy(str, Enum):

    ON_REQUEST = "on_request"
    ON_FAIL = "on_fail"
    AUTO = "auto"
    AUTO_EDIT = "auto_edit"
    NEVER = "never"
    YOLO = "yolo" # You only live once!

    @property
    def label(self) -> str:
        return _APPROVAL_LABELS[self][0]

    @property
    def summary(self) -> str:
        return _APPROVAL_LABELS[self][1]

    @property
    def risk(self) -> str:
        """How loud the UI should be about this policy: normal, warn or danger."""
        if self is ApprovalPolicy.YOLO:
            return "danger"
        if self in {ApprovalPolicy.AUTO, ApprovalPolicy.ON_FAIL}:
            return "warn"
        return "normal"


_APPROVAL_LABELS: dict[ApprovalPolicy, tuple[str, str]] = {
    ApprovalPolicy.ON_REQUEST: ("ask", "confirm every mutating tool"),
    ApprovalPolicy.ON_FAIL: ("on fail", "run freely, ask only after a failure"),
    ApprovalPolicy.AUTO: ("auto", "run low/medium risk, confirm high risk, deny critical"),
    ApprovalPolicy.AUTO_EDIT: ("auto-edit", "edit freely, confirm bash commands"),
    ApprovalPolicy.NEVER: ("read-only", "reject anything that is not known safe"),
    ApprovalPolicy.YOLO: ("yolo", "approve low/medium risk; high risk still asks; critical denied"),
}


class ExecutionMode(str, Enum):
    """Agent execution autonomy level.

    A separate concern from ApprovalPolicy: the mode governs how freely the
    agent may act, while the policy governs which individual actions need
    confirmation. The two are integrated via the policy matrix in
    ApprovalManager.check_approval().
    """

    AUTO = "auto"
    MANUAL = "manual"
    PLAN = "plan"
    ACCEPT_EDITS = "accept_edits"

    @property
    def label(self) -> str:
        return _EXECUTION_MODE_LABELS[self][0]

    @property
    def summary(self) -> str:
        return _EXECUTION_MODE_LABELS[self][1]


_EXECUTION_MODE_LABELS: dict[ExecutionMode, tuple[str, str]] = {
    ExecutionMode.AUTO: ("AUTO", "autonomous execution within approval policy"),
    ExecutionMode.MANUAL: ("MANUAL", "request approval before every tool"),
    ExecutionMode.PLAN: ("PLAN", "read-only analysis and planning only"),
    ExecutionMode.ACCEPT_EDITS: ("ACCEPT EDITS", "auto-approve workspace file edits"),
}

class HookTrigger(str, Enum):

    BEFORE_AGENT = 'before_agent'
    AFTER_AGENT = 'after_agent'
    BEFORE_TOOL = 'before_tool'
    AFTER_TOOL = 'after_tool'
    ON_ERROR = 'on_error'

class HookConfig(BaseModel):

    name: str
    trigger: HookTrigger
    command: str | None = None
    script: str | None = None
    timeout_sec: float = 30
    enabled: bool = True

    @model_validator(mode='after')
    def validate_hook(self) -> HookConfig:

        if not self.command and not self.script:
            raise ValueError("Hook must either have a command or a script.")
        return self

class Config(BaseModel):

    # `shell_environment` is the pre-rename spelling; configs on disk still
    # carry it, so it stays accepted as an alias for `bash_environment`.
    model_config = ConfigDict(populate_by_name=True)

    model: ModelConfig = Field(default_factory=ModelConfig)
    providers: ProviderRegistry = Field(default_factory=ProviderRegistry)
    cwd: Path = Field(default_factory=Path.cwd)
    terminal_shell: str | None = Field(
        default=None,
        description="Pinned shell type: cmd, powershell, git_bash, wsl_bash, linux_bash, macos_zsh, or posix_sh.",
    )
    bash_environment: BashEnvironmentConfig = Field(
        default_factory=BashEnvironmentConfig,
        validation_alias=AliasChoices("bash_environment", "shell_environment"),
    )
    browser: BrowserConfig = Field(default_factory=BrowserConfig)

    reasoning: ReasoningConfig = Field(default_factory=ReasoningConfig)

    session: SessionConfig = Field(default_factory=SessionConfig)
    approval: ApprovalPolicy = ApprovalPolicy.ON_REQUEST
    default_execution_mode: ExecutionMode = ExecutionMode.AUTO
    execution_mode: ExecutionMode = ExecutionMode.AUTO

    allowed_tools: list[str] | None = Field(
        None,
        description='If set, only these tools will be available to the agent or subagents.'
    )

    hooks_enabled: bool = True
    hooks: list[HookConfig] = Field(default_factory=list)

    max_turns: int = 30
    # Global caps applied across the whole continuation loop, so a task cannot
    # run forever by chaining continuation turns.
    max_total_turns: int = Field(default=200, gt=0)
    max_total_tokens: int = Field(default=5_000_000, gt=0)
    # Maximum time an interactive prompt (user input / MCP auth) may suspend the
    # agent before the turn unwinds cleanly.
    interaction_timeout: float = Field(default=300.0, gt=0)
    # Maximum time an approval prompt may stay unanswered. A timeout denies the
    # operation; it never silently authorizes one.
    approval_timeout: float = Field(default=600.0, gt=0)
    # Lifetime of a durable "allow for this workspace" grant.
    permission_ttl_seconds: float = Field(default=8 * 60 * 60, gt=0)

    # Per-tool execution deadlines. A tool that exceeds its deadline is
    # cancelled, its process tree is terminated, and the agent receives a
    # structured timeout result instead of hanging the turn.
    tool_timeout_read: float = Field(default=5.0, gt=0)
    tool_timeout_default: float = Field(default=120.0, gt=0)
    tool_timeout_bash: float = Field(default=120.0, gt=0)
    tool_timeout_terminal: float = Field(default=900.0, gt=0)
    # The internal browser tool is read-only for approval purposes, but its
    # round trips (viewport resize -> layout -> screenshot, waits, DOM snapshots)
    # can legitimately exceed the 5s file-read deadline. This configurable
    # deadline matches the 30s CDP transport timeout instead of masking slow
    # captures by silently killing them at 5s.
    tool_timeout_browser: float = Field(default=30.0, gt=0)
    mcp_servers: dict[str, MCPServerConfig] = Field(
        default_factory=dict
    )
    max_active_mcp_servers: int = Field(default=3, ge=1)
    skills: SkillsConfig = Field(default_factory=SkillsConfig)
    max_tool_output_tokens: int = Field(default=50_000, gt=0)

    # Post-write harness checks. Each one can be turned off per workspace.
    verify_imports: bool = Field(default=True)
    verify_stubs: bool = Field(default=True)
    verify_orphans: bool = Field(default=True)
    verify_targeted_tests: bool = Field(default=True)
    verify_timeout_seconds: float = Field(default=180.0, gt=0)

    # Context compaction settings.
    auto_compact_enabled: bool = Field(default=True)
    auto_compact_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    auto_compact_target: float = Field(default=0.45, ge=0.0, le=1.0)
    emergency_compact_threshold: float = Field(default=0.90, ge=0.0, le=1.0)

    developer_instructions: str | None = None
    user_instructions: str | None = None
    debug: bool = False

    @property
    def api_key(self) -> str | None:
        # Env var wins (handy for CI / one-off overrides).
        env_key = os.environ.get("API_KEY")
        if env_key:
            return env_key
        # Active provider's stored key via keyring/TOML.
        if self.providers.active_name:
            provider = self.providers.get(self.providers.active_name)
            if provider and provider.api_key:
                return provider.api_key
            key = load_credential(self.providers.active_name, "api_key")
            if key:
                return key
        # Fall back to legacy `postal login` credentials.
        return load_credentials().get("api_key")

    @property
    def base_url(self) -> str | None:
        env_url = os.environ.get("BASE_URL")
        if env_url:
            return env_url
        # Active provider's stored base URL.
        if self.providers.active_name:
            provider = self.providers.get(self.providers.active_name)
            if provider and provider.base_url:
                return provider.base_url
            url = load_credential(self.providers.active_name, "base_url")
            if url:
                return url
        # Fall back to legacy credentials.
        return load_credentials().get("base_url")
    
    @property
    def model_name(self) -> str:
        return self.model.name

    @property
    def model_capabilities(self):
        """Harness capabilities for the configured model (metadata only)."""
        from agent.harness.capabilities import ModelCapabilities

        return ModelCapabilities.from_config(self)

    @property
    def effective_temperature(self) -> float:
        """Capability temperature unless the user set one explicitly."""
        if "temperature" in getattr(self.model, "model_fields_set", set()):
            return self.model.temperature
        return self.model_capabilities.temperature

    @property
    def effective_context_window(self) -> int:
        """Use the active provider's declared limit when it is known."""
        provider = self.providers.get(self.providers.active_name) if self.providers.active_name else None
        return provider.context_window if provider and provider.context_window else self.model.context_window

    @property
    def effective_tokenizer_encoding(self) -> str | None:
        provider = self.providers.get(self.providers.active_name) if self.providers.active_name else None
        if not provider:
            return None
        if provider.tokenizer_encoding:
            return provider.tokenizer_encoding
        # Hosted OpenAI-compatible/Anthropic/Google endpoints use subword tokenization;
        # avoid falling back to 1-byte-per-token upper bounds for unknown model slugs.
        if provider.type in {ProviderType.OPENAI, ProviderType.ANTHROPIC, ProviderType.GOOGLE}:
            return "cl100k_base"
        return None
    
    @model_name.setter
    def model_name(self, value: str) -> None:
        self.model.name = value

    @property
    def fast_model_name(self) -> str:
        return self.model.fast_model or self.model.name

    @property
    def reasoning_model_name(self) -> str:
        return self.model.reasoning_model or self.model.name

    @property
    def temperature(self) -> float:
        return self.model.temperature

    @temperature.setter
    def temperature(self, value: float) -> None:
        self.model.temperature = value

    def apply_provider(self, provider: ProviderConfig) -> None:
        """Apply a provider profile to this config's model and base_url."""
        self.model.name = provider.model
        self.providers.add(provider)

    def validate(self) -> list[str]:
        errors: list[str] = []

        if not self.api_key:
            errors.append(
                "No API key was found. Run `kryth setup` (or `kryth login`) "
                "to configure a provider, or set the API_KEY environment variable."
            )

        if not self.cwd.exists():
            errors.append(f"Working directory does not exist: {self.cwd}")

        return errors
    
    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(
            mode='json'
        )

# Architecture: KRYTH Startup & Onboarding

## Architecture Diagrams

### High-Level Architecture

```mermaid
graph TB
    subgraph "Desktop Shell"
        A[App Launch] --> B[Rust Tauri Main]
        B --> C[Load index.html]
        C --> D[theme-init.js]
        D --> E[React Bootstrap]
        E --> F[KrythSplashScreen]
    end
    
    subgraph "React Components"
        F --> G{First Launch?}
        G -->|Yes| H[OnboardingShell]
        G -->|No| I[Main Application]
        
        H --> H1[WelcomeStep]
        H --> H2[WorkspaceStep]
        H --> H3[ProviderStep]
        H --> H4[PreferencesStep]
        H --> H5[CompletionStep]
    end
    
    subgraph "Services"
        E --> J[krythClient]
        E --> K[krythNative]
        J --> L[Python Bridge WebSocket]
        K --> M[Tauri IPC]
    end
    
    subgraph "Backend"
        L --> N[Python Bridge]
        M --> O[Rust Native]
        N --> P[config.toml]
        N --> Q[credentials.toml]
    end
```

### Startup Sequence

```mermaid
sequenceDiagram
    actor User
    participant Desktop as KRYTH Desktop
    participant Rust as Tauri (Rust)
    participant React as React Renderer
    participant Bridge as Python Bridge

    User->>Desktop: Launch KRYTH
    Desktop->>Rust: Initialize
    Note over Rust: Load config, parse args
    
    Rust->>React: index.html
    React->>React: theme-init.js
    Note over React: Read kryth_theme from localStorage
    
    React->>React: Render KrythSplashScreen
    Note over React: Show KRYTH logo animation
    
    alt First Launch
        React->>React: Check onboarding state
        Note over React: No onboarding key found
        
        React->>Desktop: Show Welcome screen
        Desktop->>Desktop: User clicks Get Started
        
        React->>Desktop: Show Workspace step
        Desktop->>Rust: pickDirectory()
        Rust->>Desktop: Open Windows folder picker
        Desktop->>Desktop: User selects folder
        
        React->>Desktop: Show Provider step
        Desktop->>J: listProviders()
        J->>Bridge: list_providers
        Bridge-->>J: Provider registry
        J-->>Desktop: Providers list
        
        Desktop->>Desktop: User selects provider
        Desktop->>J: testConnection()
        J->>Bridge: test_connection
        Bridge-->>J: Result
        J-->>Desktop: Connected/Failed
        
        React->>Desktop: Show Preferences step
        Desktop->>Desktop: User selects theme, startup behavior
        
        React->>Desktop: Show Completion step
        Desktop->>Desktop: User clicks Finish
        
        React->>J: completeOnboarding()
        J->>Bridge: complete_onboarding
        Bridge->>Bridge: Set _onboarding_completed = True
        Bridge-->>J: OK
        
        React->>React: Save onboarding state
        Note over React: localStorage kryth.onboarding
        
        React->>Rust: start_bridge()
        Rust->>Rust: Detect workspace root
        Rust->>Bridge: Spawn kryth-bridge
        Bridge->>Bridge: Load config.toml
        Bridge->>Bridge: Initialize Agent
        Bridge-->>Rust: /health: ready
        
        React->>React: Show main application
    else Returning User
        React->>React: Check onboarding state
        Note over React: Onboarding completed
        
        React->>Rust: start_bridge(cwd)
        Rust->>Rust: Load saved workspace
        Rust->>Bridge: Spawn kryth-bridge
        Bridge->>Bridge: Load config.toml
        Bridge->>Bridge: Load credentials.toml
        Bridge-->>Rust: /health: ready
        
        React->>React: Load workspace
        React->>React: Restore session if configured
        
        React->>React: Show main application
    end
```

### Onboarding Navigation Flow

```mermaid
flowchart TD
    A[Welcome Step] --> B{Has Config?}
    B -->|Yes| C[Continue to KRYTH]
    B -->|No| D[Get Started]
    
    D --> E[Workspace Step]
    E --> F{Workspace Valid?}
    F -->|Yes| G[Next]
    F -->|No| H[Show Error]
    H --> E
    F -->|Skip| I[Provider Step]
    G --> I
    
    I --> J{Provider Configured?}
    J -->|Yes| K[Next]
    J -->|No| L[Test Connection]
    L --> M{Connected?}
    M -->|Yes| K
    M -->|No| N[Show Error]
    N --> L
    J -->|Skip| O[Preferences Step]
    K --> O
    
    O --> P[Next]
    P --> Q[Completion Step]
    Q --> R[Finish Setup]
    R --> S[Save Config]
    S --> T[Mark Complete]
    T --> U[Show Main App]
```

### Component Relationship Diagram

```mermaid
graph TD
    KrythApp -->|renders| KrythSplashScreen
    KrythApp -->|renders| OnboardingShell
    KrythApp -->|renders| MainApp
    
    KrythSplashScreen -->|contains| KrythLogoAnimation
    KrythSplashScreen -->|contains| StartupStatus
    
    OnboardingShell -->|contains| OnboardingProgress
    OnboardingShell -->|contains| WelcomeStep
    OnboardingShell -->|contains| WorkspaceStep
    OnboardingShell -->|contains| ProviderStep
    OnboardingShell -->|contains| PreferencesStep
    OnboardingShell -->|contains| CompletionStep
    
    WelcomeStep -->|uses| KrythLogo
    WorkspaceStep -->|uses| WorkspaceSetup
    ProviderStep -->|uses| ProviderSetup
    ProviderStep -->|uses| ConnectionStatus
    PreferencesStep -->|uses| ThemeSetup
    CompletionStep -->|uses| SummaryCard
    
    ProviderSetup -->|communicates with| krythClient
    WorkspaceSetup -->|communicates with| krythNative
    ThemeSetup -->|communicates with| theme.ts
    
    krythClient -->|calls| Bridge
    krythNative -->|calls| Rust
```

### State Persistence Flow

```mermaid
sequenceDiagram
    participant User
    participant React
    participant Storage
    participant Bridge

    User->>React: Complete onboarding
    React->>React: Gather configuration
    React->>Storage: Save kryth.onboarding
    Note over Storage: localStorage.setItem()
    
    React->>React: Save workspace path
    React->>Storage: Save kryth.workspace
    React->>Storage: Save kryth.theme
    React->>Storage: Save kryth.recentWorkspaces
    
    React->>Bridge: completeOnboarding()
    Bridge->>Bridge: Set _onboarding_completed = True
    Bridge->>Bridge: Persist to config.toml
    
    Note over React,Bridge: Next launch: Check kryth.onboarding.completed
    
    User->>React: Launch app
    React->>Storage: Read kryth.onboarding
    Storage-->>React: State
    
    React->>React: Check completed flag
    alt completed == true
        React->>React: Skip onboarding
        React->>Bridge: start_bridge()
    else completed == false
        React->>React: Show onboarding steps
    end
```

### Data Flow Diagram

```mermaid
graph TB
    subgraph "Input Layer"
        A[User Actions]
        B[Theme Selection]
        C[Workspace Selection]
        D[Provider Selection]
        E[API Key Input]
    end
    
    subgraph "State Layer"
        F[OnboardingState]
        G[ThemeMode]
        H[WorkspacePath]
        I[ProviderInfo]
    end
    
    subgraph "Persistence Layer"
        J[localStorage]
        K[config.toml]
        L[credentials.toml]
    end
    
    subgraph "Service Layer"
        M[krythClient]
        N[krythNative]
    end
    
    subgraph "Backend"
        O[Python Bridge]
        P[Rust Native]
    end
    
    A --> F
    B --> G
    C --> H
    D --> I
    E --> I
    
    F --> J
    G --> J
    H --> J
    H --> K
    
    I --> M
    M --> O
    N --> P
    
    O --> K
    O --> L
```

## Component Specifications

### KrythSplashScreen

```mermaid
graph TD
    A[Mount] --> B[Show KRYTH Logo]
    B --> C[Start Animation]
    C --> D{Check Onboarding}
    
    D -->|Not completed| E[Render OnboardingShell]
    D -->|Completed| F[Start Bridge]
    
    F --> G{Bridge Ready?}
    G -->|Yes| H[Transition to Main]
    G -->|No| I[Show Error State]
    
    E --> J{User Completes Setup?}
    J -->|Yes| F
    J -->|No| K[Wait]
```

### OnboardingShell

```mermaid
graph TD
    A[Mount] --> B[Load Step State]
    B --> C[Render Current Step]
    
    C --> D[WelcomeStep]
    C --> E[WorkspaceStep]
    C --> F[ProviderStep]
    C --> G[PreferencesStep]
    C --> H[CompletionStep]
    
    D --> I[Next Button]
    E --> I
    F --> I
    G --> I
    H --> J[Finish Button]
    
    I --> K[Validate Step]
    K --> L[Save State]
    L --> M[Increment Step]
    M --> C
    
    K -->|Invalid| N[Show Error]
    N --> C
```

## Tauri IPC Boundaries

### Rust to React (Events)

| Event | Payload | Purpose |
|-------|---------|---------|
| `bridge-recovered` | `{ pid, port }` | Bridge restarted |
| `bridge-fatal` | `{ pid }` | Bridge unrecoverable |
| `bridge-unhealthy` | `{ pid }` | Bridge unhealthy |

### React to Rust (Commands)

| Command | Parameters | Return | Purpose |
|---------|------------|--------|---------|
| `get_default_workspace` | None | `String` | Detect workspace |
| `start_bridge` | `{ cwd }` | `BridgeInfo` | Start Python bridge |
| `get_bridge_status` | None | `BridgeStatus` | Check bridge state |
| `bridge_connect` | `{ events }` | `()` | Connect to bridge |
| `bridge_send` | `{ request }` | `()` | Send command to bridge |
| `bridge_disconnect` | None | `()` | Disconnect from bridge |

## Service Layer

### krythClient Methods

| Method | Purpose | Returns |
|--------|---------|---------|
| `getOnboardingState()` | Check onboarding status | `{ completed: boolean }` |
| `completeOnboarding()` | Mark onboarding complete | `ok: boolean` |
| `listProviders()` | Get provider registry | `{ providers: KrythProviderInfo[] }` |
| `testConnection()` | Test provider connection | `{ ok, latency_seconds }` |
| `listSessions()` | Get recent sessions | `{ sessions: KrythSessionSummary[] }` |

### krythNative Methods

| Method | Purpose | Returns |
|--------|---------|---------|
| `getDefaultWorkspace()` | Get default workspace | `String` |
| `pickDirectory()` | Open folder picker | `String \| null` |
| `listDir()` | List directory | `KrythFileEntry[]` |

## Error Boundary Flow

```mermaid
graph TD
    A[Error Occurs] --> B{Recoverable?}
    B -->|Yes| C[Show Error Message]
    B -->|No| D[Show Fatal Error]
    
    C --> E[User Action]
    E --> F[Retry]
    E --> G[Skip]
    E --> H[Cancel]
    
    F --> A
    G --> I[Continue Without Feature]
    H --> J[Exit to Desktop]
```

## Theme Token Usage

| Component | Tokens Used |
|-----------|-------------|
| `KrythSplashScreen` | `--bg-main`, `--text-primary`, `--kryth-brand-link` |
| `WelcomeStep` | All theme tokens |
| `WorkspaceStep` | `--border-default`, `--bg-panel`, `--kryth-brand-link` |
| `ProviderStep` | `--status-success`, `--status-error`, `--text-secondary` |
| `PreferencesStep` | `--kryth-brand-link`, `--bg-selected`, `--bg-hover` |
| `CompletionStep` | `--bg-panel`, `--border-default`, `--text-primary` |

## Responsive Breakpoints

| Breakpoint | Width | Layout Strategy |
|------------|-------|-----------------|
| Desktop | ≥ 1280px | Full-screen centered |
| Tablet | 768px - 1279px | Full-screen centered |
| Mobile | < 768px | Scrollable content |

## Accessibility Features

| Feature | Implementation |
|---------|----------------|
| Keyboard navigation | Tab order, Enter/Escape handlers |
| Focus states | `focus-visible` CSS selector |
| Screen reader | ARIA labels on all interactive elements |
| Reduced motion | `prefers-reduced-motion` media query |
| Color contrast | 4.5:1 minimum ratio |

## Security Boundaries

| Boundary | Protection |
|----------|------------|
| API Keys | Never stored in plain text, never logged |
| Service Tokens | Stored in secure Windows vault (via Tauri plugin) |
| Config Files | TOML format, never exposed to renderer |
| Browser Storage | LocalStorage encrypted at rest (OS provided) |

## Performance Targets

| Metric | Target |
|--------|--------|
| Splash screen appearance | < 100ms from app launch |
| Logo animation | 60 FPS |
| Onboarding step transition | < 100ms |
| Folder picker open | < 200ms |
| Provider list load | < 500ms |
| Connection test | < 2s (network dependent) |
| Full onboarding flow | < 5 minutes |

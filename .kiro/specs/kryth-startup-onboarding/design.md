# Technical Design: KRYTH Startup & Onboarding

## Overview

This design document describes the technical implementation of the startup splash screen and first-launch onboarding experience for KRYTH Desktop. The implementation preserves the existing Tauri 2 + React + TypeScript architecture and integrates with the existing Python bridge runtime.

## Architecture

The startup and onboarding experience is implemented as a **React component layer** that overlays the main application shell until configuration is complete.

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

### Key Design Decisions

| Decision | Rationale |
|----------|-----------|
| React splash screen (not native) | Reuses existing rendering engine; avoids native window flickering |
| localStorage for state | Fast, persistent, available before bridge connection |
| Bridge for onboarding completion | Ensures cross-launch consistency |
| Optional steps | Allows user to continue without configuring optional features |
| Real connection tests | Prevents user from entering invalid credentials |

### Key Principles

1. **No Duplicate Storage** - Reuse existing configuration storage (user config and project config)
2. **Native Integration** - Use existing Tauri commands and Python bridge APIs
3. **Lightweight Startup** - Splash screen appears immediately, disappears when initialization completes
4. **Graceful Degradation** - Onboarding steps are optional where appropriate
5. **Security First** - API keys never stored in plain text, credentials use secure Windows storage

## Components and Interfaces

### Component Specifications

#### `KrythSplashScreen` (new)
- **Purpose**: Display branded startup screen before main application loads
- **Responsibilities**:
  - Show KRYTH logo with animation
  - Display meaningful initialization status
  - Handle startup errors gracefully
  - Transition to main application or onboarding
- **Inputs**: `showLogo: boolean`, `status: StartupStatus`, `onComplete: () => void`
- **Outputs**: N/A
- **State Ownership**: Component-local
- **Dependencies**: `KrythLogoAnimation`, `StartupStatus`, `theme.ts`
- **Interactions**: Clickable retry on error; hidden by default via CSS
- **Responsive Behavior**: Full-screen overlay; centers content; adapts to reduced motion

#### `KrythLogoAnimation` (new)
- **Purpose**: Animated display of official KRYTH logo
- **Responsibilities**:
  - Soft opacity transition on mount
  - Gentle scale transition (1.05 → 1.0)
  - Subtle breathing effect while running
  - Respect reduced motion preference
- **Inputs**: `size: "small" | "medium" | "large"`, `animate: boolean`
- **Outputs**: N/A
- **State Ownership**: Component-local (animation state)
- **Dependencies**: `motion` library (already in dependencies), `kryth-logo.png`
- **Interactions**: None (passive)
- **Responsive Behavior**: Scales with container; maintains aspect ratio

#### `StartupStatus` (new)
- **Purpose**: Display meaningful initialization status
- **Responsibilities**:
  - Show "Initializing KRYTH" when bridge starts
  - Show "Loading configuration" when config loads
  - Show "Restoring workspace" when workspace loads
  - Show "Preparing agent runtime" when bridge is ready
  - Show "Ready" when complete
- **Inputs**: `status: string` (from Rust bridge lifecycle events)
- **Outputs**: N/A
- **State Ownership**: Component-local
- **Dependencies**: `theme.ts` for color tokens
- **Interactions**: None (read-only)
- **Responsive Behavior**: Small text in bottom-right; wraps if too long

#### `OnboardingShell` (new)
- **Purpose**: Container for onboarding steps with navigation
- **Responsibilities**:
  - Display step progress indicator
  - Handle forward/back navigation
  - Preserve step state when navigating backward
  - Validate steps before advancing
- **Inputs**: `steps: OnboardingStep[]`, `currentStep: number`, `onStepChange: (n: number) => void`
- **Outputs**: Current step state
- **State Ownership**: Parent `KrythApp` component
- **Dependencies**: `OnboardingProgress`, `theme.ts`
- **Interactions**: User navigation (Back/Next), keyboard navigation
- **Responsive Behavior**: Stack steps vertically on narrow windows; maintain buttons accessible

#### `WelcomeStep` (new)
- **Purpose**: First onboarding screen
- **Responsibilities**:
  - Display KRYTH branding and tagline
  - Provide "Get Started" and "Continue to KRYTH" buttons
  - Check for existing configuration to enable "Continue"
- **Inputs**: `hasConfig: boolean`, `onGetStarted: () => void`, `onContinue: () => void`
- **Outputs**: Navigation event
- **State Ownership**: Component-local
- **Dependencies**: `theme.ts`, `KrythLogo`
- **Interactions**: Button clicks
- **Responsive Behavior**: Center content; maintain spacing at small sizes

#### `WorkspaceStep` (new)
- **Purpose**: Configure workspace directory
- **Responsibilities**:
  - Open native Windows folder picker
  - Validate directory exists and is accessible
  - Display recent workspaces
  - Allow skip with explanation
- **Inputs**: `currentPath: string`, `recentPaths: string[]`, `onChange: (path: string) => void`
- **Outputs**: Path selection event
- **State Ownership**: Parent `OnboardingShell`
- **Dependencies**: `krythNative.pickDirectory`, `theme.ts`
- **Interactions**: Browse button, folder picker dialog, recent workspace selection
- **Responsive Behavior**: Scroll recent workspaces; truncate long paths

#### `ProviderStep` (new)
- **Purpose**: Configure AI provider and model
- **Responsibilities**:
  - Display available providers from registry
  - Show provider-specific configuration fields
  - Test connection with real API call
  - Store credentials securely
- **Inputs**: `providers: KrythProviderInfo[]`, `activeProvider: string`, `activeModel: string`, `onProviderChange: (p: string) => void`
- **Outputs**: Provider/model selection
- **State Ownership**: Parent `OnboardingShell`
- **Dependencies**: `krythClient.listProviders()`, `krythClient.testConnection()`, `theme.ts`
- **Interactions**: Provider selection, API key input, test connection button
- **Responsive Behavior**: Expandable configuration for different providers

#### `PreferencesStep` (new)
- **Purpose**: Configure essential preferences
- **Responsibilities**:
  - Theme selection (Light/Dark/System)
  - Startup behavior (restore workspace, start with last project, empty workspace)
- **Inputs**: `themeMode: ThemeMode`, `startupBehavior: string`, `onChange: (config: Partial<Preferences>) => void`
- **Outputs**: Preferences update
- **State Ownership**: Parent `OnboardingShell`
- **Dependencies**: `theme.ts`, `setThemeMode()`, `theme-init.js`
- **Interactions**: Theme toggle, startup behavior radio
- **Responsive Behavior**: Two-column grid; stacks on narrow screens

#### `CompletionStep` (new)
- **Purpose**: Review setup summary and finish
- **Responsibilities**:
  - Display compact setup summary
  - Show missing optional configuration
  - Persist configuration
  - Mark onboarding complete
  - Transition to main application
- **Inputs**: `workspaceConfig: string | null`, `providerConfig: ProviderConfig | null`, `preferences: Preferences`
- **Outputs**: Finish event
- **State Ownership**: Component-local
- **Dependencies**: `krythClient.completeOnboarding()`, `theme.ts`
- **Interactions**: Back, Finish Setup
- **Responsive Behavior**: Card-based layout; scrolls if content exceeds height

#### `ProviderSetup` (new)
- **Purpose**: Provider configuration form (reusable)
- **Responsibilities**:
  - Display provider-specific fields
  - Validate required fields
  - Mask/Unmask API keys
- **Inputs**: `providerType: string`, `config: Record<string, string>`, `onChange: (field: string, value: string) => void`
- **Outputs**: Configuration update
- **State Ownership**: Parent `ProviderStep`
- **Dependencies**: `theme.ts`
- **Interactions**: Input fields, show/hide password
- **Responsive Behavior**: Full-width inputs on narrow screens

#### `ConnectionStatus` (new)
- **Purpose**: Real-time connection test feedback
- **Responsibilities**:
  - Show "Connecting" during test
  - Show "Connected" on success
  - Show specific error messages
- **Inputs**: `status: "idle" | "connecting" | "connected" | "error"`, `error?: string`
- **Outputs**: N/A
- **State Ownership**: Component-local
- **Dependencies**: `theme.ts` status colors
- **Interactions**: Test connection button
- **Responsive Behavior**: Inline status; doesn't break layout

## Data Models

### Onboarding State

```typescript
interface OnboardingState {
  completed: boolean;              // Has onboarding been completed?
  version: number;                 // Schema version for migrations
  currentStep: string | null;      // Current step during incomplete setup
  workspaceConfigured: boolean;    // Has workspace been selected?
  modelConfigured: boolean;        // Has AI model been configured?
  completedAt?: string;            // ISO timestamp of completion
}
```

### Storage Location

- **Primary**: `localStorage` (browser storage)
- **Backup**: `kryth-bridge` Python bridge (via `complete_onboarding` command)

**Rationale**: `localStorage` is persistent, fast, and available before bridge connection. The Python bridge stores a flag to ensure cross-launch consistency.

### State Loading Sequence

1. **Index.html loads** → `theme-init.js` runs → reads `kryth_theme` from `localStorage`
2. **React bootstrap** → `KrythApp` initializes → checks `localStorage.getItem("kryth.onboarding")`
3. **If no onboarding key exists** → Treat as first launch → show welcome
4. **If key exists with `completed: false`** → Resume interrupted setup
5. **If key exists with `completed: true`** → Skip onboarding → proceed to startup

### State Persistence

```typescript
// Save onboarding state
function saveOnboardingState(state: OnboardingState): void {
  window.localStorage.setItem("kryth.onboarding", JSON.stringify(state));
}

// Complete onboarding
async function completeOnboarding(): Promise<void> {
  saveOnboardingState({ ...state, completed: true, completedAt: new Date().toISOString() });
  await krythClient.completeOnboarding(); // Notify Python bridge
}
```

### Migration Strategy

```typescript
function migrateOnboardingState(raw: string): OnboardingState {
  const parsed = JSON.parse(raw);
  if (parsed.version === 1) return parsed;
  // Future migrations: transform old schema to new
  return { ...parsed, version: 1 };
}
```

## Service Interactions

### Tauri Commands Used

| Command | Purpose | Rust Implementation |
|---------|---------|---------------------|
| `get_default_workspace` | Detect default workspace | `detect_workspace_root()` |
| `start_bridge` | Launch Python bridge | `start_bridge_inner()` |
| `get_bridge_status` | Check bridge health | `get_bridge_status()` |
| `bridge_connect` | Connect to bridge WebSocket | `bridge_connect()` |
| `get_onboarding_state` | Check onboarding status | `_handle_get_onboarding_state()` |
| `complete_onboarding` | Mark onboarding done | `_handle_complete_onboarding()` |

### Python Bridge Endpoints Used

| Endpoint | Purpose | Existing Implementation |
|----------|---------|------------------------|
| `/health` | Bridge health check | `SidecarManager.check_health()` |
| `get_onboarding_state` | Check if onboarding complete | `_handle_get_onboarding_state()` |
| `complete_onboarding` | Mark onboarding complete | `_handle_complete_onboarding()` |

### React Service Layer Methods

| Method | Purpose | Implementation |
|--------|---------|----------------|
| `krythNative.pickDirectory()` | Windows folder picker | Uses `@tauri-apps/plugin-dialog` |
| `krythNative.getDefaultWorkspace()` | Get default workspace | `invoke("get_default_workspace")` |
| `krythClient.listProviders()` | Get provider registry | Bridge `list_providers` command |
| `krythClient.testConnection()` | Test provider connection | Bridge `test_connection` command |
| `krythClient.listSessions()` | Get recent sessions | Bridge `list_sessions` command |

## Error Handling

### Startup Error Scenarios

| Scenario | Error State | Recovery Action |
|----------|-------------|-----------------|
| Bridge fails to start | `connectionError: string` | Show retry button on splash |
| Workspace path invalid | `cwd` empty | Show workspace step with error |
| Provider configuration invalid | `provider` empty | Show provider step with error |
| API key authentication fails | `error: "Authentication failed"` | Show provider setup with error message |
| Network unreachable | `error: "Network error"` | Show provider setup with network error |

### Onboarding Recovery

| Scenario | User Action | System Behavior |
|----------|-------------|-----------------|
| Close during setup | Reopen app | Resume from `currentStep` |
| Cancel folder picker | Continue | Keep current workspace |
| Cancel provider setup | Skip | Allow proceeding without provider |
| Invalid API key | Retry | Show error, keep form state |

## Security Considerations

### API Key Handling

```typescript
// NEVER store in plain text
const api_key = document.querySelector("#api-key").value;

// Store in secure Windows storage via Tauri
await invoke("secure_store_set", {
  key: `provider_${provider}_api_key`,
  value: api_key,
});
```

### Credential Storage Pattern

1. **UI**: Masked input field (shows dots)
2. **Toggle**: Show/hide button
3. **Transmission**: Sent to bridge for connection test
4. **Storage**: Secure Windows vault (via Tauri plugin if available)
5. **Persistence**: Only store provider name and model name in `localStorage`

### Never Exposed

- API keys in logs
- API keys in frontend debug output
- API keys in plain-text configuration files
- Service tokens in localStorage

## Testing Strategy

### Unit Tests

| Component | Test Cases |
|-----------|------------|
| `KrythLogoAnimation` | Animation starts, respects reduced motion, doesn't animate when disabled |
| `WelcomeStep` | Shows Get Started, shows Continue when config exists |
| `WorkspaceStep` | Opens folder picker, validates path, handles cancel |
| `ProviderStep` | Lists providers, tests connection, shows errors |
| `PreferencesStep` | Changes theme immediately, persists preference |

### Integration Tests

| Scenario | Steps |
|----------|-------|
| First launch | Start app → Welcome → Workspace → Provider → Preferences → Finish → Verify config |
| Resume interrupted | Start app → Show in-progress step → Complete remaining → Verify config |
| Skip provider | Start app → Skip provider → Main app → Settings to configure |
| Invalid workspace | Browse → Select invalid path → Show error → Browse again → Select valid path |
| Cancel folder picker | Browse → Cancel → Keep current workspace → Continue |

### Manual Verification Checklist

- [ ] Splash screen appears immediately on launch
- [ ] Logo animation is subtle and elegant
- [ ] Status indicators show real initialization state
- [ ] Onboarding appears only on first launch
- [ ] Workspace folder picker opens native Windows dialog
- [ ] Provider connection test makes real API call
- [ ] Theme change is immediate and persists
- [ ] Back navigation preserves form state
- [ ] Completion persists and skips onboarding on restart
- [ ] Reduced motion disables animations
- [ ] All keyboard navigation works
- [ ] All focus states are visible

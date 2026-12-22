# Memory & Shadow-Git Checkpoints

```mermaid
flowchart LR
    subgraph Memory["Verified Key-Value Memory"]
        MW["memory.write / delete"] --> VA["Key & Path Validation"]
        VA --> STORE["Atomic Local Store"]
        STORE --> VER["Read-After-Write / Read-After-Delete Check"]
    end

    subgraph Checkpoints["Shadow-Git Checkpoints"]
        SNAP["Pre/Post Task Snapshot"] --> SG["Isolated Shadow Git State"]
        SG --> LIST["Checkpoint List UI"]
        LIST --> REW["Inspect & Rewind"]
    end
```

- Both memory operations and checkpoints stay local to the workspace and never leak secrets into frontend state.

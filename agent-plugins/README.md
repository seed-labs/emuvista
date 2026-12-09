# EmuVista DSH plugins

This directory contains reusable DeepSeek Harness (DSH) plugin sources for future integrations. Each package declares its own dependencies.

| Package | Capabilities |
| --- | --- |
| `cloud-client` | Authenticate to Cloud Drive, manage and share files, and recover deleted items or previous versions. |
| `chat-client` | Sign in to Tinode, read conversations, and send messages. |
| `claw` | Observe incoming Cloud shares and file ETag changes, track items that need attention, and wake agents to handle events. |
| `soul` | Maintain resident profiles, memories, reflections, and intentions. Schedule rest and wake times. |

E99 uses the AgentService resident application, with installed services'
Python `ToolPackage` exports and shared resident tools. [DSH resident guide](../services/AgentService/DshAgentServer/README.md)

# Features & Team Responsibilities

- Generate the smallest browser demo using FastAPI, one HTML page, and in-memory data.
- Implement one core business workflow with explicit local simulations.
- Require at least 10 meaningful pytest cases and an actual pass rate of at least 80%.

Struck-through items are implemented. Final integration with the team's generation and testing agents remains open.

## Person 1 — Interface & Delivery

- ~~Build a GUI for requirement text entry and file upload.~~
- ~~Show task progress, agent activity, and MCP calls.~~
- ~~Display generated code, tests, results, and model usage.~~
- ~~Download the project ZIP and usage JSON.~~
- ~~Add Docker Compose startup and setup instructions.~~
- ~~Document the frontend structure, features, and API integration.~~
- Verify frontend functionality with the running backend.
- Assemble the demo MP4, report PDF, repository ZIP, and peer review submission with team input.

Frontend implementation is complete, but full integration testing is still pending.

See [Frontend Documentation](frontend.md) for implementation details and testing status.

## Person 2 — Workflow & Models

- ~~Select and register the course application with the team.~~
- ~~Build the requirements agent with requirement IDs and acceptance criteria.~~
- ~~Build the MCP host and clients using Streamable HTTP.~~
- ~~Coordinate analysis, generation, testing, and limited repair attempts.~~
- ~~Define shared schemas for tasks, requirements, artifacts, results, and usage.~~
- ~~Provide a shared model client with environment-based credentials.~~
- ~~Track actual usage by model and export `{model: {numApiCalls, totalTokens}}`.~~
- ~~Provide backend endpoints for submission, upload, progress, results, and downloads.~~

## Person 3 — Code Generation

- Build the generation agent and its MCP server.
- Generate runnable Python code from structured requirements.
- Include dependencies, configuration examples, and run instructions.
- Map requirements to implementation files.
- Repair code using test feedback while preserving existing tests.
- Return project files for preview and download.
- Add service tests and a standalone smoke check.

## Person 4 — Testing & Execution

- Build the testing agent and its MCP server.
- Generate at least 10 meaningful pytest cases covering requirements and edge cases.
- Map requirements to tests and provide a test runner script.
- Run generated projects in isolation with execution limits.
- Report passed, failed, skipped, and errored tests, logs, and actual pass rate; target at least 80%.
- Return failure details for code repair.
- Add service tests and a standalone smoke check.

## Shared Integration

- Agree on shared schemas before connecting services.
- Keep generated files inside each task workspace and handle service failures clearly.
- Verify the full workflow with real MCP calls and model usage.
- Contribute architecture notes, demo evidence, and report content for each work area.
- Confirm course report requirements and complete a clean-environment run before submission.

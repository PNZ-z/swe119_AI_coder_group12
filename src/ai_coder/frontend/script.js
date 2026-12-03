
/*
Name: Danielle Ligasan
Student ID: #49645243
Person 1 - Interface and Delivery
Purpose: Connect the GUI to the AI Coder backend.
*/

// Store the current task ID
let taskId = null;

// Access HTML elements by their IDs
const $ = (id) => document.getElementById(id);

const generateButton = $("generate-button");
const projectButton = $("download-project");
const usageButton = $("download-usage");
const fileInput = $("requirements-file");
const descriptionInput = $("description");

const fileHint = "Accepted files: TXT or MD. Maximum 64 KiB.";

const terminalStatuses = [
    "completed",
    "failed",
    "interrupted"
];

// Send requests to the backend
async function apiRequest(path, options = {}) {
    const response = await fetch(path, options);

    if (!response.ok) {
        const error = await response.json().catch(() => ({}));

        throw new Error(errorMessage(error, response));
    }

    return response.json();
}

// Turn an error response body into readable text
function errorMessage(error, response) {
    if (typeof error.detail === "string") return error.detail;

    if (Array.isArray(error.detail)) {
        return error.detail.map(item => item.msg || JSON.stringify(item)).join("; ");
    }

    return error.detail
        ? JSON.stringify(error.detail)
        : `${response.status} ${response.statusText}`.trim();
}

// Check whether the backend is running
async function checkConnection() {
    try {
        const health = await apiRequest("/health");
        $("mode").textContent = health.mode.toUpperCase() + " Mode";
    } catch {
        $("mode").textContent = "Not connected";
    }
}

// Display errors to the user
function showError(message) {
    $("error-message").textContent = message;
}

// Display structured information
function displayJSON(id, data) {
    $(id).textContent = data == null
        ? "Not available yet"
        : JSON.stringify(data, null, 2);
}

// Build a table from header labels and rows of cell values
function makeTable(headers, rows) {
    const table = document.createElement("table");
    const head = table.createTHead().insertRow();

    for (const label of headers) {
        const cell = document.createElement("th");
        cell.textContent = label;
        head.appendChild(cell);
    }

    const body = table.createTBody();

    for (const row of rows) {
        const tableRow = body.insertRow();

        for (const value of row) {
            tableRow.insertCell().textContent = value;
        }
    }

    return table;
}

function makeElement(tag, text, className) {
    const element = document.createElement(tag);
    element.textContent = text;
    if (className) element.className = className;
    return element;
}

function formatTokens(value) {
    return value == null ? "unknown" : value.toLocaleString();
}

// Render model usage as a readable report
function renderUsage(complete, entries) {
    const report = $("usage-report");
    report.replaceChildren();

    if (!Array.isArray(entries)) {
        report.appendChild(makeElement("p", "Not available yet"));
        return;
    }

    // Count each provider call once, as the usage export does
    const calls = [];
    const seen = new Set();

    for (const entry of entries) {
        for (const call of entry.usage?.calls || []) {
            if (seen.has(call.call_id)) continue;
            seen.add(call.call_id);
            calls.push(call);
        }
    }

    const incomplete = !complete || entries.some(entry => !entry.usage?.complete);

    report.appendChild(makeElement(
        "p",
        incomplete
            ? "Usage is incomplete: some operations did not report model usage, "
              + "or some token counts are unknown."
              + (calls.length ? " Totals below are lower bounds." : "")
            : "Usage is complete for every operation.",
        incomplete ? "usage-note warning" : "usage-note"
    ));

    if (calls.length === 0) {
        report.appendChild(makeElement(
            "p",
            "No model calls were recorded for this task."
        ));
        return;
    }

    // Totals per model
    const models = new Map();

    for (const call of calls) {
        const model = models.get(call.model)
            || { calls: 0, failed: 0, tokens: 0, unknown: 0 };

        model.calls += 1;
        if (call.status === "failed") model.failed += 1;

        if (call.total_tokens == null) {
            model.unknown += 1;
        } else {
            model.tokens += call.total_tokens;
        }

        models.set(call.model, model);
    }

    report.appendChild(makeElement("h4", "Totals per model"));
    report.appendChild(makeTable(
        ["Model", "API calls", "Failed", "Total tokens"],
        [...models].map(([name, model]) => [
            name,
            model.calls,
            model.failed,
            model.tokens.toLocaleString()
                + (model.unknown ? ` (+${model.unknown} unknown)` : "")
        ])
    ));

    // Calls per agent
    const agents = ["requirements", "generation", "testing"];
    const agentRows = [];

    for (const agent of agents) {
        const agentCalls = calls.filter(call => call.agent === agent);
        if (agentCalls.length === 0) continue;

        const modelNames = [...new Set(agentCalls.map(call => call.model))];
        const known = agentCalls.filter(call => call.total_tokens != null);

        agentRows.push([
            agent,
            modelNames.join(", "),
            agentCalls.length,
            agentCalls.filter(call => call.status === "succeeded").length,
            agentCalls.filter(call => call.status === "failed").length,
            known.reduce((sum, call) => sum + call.total_tokens, 0).toLocaleString()
                + (known.length < agentCalls.length ? " (partial)" : "")
        ]);
    }

    report.appendChild(makeElement("h4", "Calls per agent"));
    report.appendChild(makeTable(
        ["Agent", "Model", "Calls", "Succeeded", "Failed", "Total tokens"],
        agentRows
    ));

    // Calls grouped by operation
    report.appendChild(makeElement("h4", "Calls per operation"));

    entries.forEach((entry, index) => {
        const operationCalls = entry.usage?.calls || [];
        const label = `Operation ${index + 1} (${String(entry.operation_id).slice(0, 8)})`
            + (entry.usage?.complete ? "" : " — usage incomplete");

        report.appendChild(makeElement("h5", label));

        if (operationCalls.length === 0) {
            report.appendChild(makeElement("p", "No model calls reported."));
            return;
        }

        report.appendChild(makeTable(
            ["Agent", "Model", "Status", "Total tokens"],
            operationCalls.map(call => [
                call.agent,
                call.model,
                call.status,
                formatTokens(call.total_tokens)
            ])
        ));
    });
}

// Display generated files and their contents
function displayFiles(id, bundle) {
    if (!bundle || !bundle.files) {
        $(id).textContent = "Not available yet";
        return;
    }

    $(id).textContent = bundle.files.map(file =>
        `--- ${file.path} ---\n\n${file.content}`
    ).join("\n\n");
}

// Display generated results
function renderResult(result) {
    if (!result) return;

    displayJSON("requirements-output", result.requirements);
    displayFiles("code-output", result.application);
    displayFiles("tests-output", result.tests);
    displayJSON("mcp-output", result.mcp_calls);

    displayJSON("usage-output", result.usage_events ? {
        complete: result.usage_complete,
        events: result.usage_events
    } : null);

    renderUsage(result.usage_complete, result.usage_events);

    const outcome = result.test_outcome;

    $("total-tests").textContent = outcome?.total ?? "—";
    $("passed-tests").textContent = outcome?.passed ?? "—";

    $("pass-rate").textContent = outcome
        ? (outcome.pass_rate * 100).toFixed(1) + "%"
        : "—";

    displayJSON(
        "execution-output",
        outcome || result.runner_error
    );

    if (outcome) {
        if (outcome.simulated) {
            $("delivery-status").textContent =
                "Simulated results — not a real test run.";
        } else if (outcome.delivery_gate_met) {
            $("delivery-status").textContent =
                "Delivery requirements met.";
        } else {
            $("delivery-status").textContent =
                "Delivery requirements not met.";
        }
    } else {
        $("delivery-status").textContent = "";
    }

    if (result.error) {
        showError(result.error);
    }
}

// Update the task progress and agent activity
function renderTask(task) {
    $("mode").textContent = task.mode.toUpperCase() + " Mode";

    $("task-status").textContent =
        "Status: " + task.status.toUpperCase();

    const log = $("activity-log");
    log.replaceChildren();

    for (const event of task.events || []) {
        const item = document.createElement("li");

        item.textContent =
            `[${event.transport}] ${event.stage}: ${event.message}`;

        log.appendChild(item);
    }

    renderResult(task.result);
}

// Poll the backend every two seconds
async function pollTask(id) {
    while (true) {
        const task = await apiRequest(`/tasks/${id}`);

        renderTask(task);

        if (terminalStatuses.includes(task.status)) {
            const result = await apiRequest(`/tasks/${id}/result`);

            renderResult(result);

            projectButton.disabled = !result.application;
            usageButton.disabled = false;

            return;
        }

        await new Promise(resolve => setTimeout(resolve, 2000));
    }
}

function formatSize(bytes) {
    return bytes < 1024 ? `${bytes} B` : `${(bytes / 1024).toFixed(1)} KiB`;
}

// Switch between typed requirements and an uploaded file
function updateInputMode() {
    const file = fileInput.files[0];

    $("selected-file").hidden = !file;
    $("selected-file-name").textContent = file
        ? `Using file: ${file.name} (${formatSize(file.size)})`
        : "";

    // While a file is selected it replaces the typed description
    descriptionInput.disabled = Boolean(file);

    $("input-hint").textContent = file
        ? "The uploaded file will be used. Remove it to type requirements instead."
        : fileHint;
}

// Clear the uploaded file and return to the typed description
function removeFile() {
    fileInput.value = "";
    updateInputMode();
    showError("");
    descriptionInput.focus();
}

// Submit text requirements or an uploaded file
async function generateApplication() {
    // The file, when selected, is the active input; otherwise the text is
    const file = fileInput.files[0];
    const description = file ? "" : descriptionInput.value.trim();

    showError("");

    if (!description && !file) {
        showError("Please enter requirements or upload a file.");
        return;
    }

    if (description.length > 20000) {
        showError("Requirements cannot exceed 20,000 characters.");
        return;
    }

    if (file) {
        if (!/\.(txt|md)$/i.test(file.name)) {
            showError("Please upload a TXT or MD file.");
            return;
        }

        if (file.size > 65536) {
            showError("The file must be smaller than or equal to 64 KiB.");
            return;
        }
    }

    generateButton.disabled = true;
    generateButton.textContent = "Generating...";
    projectButton.disabled = true;
    usageButton.disabled = true;

    taskId = null;

    $("activity-log").replaceChildren();
    $("task-status").textContent = "Submitting requirements...";

    renderResult({});

    try {
        let task;

        if (file) {
            const formData = new FormData();
            formData.append("file", file);

            task = await apiRequest("/tasks/upload", {
                method: "POST",
                body: formData
            });
        } else {
            task = await apiRequest("/tasks", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify({ description })
            });
        }

        taskId = task.task_id;

        renderTask(task);

        await pollTask(taskId);

    } catch (error) {
        showError(error.message);
        $("task-status").textContent = "Request or connection error";
    } finally {
        generateButton.disabled = false;
        generateButton.textContent = "Generate Application";
    }
}

// Download a generated artifact
async function downloadArtifact(type, extension) {
    if (!taskId) return;

    try {
        const response = await fetch(`/tasks/${taskId}/${type}`);

        if (!response.ok) {
            const error = await response.json().catch(() => ({}));
            throw new Error(errorMessage(error, response) || "Download failed.");
        }

        const blob = await response.blob();
        const url = URL.createObjectURL(blob);

        const link = document.createElement("a");
        link.href = url;
        link.download = `${taskId}-${type}.${extension}`;

        document.body.appendChild(link);
        link.click();
        link.remove();

        setTimeout(() => URL.revokeObjectURL(url), 1000);

    } catch (error) {
        showError(error.message);
    }
}

// Connect buttons to their functions
generateButton.addEventListener("click", generateApplication);
fileInput.addEventListener("change", updateInputMode);
$("remove-file").addEventListener("click", removeFile);

projectButton.addEventListener("click", () => {
    downloadArtifact("project", "zip");
});

usageButton.addEventListener("click", () => {
    downloadArtifact("usage", "json");
});

// Check the backend when the page opens
updateInputMode();
checkConnection();

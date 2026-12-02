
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

        const message = typeof error.detail === "string"
            ? error.detail
            : JSON.stringify(error.detail || response.statusText);

        throw new Error(message);
    }

    return response.json();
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

    displayJSON("usage-output", {
        complete: result.usage_complete,
        events: result.usage_events
    });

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

// Submit text requirements or an uploaded file
async function generateApplication() {
    const description = $("description").value.trim();
    const file = $("requirements-file").files[0];

    showError("");

    if (!description && !file) {
        showError("Please enter requirements or upload a file.");
        return;
    }

    if (description && file) {
        showError("Please use either text or a file, not both.");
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
            throw new Error(error.detail || "Download failed.");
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

projectButton.addEventListener("click", () => {
    downloadArtifact("project", "zip");
});

usageButton.addEventListener("click", () => {
    downloadArtifact("usage", "json");
});

// Check the backend when the page opens
checkConnection();

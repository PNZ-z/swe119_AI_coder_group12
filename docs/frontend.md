# Frontend Documentation

## Overview

The purpose of the frontend is to make it easier for users to interact with our AI Coder application without having to use the terminal. Users can enter their requirements, follow the progress of the agents, view the generated code and test results, and download their completed project.

The frontend was built using HTML, CSS, and JavaScript and connects to our FastAPI backend.

## File Structure

- `index.html` - Contains the structure and content of the webpage.
- `style.css` - Handles the layout, colors, buttons, and overall appearance.
- `script.js` - Handles user input, API requests, progress updates, results, and downloads.
- `backend/api.py` - Updated to serve the frontend through FastAPI.

The HTML, CSS, and JavaScript files are located in `src/ai_coder/frontend/`.

## Main Features

- Enter requirements manually or upload a TXT or MD file.
- Check for missing or invalid input before submitting.
- View the current task status and agent activity.
- View generated code and test cases.
- View the number of tests passed and the overall pass rate.
- View MCP calls and model usage.
- Download the generated project as a ZIP file and model usage as a JSON file.

## How to Use

1. Start the backend by following the project's setup instructions.
2. Open the application in a web browser using the backend URL.
3. Type in the application requirements or upload a requirements file.
4. Click "Generate Application."
5. Follow the progress as the agents work on the application.
6. Review the generated code, tests, and results.
7. Download the project ZIP and model usage JSON when available.

## Connecting to the Backend

The frontend uses JavaScript to send requests to the FastAPI backend. While the application is being generated, the frontend checks the task status every two seconds and updates the page so the user can follow its progress.

The following API endpoints are used:

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | /health | Check if the backend is running |
| POST | /tasks | Submit written requirements |
| POST | /tasks/upload | Submit a requirements file |
| GET | /tasks/{task_id} | Check task progress |
| GET | /tasks/{task_id}/result | Get the final results |
| GET | /tasks/{task_id}/project | Download the project ZIP |
| GET | /tasks/{task_id}/usage | Download the model usage JSON |

## Testing

### Completed

- Opened and previewed the frontend in a web browser.
- Checked that the HTML, CSS, and JavaScript work together.
- Tested the error message when no requirements are entered.
- Checked the modified Python file for syntax errors.

### Still Needs Testing

- Connection between the frontend and backend.
- Submitting requirements through text and file uploads.
- Displaying actual agent activity and MCP calls.
- Generating and testing the QuickDelivery application.
- Downloading the project ZIP and usage JSON.
- Verifying actual Gemini model usage.
- Meeting the project requirement of at least 10 meaningful pytest cases and an actual pass rate of at least 80%.

## Current Issues

During development, I ran into an issue installing cryptography and OpenSSL on my Intel Mac. Because of this, I was able to develop and preview the frontend, but I could not fully test it with the running backend.

The frontend implementation has been pushed to GitHub for the team to review and test together.

## Contribution

Danielle Ligasan - Person 1 (Interface & Delivery)

Responsible for developing the frontend, connecting the GUI to the backend API, and helping prepare the final project deliverables.

# TachyonPulse - Frontend Data Flow Diagram (DFD)

## 1. Introduction

The Data Flow Diagram (DFD) represents how data moves through the frontend of the TachyonPulse dashboard. It explains how users interact with the dashboard, how the frontend communicates with the Backend / Profiler Service, and how information is processed, stored, and displayed.

This documentation focuses only on the frontend architecture and its data flow.

## 2. External Entities

The frontend interacts with three external entities:

- **User (Developer / SRE):** Uses the dashboard to navigate pages, select processes, view performance metrics, inspect flamegraphs, capture snapshots, and export reports.
- **Backend / Profiler Service:** Provides telemetry data, blocker events, profile samples, thread information, snapshots, process lists, and comparison results through WebSocket and REST communication.
- **Browser Storage (localStorage):** Stores user interface preferences, including the selected theme and sidebar state.

## 3. Frontend Processes

The DFD contains eleven main frontend processes:

1. **Navigation and Routing (1.0):** Handles dashboard navigation, page selection, titles, and breadcrumbs using showPage.
2. **Process Selection and Attach (2.0):** Allows users to select a process and connect to the profiler using onPidChange and doAttach.
3. **Receive and Store Live Stream (3.0):** Receives live telemetry, updates the telemetry buffer, and controls streaming using tickUpdate and toggleStream.
4. **Render KPIs and Charts (4.0):** Processes performance data and displays KPI cards, latency charts, and overhead charts.
5. **Blocker Display and Threshold Filter (5.0):** Displays blocker information and filters results according to the selected threshold.
6. **Flamegraph Visualization (6.0):** Builds and displays flamegraphs with search, zoom, and visualization modes.
7. **Differential View (7.0):** Displays differences between profiling results using a comparison table.
8. **Thread and Task Inspector (8.0):** Displays thread and task details for inspection.
9. **Snapshot Viewer (9.0):** Captures, stores, selects, copies, and downloads snapshots.
10. **Fault Simulator Controls (10.0):** Provides controls to trigger and clear simulated faults.
11. **Report Export (11.0):** Generates and exports profiling reports.

## 4. Frontend Data Stores

The frontend uses five in-browser data stores:

- **D1 - Telemetry Buffer:** Stores the latest 20 telemetry points.
- **D2 - Blocker List:** Stores received blocker records.
- **D3 - Snapshot List:** Stores captured snapshot records.
- **D4 - Process List:** Stores available process IDs and process names.
- **D5 - UI State:** Stores interface state such as selected process, threshold, flamegraph mode, streaming status, active faults, and current page.

## 5. DFD Levels

### Level 0 - Context Diagram

Level 0 represents the complete TachyonPulse frontend as a single process. It shows the overall interaction between the user, frontend dashboard, backend profiler service, and browser storage.

### Level 1 - Decomposition Diagram

Level 1 divides the frontend into eleven individual processes (1.0 to 11.0) and five internal data stores (D1 to D5). It explains how data moves between different frontend features and external entities.

### Level 2 - Detailed Process Diagrams

Level 2 provides a deeper explanation of two important processes:

- **Process 4.0:** Explains how telemetry data is processed and transformed into KPI cards and performance charts.
- **Process 6.0:** Explains how profiling samples are processed into flamegraph visualizations, including search, zoom, mode selection, and frame inspection.

## 6. Data Communication

The frontend communicates with the Backend / Profiler Service using WebSocket and REST interfaces. The live telemetry stream is updated at a two-second cadence. Users can interact with the dashboard to select processes, change filters, inspect profiling information, capture snapshots, and request reports.

The frontend also reads and writes theme and sidebar preferences through browser localStorage.

## 7. Technologies Used

- HTML
- CSS
- JavaScript
- D3.js
- d3-flame-graph
- WebSocket
- REST APIs
- Browser localStorage

## 8. Purpose of the DFD

The purpose of this DFD is to provide a clear understanding of the frontend architecture, data movement, process interactions, and communication between the dashboard and external services. It also serves as a reference for frontend development, testing, debugging, and coordination with the backend team.

## 9. Reference Document

Detailed diagrams, data flow tables, process mappings, and implementation guidance are available in the accompanying TachyonPulse_Frontend_DFD.pdf document.

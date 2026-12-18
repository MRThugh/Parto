# Parto (پرتو) — Lightweight Desktop Image Editor

[![Version](https://img.shields.io/badge/version-0.3.1-blue.svg)](https://github.com/MRThugh/Parto)
[![Release Line](https://img.shields.io/badge/release%20line-v0.4.0-orange.svg)](https://github.com/MRThugh/Parto)
[![Python](https://img.shields.io/badge/python-3.10+-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![PySide6](https://img.shields.io/badge/GUI-PySide6%20%2F%20Qt-41CD52.svg?logo=qt&logoColor=white)](https://pypi.org/project/PySide6/)
[![Pillow](https://img.shields.io/badge/imaging-Pillow-blue.svg)](https://python-pillow.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

> **Parto** (*پرتو* — Ray / Beam of Light) is a fast, modern, and lightweight desktop image editor designed for daily image tasks without the bloat, slow startup, or visual clutter of heavyweight software.
>
> **Release Line:** v0.4.0 (Active Development — Localization Core & Architecture 2.0)  
> **Current Package Version:** v0.3.1 (Latest tagged package)

---

## Architectural Highlights

- **Action + Command + History Architecture 2.0 Finalization**:
  - Full consolidation and enforcement of the standard production pipeline: `User Interface -> Action Subsystem -> Controller / Facade -> Command Subsystem -> History Subsystem -> Domain Model`.
  - **Eliminated Snapshot Bypasses**: Removed legacy `create_snapshot()` and `record_operation()` bypasses from `LayersPanel`, routing continuous layer opacity through `ChangeLayerOpacityCommand` with seamless history coalescing.
  - **Isolated Layer Brush Strokes**: Replaced whole-document snapshots in `BrushDocumentAdapter` with layer-isolated state capturing (`before_image` and `after_image`), preserving byte-for-byte fidelity across Undo/Redo cycles without memory bloat.
  - **Encapsulated Transform History**: Replaced ad-hoc controller snapshots with encapsulated `TransformCommand`, ensuring state and dirty tracking remain strictly consistent.
  - **Standardized Invocation Paths**: Unified keyboard shortcuts and Command Palette invocations through `ActionManager` and authoritative `DocumentController` / `HistoryManager` pathways.
- **Modular Document Domain Subsystem (`parto/document/`)**:
  - Independent, engineering-grade domain architecture separating state, engines, persistence, transactions, and presentation.
  - **State Model (`DocumentState`)**: Authoritative container managing canvas dimensions, file path, modified tracking, and layer stack ownership.
  - **Engines (`DocumentEngine`, `TransformEngine`, `CompositingEngine`)**: Thin domain coordinators delegating to underlying image and geometry routines without duplicating image processing logic.
  - **Persistence (`DocumentStorageAdapter`)**: Decoupled file I/O handling format resolution, memory copying, and EXIF orientation normalization.
  - **History Integration (`TransactionCoordinator`)**: Deep snapshotting, strict equality comparison, and atomic undo/redo restoration.
  - **Controller & Facade (`DocumentController`, `Document`)**: High-level domain boundary providing reactive Qt signals (`document_changed`, `layer_selection_changed`, `modified_changed`) while ensuring the domain core remains GUI-independent.
  - **Full Backward Compatibility**: Seamless re-export shim via `parto/editor/document.py` and `EditorEngine`.
- **Contextual Brush Studio Architecture**:
  - Context-aware menu integration: Brush Studio is no longer exposed as a static global View menu item.
  - When the **Brush Tool (`B`)** is selected, a dedicated contextual **Brush menu** (`&Brush`) dynamically appears in the menu bar, revealing the Brush Studio dock and providing preset navigation (`Ctrl+Shift+B`), tip property focus (`Alt+B`), mode cycling (`Shift+B`), defaults reset (`Shift+F9`), and size/hardness controls.
  - Navigating to Move, Crop, or Eyedropper tools automatically withdraws the contextual menu and studio dock while strictly preserving all active brush settings (size, opacity, hardness, color palette, eraser mode).
- **Professional Brush Studio Subsystem (`parto/brush/`, `parto/ui/panels/brush/`)**:
  - Modular studio dock (`BrushStudioDock`) with live-rendered dab preview, current preset summary, and quick action drawer.
  - Interactive preset grid (`PresetGridWidget`) with live stroke thumbnails, search filtering, category tabs, right-click context menu, and single-preset JSON import/export.
  - 14 factory presets categorized across Basic, Pencil, Ink, Paint, Airbrush, Marker, Texture, and Eraser.
  - Tip properties with synced sliders and spinboxes: Size (1–500 px), Hardness (0–100%), Spacing (5–200%), Tip Rotation Angle (0–360°), and Tip Roundness (1–100%).
  - Dynamics modulation engine for Size, Opacity, Flow, and Angle targeting Pressure, Velocity, Tilt, and Random jitter.
  - Interactive Color management with live foreground and background chips, color swap (`X`), color reset (`D`), and 8-color quick palette swatches.
  - Anti-aliased stroke smoothing and scatter jitter controls.
- **Multi-Layer System (`parto/image/layers.py`)**:
  - Non-destructive RGBA layer stack with per-layer opacity, vector eye visibility toggles, duplication, reordering, and visibility-aware merge down operations.
  - Interactive Layers Panel (`F7`) with continuous opacity slider history coalescing (one undo step per drag gesture).
  - Panels closed by default on startup for maximum canvas workspace.
- **Live Non-Destructive Adjustments Panel (`F8`)**:
  - Real-time color tuning: Brightness, Contrast, Saturation, and Sharpness with live preview and "Hold to Compare Original" inspection.
- **Normalized, Zero-Conflict Keyboard Shortcuts**:
  - Fully audited and normalized keyboard shortcut registry managed via singleton `ShortcutManager`.
  - Searchable Shortcuts & Preferences dialog (`parto.ui.dialogs.shortcuts_dialog`) with real-time category filtering and collision-aware remapping.
  - Dynamic Command Palette (`Ctrl+K`).
- **Dynamic Theming & 200ms Crossfade Transitions**:
  - 5 curated palettes: **Dark**, **Light**, **Graphite**, **Midnight**, and **Nord**.
  - Smooth 200ms crossfade animation (`transition_theme`) using `QGraphicsOpacityEffect` and `QPropertyAnimation`.
- **Localization Core Subsystem (`parto/localization/`, [`docs/LOCALIZATION.md`](docs/LOCALIZATION.md))**:
  - Independent, UI-decoupled internationalization service managing runtime locale switching, catalog discovery, translation fallback chains, and layout direction synchronization.
  - Bundled factory catalogs for **English** (LTR) and **Persian / فارسی** (RTL), each with **449** translation entries (**458** recursively flattened JSON leaf string values) and 100% key parity.
  - Dynamic layout direction synchronization updating `QApplication.setLayoutDirection` and top-level windows (`Qt.LeftToRight` $\leftrightarrow$ `Qt.RightToLeft`).
  - Atomic runtime switching: validates candidate catalogs prior to commit, preserving previous valid locale and text direction if candidate validation fails.
  - Duplicate JSON key detection in `LanguageCatalogLoader` preventing silent overwrite, with directory-to-metadata identifier consistency verification.
  - Explicit persistence failure contract: default resilient mode (`strict_persistence=False`) keeps the active session in the new locale while displaying a notification toast; strict mode (`strict_persistence=True`) atomically rolls back locale and layout direction.
  - Subscriber and UI refresh isolation: exceptions in individual widget retranslation callbacks are isolated and recorded in diagnostics (`last_listener_failures`, `last_refresh_completed`) without aborting other subscribers.
  - Bilingual Intent response formatting via `format_intent_response()` for localized execution outcomes.
  - *Verification Status:* 449-entry EN/FA parity, zero placeholder mismatches, and 419 statically scanned AST keys verified across both catalogs. See [`docs/LOCALIZATION.md`](docs/LOCALIZATION.md) for full documentation.
- **Multi-Layer Bilingual Intent System & Command Assistant (`F6`, `parto/intent/`, [`INTENT_ARCHITECTURE.md`](INTENT_ARCHITECTURE.md))**:
  - 9-layer deterministic intent pipeline (`ConversationManager` -> `InputNormalizer` -> `IntentRecognizer` -> `ContextManager` -> `CapabilityRegistry` -> `ActionPlanner` -> `PermissionValidator` -> `ExecutionAdapter` -> `ResultVerifier`) supporting **English**, **Persian (فارسی)**, and mixed-language commands completely offline across **28** core typed `cap.*` capabilities.
  - Schema-versioned disk persistence (`JsonConversationRepository`, schema v2 with v0/v1 migration, atomic `mkstemp`+`fsync`+`os.replace`, `.bak` recovery, and session Rename/Delete controls), semantic DAG planning with topological ordering, and atomic `HistoryManager.transaction()` rollback.
  - Hardened optional external AI (`OpenAICompatibleProvider`) and image generation (`parto/intent/image_gen/`) with isolated `CredentialStore` namespaces, secret redaction (`redact_secrets`), strict binary image validation (`validate_image_bytes`), and watchdog-guarded off-thread `IntentChatDock` execution.
- **High-DPI Vector Icon System**:
  - Resolution-independent icons rendered via `QPainter` paths with canonical alias normalization.
- **Automated QA & Test Suite**:
  - Comprehensive unit, integration, regression, and UI suites covering Architecture 2.0, localization parity, conversation persistence, DAG planning/execution, security hardening, image workflow validation, and Qt UI integration.

---

## Supported Formats

Parto supports a wide range of standard and modern image formats through Pillow and pillow-heif:

| Format | Extension | Read | Write | Notes |
| :--- | :--- | :---: | :---: | :--- |
| **PNG** | `.png` | Yes | Yes | Full transparency support |
| **JPEG** | `.jpg`, `.jpeg` | Yes | Yes | Safe alpha compositing with matte |
| **WebP** | `.webp` | Yes | Yes | High compression & quality (lossy/lossless) |
| **BMP** | `.bmp` | Yes | Yes | Bitmap images |
| **TIFF** | `.tiff`, `.tif` | Yes | Yes | High dynamic range & print |
| **HEIC** | `.heic` | Yes | No | Apple device photos |

---

## Subsystem Architecture & Dependency Direction

Parto is organized into focused, single-responsibility subsystems with strict unidirectional dependencies:

```text
                         Parto
                           │
             ┌─────────────┼─────────────┐
             │             │             │
             ▼             ▼             ▼
         Document        Brush         UI
             │             │
       ┌─────┼─────┐       │
       │     │     │       │
       ▼     ▼     ▼       ▼
     State Layers History  Brush Engine
       │     │     │       │
       └─────┼─────┘       │
             ▼             │
        Document Engine    │
             │             │
             └──────┬──────┘
                    ▼
              Image Processing
                    │
                    ▼
                  Pillow
```

### Responsibility Boundaries

1. **Document Subsystem (`parto/document/`)**:
   - `models/`: Authoritative `DocumentState` and `DocumentMetadata`.
   - `engine/`: `DocumentEngine` orchestrating `TransformEngine` and `CompositingEngine`.
   - `adapters/`: `DocumentStorageAdapter` for format I/O and EXIF normalization.
   - `history/`: `TransactionCoordinator` managing state snapshots, dirty detection, and command dispatch.
   - `controller/`: `DocumentController` executing domain actions and driving signals.
   - `document.py`: Central `Document` domain model and Qt reactive facade.
2. **Brush Subsystem (`parto/brush/`)**:
   - Pure domain `BrushSettings`, preset management, dab generation, stroke execution, and document integration adapter.
3. **Layers Subsystem (`parto/image/layers.py`)**:
   - Authoritative `Layer` and `LayerStack` collections, blend modes, and Porter-Duff compositing.
4. **History Subsystem (`parto/history/`)**:
   - Command pattern execution, revision numbering, clean save-point markers, and undo/redo stacks.
5. **Image Processing Subsystem (`parto/image/`)**:
   - Low-level transformations (`transforms.py`), photographic filters (`filters.py`), and color processing (`processing.py`).
6. **UI Subsystem (`parto/ui/`)**:
   - Main window orchestration, contextual tool menus, toolbars, statusbar, and dock animators.

---

## Package Structure

```text
Parto/
├── main.py                    # Application entry point, High-DPI configuration & ThemeManager bootstrap
├── window.py                  # Backward-compatibility re-export shim for MainWindow
├── editor.py                  # Backward-compatibility re-export shim for EditorEngine
├── image.py                   # Backward-compatibility re-export shim for conversions & metadata
├── icons.py                   # Backward-compatibility re-export shim for vector icons
├── parto/                     # Core application package
│   ├── document/              # Modular Document Domain Subsystem
│   │   ├── models/            # DocumentState, DocumentMetadata
│   │   ├── engine/            # DocumentEngine, TransformEngine, CompositingEngine
│   │   ├── adapters/          # DocumentStorageAdapter
│   │   ├── history/           # TransactionCoordinator, snapshots_equal
│   │   ├── controller/        # DocumentController
│   │   ├── geometry.py        # Coordinate math & offset-aware layer transforms
│   │   └── document.py        # Authoritative Document domain model & facade
│   ├── brush/                 # Professional Brush Subsystem
│   │   ├── models/            # BrushSettings, BrushPreset, enums (BlendMode, DynamicsControl)
│   │   ├── engine/            # DabGenerator, BrushRenderer, BrushEngine
│   │   ├── presets/           # Builtin presets factory, PresetManager, PresetStorage (JSON)
│   │   ├── controller/        # BrushController & StrokeController
│   │   ├── input/             # PointerState & InputNormalizer
│   │   ├── document_adapter.py# Document and LayerStack integration boundary
│   │   └── tools/             # BrushTool
│   ├── editor/                # Canvas, SelectionBox geometry & EditorEngine compatibility shim
│   ├── image/                 # Layers, LayerStack, Filters, Transforms & Safe Export
│   ├── history/               # Command pattern base, SnapshotCommand, HistoryManager
│   ├── shortcuts/             # Centralized ShortcutManager & ShortcutDefinition registry
│   ├── tools/                 # BaseTool, MoveTool, CropTool, BrushTool, EyedropperTool
│   ├── themes/                # ThemeManager singleton & dynamic palettes (Dark, Light, Graphite, Midnight, Nord)
│   ├── workers/               # ImageWorkerThread with cancellation and Qt signals
│   ├── resources/             # High-DPI QPainter vector icons and logo loader
│   ├── ui/                    # MainWindow, ToolBar, StatusBar, Menus, Panels & Dialogs
│   │   ├── panels/            # Layers, Adjustments, and Brush Studio dock
│   │   │   └── brush/         # BrushStudioDock: Header, Presets, Properties, Dynamics, Color, Blend, Advanced
│   │   └── dialogs/           # Shortcuts, About, Resize, Image Info, Filter Gallery, Command Palette
│   └── utils/                 # Path helpers, settings persistence & error formatting
├── tests/                     # Automated unit, integration, regression, and UI test suites (357 test cases)
├── requirements.txt           # Python package dependencies
├── logo.png                   # Parto application branding icon
├── LICENSE                    # MIT License
├── CHANGELOG.md               # Release notes and version history
└── README.md                  # Project documentation
```

---

## Installation

### Prebuilt Installers (Recommended — No Python Required)

Download the latest release for your operating system from the [GitHub Releases](https://github.com/MRThugh/Parto/releases) page:

- **Windows 10 / 11 (x64):**
  Download and run `Parto-Setup-{VERSION}-Windows-x64.exe`. Choose your install folder (system-wide or per-user), optional Desktop shortcut, and launch Parto from the Start Menu.
- **Ubuntu 22.04 LTS+ (x64 / amd64):**
  Download `parto_{VERSION}_amd64.deb` and install it with `apt` (so required Qt/XCB system libraries are resolved automatically):
  ```bash
  sudo apt update
  sudo apt install ./parto_{VERSION}_amd64.deb
  ```
  Launch Parto from your application menu or by running `parto` in a terminal. Uninstall cleanly at any time with `sudo apt remove parto` (your user data in `~/.parto` is preserved).

Verify downloads against the attached `SHA256SUMS.txt` file when desired.

### Install from Source (Developers)

**Prerequisites:** Python 3.10 or newer (virtual environment recommended).

1. **Clone the repository:**
   ```bash
   git clone https://github.com/MRThugh/Parto.git
   cd Parto
   ```

2. **Create and activate a virtual environment:**
   ```bash
   python3 -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

4. **Launch the application:**
   ```bash
   python main.py
   ```

To build installers locally or cut an official release, see [`PACKAGING.md`](PACKAGING.md).

---

## Keyboard Shortcuts

Parto features a normalized, zero-conflict shortcut system registered through `ShortcutManager`:

### File & App
| Shortcut | Action | Description |
| :--- | :--- | :--- |
| `Ctrl+N` | New Canvas | Create a blank canvas with custom dimensions |
| `Ctrl+O` | Open Image | Open image file from disk |
| `Ctrl+S` | Save Image | Save active image in-place |
| `Ctrl+Shift+S` | Save As... | Save copy with format selection |
| `Ctrl+Shift+E` | Export As... | Fast export to WebP, JPEG, PNG, or TIFF |
| `Ctrl+I` | Properties & Metadata | Inspect technical image specifications |
| `Ctrl+K` | Command Palette | Search and launch any action instantly |
| `F1` | Shortcut Reference | Searchable cheat sheet reference dialog |
| `F11` | Fullscreen | Toggle fullscreen mode |
| `Ctrl+Q` | Exit | Safely quit Parto (with unsaved changes prompt) |

### Brush & Painting (Contextual to Brush Tool)
| Shortcut | Action | Description |
| :--- | :--- | :--- |
| `B` | Brush Tool | Freehand painting on active layer |
| `[` / `]` | Brush Size | Decrease / increase brush radius (1–500 px) |
| `Shift+[` / `Shift+]` | Brush Hardness | Decrease / increase radial hardness (0–100%) |
| `Ctrl+[` / `Ctrl+]` | Brush Opacity | Decrease / increase stroke opacity (0–100%) |
| `Shift+B` | Cycle Brush Mode | Toggle between Paint and Eraser mode |
| `X` | Swap Brush Colors | Swap active foreground and background colors |
| `D` | Reset Brush Colors | Reset colors to standard default black & white |
| `Shift+F9` | Reset Brush Defaults | Reset all brush parameters to factory defaults |
| `Ctrl+Shift+B` | Focus Preset Search | Quick-focus search input in Brush Studio |
| `Alt+B` | Focus Tip Properties | Quick-focus tip properties in Brush Studio |

### Tools & Editing
| Shortcut | Action | Description |
| :--- | :--- | :--- |
| `V` | Pan / Move Tool | Pan canvas viewport and drag content |
| `C` | Crop Tool | Interactive 8-handle crop selection |
| `I` | Eyedropper Tool | Inspect and sample canvas pixel color |
| `Enter` | Apply Crop | Execute crop with active bounding box |
| `Esc` | Cancel / Dismiss | Cancel crop or close interactive dialogs |
| `Ctrl+Z` | Undo | Revert last action or stroke |
| `Ctrl+Y` | Redo | Reapply previously undone action |
| `Ctrl+Alt+I` | Resize Image... | Resample canvas dimensions |

### Layers & View
| Shortcut | Action | Description |
| :--- | :--- | :--- |
| `F6` | Toggle Command Assistant | Show/hide bilingual EN/FA Intent Chat dock |
| `F7` | Toggle Layers Panel | Show/hide multi-layer management dock |
| `F8` | Toggle Adjustments | Show/hide real-time color adjustments dock |
| `Ctrl+Shift+N` | New Layer | Create a new transparent layer |
| `Ctrl+J` | Duplicate Layer | Duplicate active layer |
| `Delete` | Delete Layer | Remove active layer from stack |
| `Ctrl+Up` / `Ctrl+Down` | Reorder Layer | Move layer higher or lower in stack |
| `Ctrl+E` | Merge Down | Merge active layer onto layer beneath |
| `Ctrl+=` / `Ctrl++` | Zoom In | Increase canvas zoom factor |
| `Ctrl+-` | Zoom Out | Decrease canvas zoom factor |
| `Ctrl+0` | Fit on Screen | Fit entire canvas inside viewport |
| `Ctrl+1` | 100% Actual Pixels | View image at 1:1 pixel scale |

### Geometry & Transforms
| Shortcut | Action | Description |
| :--- | :--- | :--- |
| `Ctrl+R` | Rotate 90° CW | Rotate canvas 90 degrees clockwise |
| `Ctrl+Shift+R` | Rotate 90° CCW | Rotate canvas 90 degrees counter-clockwise |
| `Ctrl+Alt+R` | Rotate 180° | Flip canvas upside down |
| `Ctrl+H` | Flip Horizontal | Mirror canvas horizontally |
| `Ctrl+Shift+H` | Flip Vertical | Mirror canvas vertically |
| `Ctrl+Shift+F` | Filter Gallery | Open interactive filter gallery dialog |

---

## Testing & QA Status

Parto maintains automated unit, integration, regression, and UI test suites covering image processing routines, document state isolation, transform engines, compositing, storage adapters, brush studio properties, dab generation, presets, layers, command history, dialogs, format conversions, localization catalogs, conversation persistence, DAG execution, security hardening, and the Intent Chat UI.

### Test Execution Status:
- **Pure-Python Intent, Persistence & Security Suites (`unittest`, verified in Python 3.11.2)**: **35 passed, 0 failed** across `tests/unit/test_conversation_persistence.py`, `tests/unit/test_intent_upgrade_unit.py`, `tests/unit/test_intent_security.py`, and `tests/integration/test_intent_agentic_workflows.py` (details in [`TEST_REPORT.md`](TEST_REPORT.md)).
- **Full GUI & Raster Suite (`pytest`)**: Requires `PySide6`, `Pillow`, `NumPy`, and `pytest` (`QT_QPA_PLATFORM=offscreen python3 -m pytest`). See [`TEST_REPORT.md`](TEST_REPORT.md) for current verification scope and container dependency notes.

### Running Tests:

```bash
# Run pure-Python intent persistence, DAG, security, and workflow suites (zero GUI/Pillow dependencies)
python3 -m unittest tests/unit/test_conversation_persistence.py tests/unit/test_intent_upgrade_unit.py tests/unit/test_intent_security.py tests/integration/test_intent_agentic_workflows.py -v

# Run full test suite in an environment with PySide6, Pillow, NumPy, and pytest installed
QT_QPA_PLATFORM=offscreen python3 -m pytest
```

See [`TEST_REPORT.md`](TEST_REPORT.md) and [`tests/README.md`](tests/README.md) for full details on test execution and packaging verification.

---

## Author & Maintainer

- **Author**: Ali Kamrani (علی کامرانی) / MRThugh
- **GitHub**: [@MRThugh](https://github.com/MRThugh)
- **Profile**: [https://github.com/MRThugh](https://github.com/MRThugh)
- **Repository**: [https://github.com/MRThugh/Parto](https://github.com/MRThugh/Parto)

---

## License

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.

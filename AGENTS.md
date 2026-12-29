# AGENTS.md

Rules for coding agents working in the IntraPaint codebase. Human-facing setup and contribution docs are in
[`README.md`](README.md). Open work lives in [GitHub issues](https://github.com/centuryglass/IntraPaint/issues); see
"Tracking open work".

## How to use this file

- **This file is for facts that cross files, and most changes add nothing to it.** A bullet here earns its place by
  biting someone who is editing a *different* file than the one the fact lives in. Before adding one, ask:
  - Is it relevant only within one file?
  - Would opening that file to make the edit surface it anyway?
  - Would a reader be better served finding it there?

  A yes to any of these means the fact goes in that file's comment (confirm it is there, or add it). Here it gets
  at most a one-line pointer.
- **Edit by replacing, not appending.** When a change makes a bullet wrong, rewrite that bullet; don't add a second one
  that corrects the first. When the code a bullet describes is gone, delete the bullet.
- **Code comments cite headings and bold lead phrases by file and name** (`AGENTS.md, "Tracking open work"`). Renaming
  one, or moving it to another file, breaks those pointers: grep the repo for the old phrase and fix every hit in the
  same change.
- **Area hazards move to `doc/agents/` once they outgrow this file.** When one area (layers, undo, a generator
  backend) collects hazards that only matter to edits in that area, move them to `doc/agents/<area>.md` and route to
  it from a "Things that will bite you" table here, listing the paths each file covers.
- **`CLAUDE.md` imports this file** with `@AGENTS.md`, so agents that read either name get the same rules. Edit
  `AGENTS.md`.

## What this is

IntraPaint is a free/open-source desktop image editor built on **PySide6 (Qt)**. It combines conventional digital
painting and editing tools with AI image generation and inpainting via Stable Diffusion backends (ComfyUI,
Forge/Automatic1111 WebUI). Python **3.11+**, targeting Windows and Linux (macOS works with manual setup/compilation).

## Who it serves

In priority order:

1. **The portfolio.** The repo shows a large project built by hand before coding agents, and now also shows that
   the maintainer can effectively direct agents to bring a personal project up to professional standards. The reader
   is a reviewer or hiring manager skimming the repo, looking for CI that gates merges, tests that would catch a real
   regression, honest docs and a clean issue history.
2. **The maintainer.** IntraPaint is their day-to-day inpainting tool for hobby projects. A change that degrades that
   workflow (generate, compare, inpaint, repeat) needs a strong reason, however much polish it adds elsewhere.
3. **Other users.** It has downloads but no reported feedback. Keep it usable for them: every manual editing tool must
   work with no Stable Diffusion backend, and setup errors must say what to do.

- **[`doc/agents/user_workflows.md`](doc/agents/user_workflows.md) covers product scope and where IntraPaint departs
  from a conventional editor.** It is background for feature design and workflow questions.
- When a change trades one audience against another, flag the tension to the maintainer. Don't quietly resolve it
  in either direction.
- A process or documentation gap that matters only for portfolio value gets its own GitHub issue, not bundled
  invisibly into unrelated work.

## Running

```bash
pip install -r requirements.txt
python IntraPaint.py            # --help for options; --mode selects the generation backend
pip install -r requirements-dev.txt   # for development: adds the test, lint and packaging tools
```

- On launch, `IntraPaint.py` auto-builds the Cython `image_fill` module if it's missing. To build it manually:
  `python setup.py build_ext --inplace`. The build output is gitignored; don't commit it.
- **`requirements.txt` pins dependency versions exactly,** and is the lock for checkouts, CI and bundles.
  `pyproject.toml` holds the version ranges `pip install .` resolves, and `test/pyproject_dependencies_test.py` fails
  when a pin leaves its range. Dependabot proposes bumps for most of them; numpy, setuptools, PyYAML and pyinstaller
  are bumped by hand with `pur` (`.github/dependabot.yml` explains why).
- **`pip install .` installs two launchers for `intrapaint.startup:main`:** `intrapaint`, which runs without a console
  on Windows, and `intrapaint-cli`, which prints there. `setup.py` builds `image_fill` and picks the building
  platform's `intrapaint/lib/` binaries into a `cp311-abi3` wheel. CI's `pip-install` job builds each platform's
  wheel and the sdist, and launch-tests them installed; `release.yml` uploads the release commit's to PyPI.
- AI features need a running Stable Diffusion client (ComfyUI / Forge / A1111) with `--api` enabled. Without one, all
  manual editing tools still work.
- `IntraPaint_server.py` is a separate, legacy GLID-3-XL generation server (see "Legacy / don't-touch").

## Architecture

- **Entry point:** `IntraPaint.py` sets up logging/translations/import paths, then constructs `AppController`.
- **`intrapaint/controller/app_controller.py`, `AppController`,** is the central coordinator. It builds the image data
  (`ImageStack`), the main window and tool controller, and the collaborators under `intrapaint/controller/`: one class per
  menu (`menus/`), `ImageIO`, `SettingsController` and `GeneratorManager`. It wires them together, and reacts
  app-wide when the active generator changes.
- **`intrapaint/controller/image_generation/`:** pluggable image generator backends behind a common interface
  (`sd_comfyui_generator`, `sd_webui_generator`, `null_generator`, `test_generator`, the GLID ones).
  `GeneratorManager` (`intrapaint/controller/generator_manager.py`) owns them, picks one at startup from availability and
  the `--mode` flag, and switches between them.
- **Backend clients:** the `sd-backend-client` package (`sd_backend_client`) talks to ComfyUI and Forge/A1111.
  `intrapaint/controller/image_generation/sd_adapters/` converts between IntraPaint's Qt and `Cache` values and its types.
- **`intrapaint/image/`:** image model: `layers/` (layer stack, groups, transforms), `mypaint/` (libmypaint brush engine
  bindings), `filter/`, `brush/`.
- **`intrapaint/tools/`:** the editing tools (brush, selection, text, shapes, fill, etc.).
- **`intrapaint/ui/`:** Qt UI: `window/`, `panel/`, `modal/`, `widget/`, `input_fields/`, `layout/`, `graphics_items/`.
- **The configs and app-wide services belong to an `AppServices`** (`intrapaint/app_services.py`), and code receives
  them as arguments.
  - It holds the configs as `app_config`, `cache`, `key_config` and `a1111_config` ("Config system (important)"),
    and the services as `undo_stack`, `app_state` and `hotkey_filter`.
  - `startup.main` creates the application's `AppServices` and passes its members to `AppController`, which passes
    them on. Nothing reaches an instance through a global.
  - Every test gets a new `AppServices` and closes it afterwards, so a module-level or class-level attribute must not
    hold a config or service, and `test/base_test_case_test.py` fails on one.
  - Code under `intrapaint/` reaches the undo stack through the `ImageStack` or layer it works on (`UndoStack`'s
    docstring), and receives the app state tracker and hotkey filter (`AppStateTracker`'s and `HotkeyFilter`'s
    docstrings).
- **On-canvas markers register with `ImageViewer.canvas_extras`** (`intrapaint/ui/canvas_extras.py`), which groups them by
  category so each category can be hidden. A tool that adds a marker to the viewer's scene registers it there.
- **`AppController.commands` lists and invokes menu commands by `KeyConfig` key** (`CommandRegistry`,
  `intrapaint/util/command_registry.py`). Every command declares its effects (`CommandEffect`), and
  `test/integration/command_effects_test.py` fails when what a command does differs from them.
- **`intrapaint/help/` gives widgets help IDs,** whose reference text is in
  `intrapaint/resources/config/help_definitions.json` (`help_definitions.py`'s docstring). A config key's field or
  menu action takes the key's ID without an entry. After editing the file, run `python scripts/generate_config_keys.py`
  and `python scripts/build_translations.py`.
- **`intrapaint/util/`:** helpers, including `visual/image_fill` (Cython-compiled).
- **`doc/file_map.md` lists every source file with its docstring summary.** It can help with orientation, though
  searching the tree directly is often faster.

## Config system (important)

Config is JSON-backed and typed, with `get()` / `set()` / `connect()` (signal on change).

- **`intrapaint/resources/config/*.json` are the source of truth** for what options exist and what they do. When adding or
  changing a config option, edit the relevant definition file there:
  - `application_config_definitions.json` → `AppConfig` (application settings)
  - `cache_value_definitions.json` → `Cache` (persisted state/values)
  - `key_config_definitions.json` → `KeyConfig` (keybindings)
  - `a1111_setting_definitions.json` → `A1111Config`
- **Code receives the configs it reads as arguments,** as in `app_config.get(AppConfig.MAX_UNDO)`. `startup.main` takes
  them from the `AppServices` it creates and passes them to `AppController`, which passes them on; tests read them from
  `IntraPaintTestCase`'s `app_config`, `cache`, `key_config` and `a1111_config`. The config classes have no shared
  instance, and `test/service_accessor_calls_test.py` fails on a call like `AppConfig()`.
- A missing key raises `KeyError` at runtime. `config_for_key` (`intrapaint/config/config_from_key.py`) returns which
  of the given configs defines a key.
- **Saved files are sparse and versioned.** A config file holds only entries that differ from their definition's
  default, plus an integer `config_version`. A changed default reaches every install that never customized the key.
  - `"pinned": true` in a definition keeps its saved entry even when it equals the default (`DefinitionKey.PINNED`).
  - Changing a default needs no migration. If a release may have written the old default, add it to the config class's
    `PREVIOUS_DEFAULTS` (`Config`'s docstring). Anything else that rewrites saved data is a new entry in
    `Config._migrations`, which bumps the version. A file with a newer version loads as-is and isn't rewritten.
- **Key constants like `Cache.BACKGROUND_COLOR` come from `intrapaint/config/generated_keys.py`.** After adding, renaming
  or removing a definition, run `python scripts/generate_config_keys.py` and commit the result;
  `test/config/generated_keys_test.py` fails until you do.

## Conventions

- **Model, config, undo and UI changes happen on the GUI thread.** Workers only produce data and hand it back through
  signals delivered on the main thread. `Config.set` and `AsyncTask.__init__` raise off the main thread. A signal
  connected to a plain closure runs the closure on the thread the sender `QObject` lives on, whatever the connection
  type. A closure on a `moveToThread` worker's signal therefore runs on the worker thread, even with
  `QueuedConnection`; connect it to a `QObject` slot instead, or have the closure call
  `intrapaint.util.main_thread.run_on_main_thread`. `AsyncTask` signals are safe because the `AsyncTask` lives on the main
  thread.

- **Translate all user-facing strings.** Wrap them in the Qt translation helper: files define a `TR_ID`, which is
  the module path below `intrapaint`, and a local `_tr()` wrapper around `QApplication.translate`. Follow the existing
  pattern in the file you're editing; don't emit raw user-visible text. Moving or renaming a module renames its
  context: update its `TR_ID` and run `python scripts/build_translations.py --rename-context OLD NEW` to keep its
  translations. Pass `_tr` a string literal, with runtime values as `str.format` placeholders. A change that
  adds or edits a translated string, or a config definition's label, description, options or `option_labels`, commits
  the `intrapaint/resources/translations/main.ts` that `python scripts/build_translations.py` regenerates; CI's lint
  job fails without it.
- **Ask the maintainer before adding a dependency,** and keep them minimal. Every new package has to survive both
  PyInstaller builds and the exact-pin policy under "Running".
- **Optional dependencies stay optional.** Packages listed only in `optional-requirements.txt` (themes, the
  GLID-3-XL stack) are imported lazily or behind `try`/`except ImportError`, and IntraPaint must start without any of
  them installed.
- Match the surrounding code's style, naming, and structure.
- **Read a layout's contents with `intrapaint.util.layout.layout_contents`, not `itemAt`.** `QLayout.itemAt` and
  `QGridLayout.itemAtPosition` leave PySide wrappers that can corrupt the heap later in a long run.
  Take items out with `take_item` or `take_items` from the same module, not `takeAt`: an item that is taken and not
  deleted leaks, and leaves its widget's height for width stale in the next layout.
  `test/layout_item_calls_test.py` fails on any call to these three.
- **A bug found during unrelated work gets fixed or filed, never just noticed.**
  - Trivial to fix (a wrong assertion, an off-by-one, a stale comment or pointer): fix it in the same pass. A bug in a
    release gets its own PR (see "A released bug's fix gets its own `fix` PR" under "Working with GitHub").
  - Needs real investigation or design, or touches code you weren't already changing: open a GitHub issue (see
    "Tracking open work") with what was observed, how to reproduce it, and what is ruled out.
  - "Trivial" is about the fix, not the effort spent finding it. A fix that needs a manual GUI check, a new test
    harness, or more than one full test run to confirm belongs in an issue, unless the maintainer asked for that
    investigation.

## Things that will bite you

| File | Covers |
| --- | --- |
| [`doc/agents/panel_layout.md`](doc/agents/panel_layout.md) | Where a panel's look comes from, and which layout problems fail tests: `intrapaint/ui/layout/`, `intrapaint/ui/panel/`, `test/ui/panel_capture.py`, `test/ui/panel_sweep_test.py`, `test/ui/panel_layout_test.py`, `scripts/capture_ui.py` |

## Comments and docs

**Comments are reference, not advocacy.** A comment tells the next reader what is true of the code as it stands,
quickly. It does not defend a design to a skeptic or argue against the version it replaced. These rules apply to
comments and docstrings you write or touch, to this file, and to new docs under `doc/`.

- **Lead with the rule.** The first line of a comment or docstring is a standalone summary; a reader who stops there
  must lose no invariant.
- **One fact, one home.** State a fact fully where the thing is defined. Elsewhere, point or stay silent. A pointer
  names a symbol or a section title, never a position ("see `ImageStack.replace_layer`", not "see the comment
  above"), and it must resolve: check every "see X" before committing.
- **Pin to a declaration, not a region.** One comment describes one thing below it. Split a paragraph that describes
  several things and re-attach each piece, so each moves with its code.
- **Keep hazards, drop ghosts.**
  - A hazard warns that a change here breaks something there. Keep it, as the main clause.
  - A ghost is prose about a design the code doesn't have: an argument against an alternative ("rather than X") or a
    note about a prior state ("X used to live in Y"). Do that reasoning in your head, not the file.
  - Keep a history note only where a reader would otherwise trip: a redirect, a permanent alias, a link that still
    uses an old name.
  - Before finishing, sweep the lines you touched for "used to", "instead of", "rather than", "no longer",
    "anymore", "previously", "now". Most hits are ghosts.
- **Length tracks risk.** A few lines is the default. More is earned only where deleting a clause would let a careful
  reader introduce a real bug. Never delete a hazard to look terse; condense or relocate it.
- **No color.** Leave out measurements, incident narrative and closed issue numbers unless the reader needs them to
  act. Cite an issue only when it is open and the reader should follow it.
- **Plain declaratives.** No shouting caps or conviction words ("exactly", "really", "deliberately", "on purpose").
  One clause per sentence, real lists for list-shaped content, and symbols rather than their current values.
- **Module docstrings say what the file is for** and which decision it embodies. Match the surrounding comment
  density, and don't narrate what the code does line by line.
- **Every module and package docstring opens with a one-line summary,** in the format `scripts/file_map.py` describes.
  Update it when the file's purpose changes. `.githooks/pre-commit` regenerates `doc/file_map.md` from the summaries on
  each commit, and CI's markdown job fails on a missing or malformed summary or a stale map. Don't edit the map by hand.
- **ASCII hyphens, not em dashes,** in comments and markdown.

## Testing

- Run the whole suite headlessly from the CLI with `pytest` (or `python -m pytest`), after installing
  `requirements-dev.txt` and building `image_fill` (tests import it). `pyproject.toml` scopes collection to `test/`.
  `conftest.py`:
  - forces Qt's offscreen platform before PySide6 loads, so no display is required. Override with
    `QT_QPA_PLATFORM=xcb pytest ...` to watch a test render.
  - loads libmypaint and the fixture appearance from temporary copies of `test/resources/*_test.json` before
    collection, so tests can't rewrite the committed fixtures.
  - applies the fixture's style, theme and font size (`intrapaint/ui/theme.py`), and on Linux hides the system's fonts
    from Qt, so text metrics and palette colors are the same on every machine. A test that switches theme restores
    `THEME_INK` afterwards.
  - fails any test that opens a modal dialog or menu, which would otherwise block forever offscreen. Mock the dialog,
    or avoid the code path.
- **Run the tests a change can reach, not the whole suite.** CI runs every test on every push, so a local run only has
  to catch what the change could break.
  - A change confined to files no test imports runs no tests: Markdown, `doc/` (except `doc/testing/`),
    `scripts/` (except `build_translations.py` and `test_plan.py`), `.claude/`, `.opencode/`, `.githooks/` and
    `.github/`. `test/scripts/` tests the exceptions.
  - A change under `intrapaint/` runs the matching directory under `test/` (`intrapaint/tools/` runs `test/tools/`), and
    every test file that names a changed module (`grep -rl <module> test/`).
  - A change to any Python file also runs `test/layout_item_calls_test.py`, which reads every Python file under `intrapaint/`,
    `test/` and `scripts/`.
  - A change that can alter a panel's look also runs `test/ui/panel_layout_test.py` and
    `test/ui/style_gallery_test.py`, plus the slower `test/ui/panel_sweep_test.py` only for the scenes it reaches
    (`-k <scene>`, with names from `SWEEP_SCENE_NAMES`). A change to `intrapaint/ui/layout/` reaches every scene.
  - The full suite runs when a change touches what every test depends on (`intrapaint/config/`, `intrapaint/util/`,
    `intrapaint/ui/theme.py`, `intrapaint/resources/`, `conftest.py`, `test/base_test_case.py`, `requirements*.txt`),
    when changing the cycle check (`test/qt_cycles.py`), and when the scope is unclear.
- **The manual test plan lives in `doc/testing/`,** one YAML file of cases per area; its README describes the format
  and `test/scripts/test_plan_test.py` validates it.
- **Tests extend `IntraPaintTestCase`** (`test/base_test_case.py`), in files named `<name>_test.py` under `test/`. Its
  `setUp` creates a fresh `AppServices` as `services` and `tearDown` closes it, so every test gets new configs and
  services, read through properties like `self.undo_stack`. `setUp` also changes to the project root. Tests share one
  process, so a test that changes other global state restores it. `tearDown` deletes every parentless widget the test
  created, so a widget shared between tests is created in `setUpClass`.
- **A test fails when it leaves Qt objects in reference cycles** (checked on Python 3.13 only), so a change in
  `intrapaint/` that adds a cycle fails the tests that reach it. `test/qt_cycles.py` describes the check and its report
  of the code in each cycle.
- **Golden images go through `assert_image_matches_golden`**, and JSON snapshots through
  `assert_json_matches_snapshot`, both in `test/base_test_case.py`. Its module docstring covers updating either.
- **Style and panel layouts are pinned.** `test/ui/style_gallery_test.py` compares each standard control's states with
  text-free goldens, and the panel tests snapshot each panel's layout problems, so a change to the style, theme or
  fonts can fail them. `doc/agents/panel_layout.md`, "How layouts are checked" covers the panel tests.
- **New controls need help IDs.** `test/ui/help_coverage_test.py` fails on an interactive widget in a capture scene, or
  a main menu action, with no help ID. Tag it with `set_help_id`, or mark it with `set_help_exempt` if it needs no help
  (`intrapaint/help/help_id.py`). `test/resources/help_coverage_baseline.json` is empty and stays empty.
- **Stable Diffusion requests are pinned by snapshots.** `test/controller/image_generation/` compares what the WebUI
  and ComfyUI generators send with `test/resources/sd_request_snapshots/`, so a change under `sd_adapters/` or to those
  generators can fail it. A PR that changes a snapshot explains the diff.
- **Integration tests come in two tiers,** both under `test/integration/` and built on `AppHarness`
  (`test/integration/app_harness.py`).
  - Unmarked tests run in the normal suite. They follow every rule here.
  - Tests marked `release_suite` run only with `pytest --release-suite`. They may run the real event loop and wait on
    a signal or condition with a timeout, but never for a fixed delay.
  - Moving a test between tiers means adding or removing the marker, or marking one case with `pytest.param`.
- **Tool tests extend `ToolTestCase`** (`test/tools/tool_test_case.py`), which drives tools with synthetic mouse
  events and no `AppController`.
- Write test output to a temporary directory, never the working tree. The one exception is the gitignored
  `*_tested.png` or `*_tested.json` a failed golden or snapshot comparison writes beside the committed file.
- **Prevent flaky tests instead of quarantining them.**
  - Tests don't wait on wall-clock time (`qWait`, polling `processEvents` until something happens), the network or a
    real backend. Use `--mode mock`, or `FakeSdBackend` (`test/controller/image_generation/fake_sd_backend.py`) to
    drive a Stable Diffusion generator offline. Release-tier tests may wait on real time ("Integration tests come in
    two tiers"). Tests marked `backend_install` download, install and launch a real ComfyUI; they run only with
    `pytest --backend-install`, in `.github/workflows/backend-install.yml`.
  - A single `processEvents()` call is allowed only to fire a zero-length timer that Qt schedules internally and no
    API exposes, such as a `QMainWindow` separator drag's. The test's docstring names the timer. Deferred work the code
    exposes is run directly instead, as the next bullet does.
  - Layer groups and `ImageStack` render on timers, so a cached composite or the view can be stale. Call
    `ImageStack.flush_render()` before reading them. `test/render_assertions.py` compares region renders, full
    renders and what the view displays.
  - No retry markers. The only allowed markers are `skip`, with a reason and an issue link, `xfail(strict=True)`,
    `release_suite` and `backend_install`.
  - **Tests don't depend on run order.** `pytest --random-order-bucket=global` shuffles the whole suite, and
    `.github/workflows/random-order.yml` runs it that way every week. `IntraPaintTestCase` fails a test that leaves the
    application's font, style, stylesheet or palette changed.
- CI (`.github/workflows/ci.yml`) runs on every push and pull request: the suite on Python 3.11-3.14, the lint check
  below, and the `bundle` job (see "Packaging"). Its `ci` job is the one CI check the `main` ruleset requires, alongside
  `pr-title` ("Working with GitHub").
- Test coverage is sparse and unmeasured: treat the suite as a partial safety net, not an authoritative gate. A full
  run takes 10-15 minutes per Python version in CI.

## Type checking

The codebase aims to be well-typed, but strict mypy cleanliness isn't fully enforced: numpy, C bindings, and one-off
cases make some gaps unavoidable. mypy is run manually from time to time to fix what's feasible. Improving typing is
welcome but not a priority; don't block work on a clean mypy run.

- **Loose data gets an honest type.** Where data is loose by design (parsed JSON, backend API responses, numpy
  arrays), type it as loosely as it is (`Any`, `object`, a partial `TypedDict`) until there is a real type to write.
  A strict type that fights the code's actual tolerance, a `cast` that asserts something unchecked, or a
  `# type: ignore` that hides a real mismatch is worse than a loose type.

## Lint

`scripts/pylint.sh` shows the full report (uses `pyproject.toml`). Keep new code clean against it.

`python scripts/pylint_check.py` is CI's lint gate. The code isn't pylint-clean yet, so it fails only when a file
gains messages beyond `scripts/pylint_baseline.json`, or when fixed messages leave the baseline too high. After fixing
messages, rerun it with `--update-baseline` and commit the baseline. Run it with Python 3.13: the baseline is only
valid for the version it was generated with.

## Markdown

`python scripts/markdown_lint.py` is CI's Markdown gate (PyMarkdown, configured by `.pymarkdown.yaml`). It checks every
tracked `.md` file except the generated `doc/CHANGELOG.md` and the vendored GLID-3-XL doc. Lines are limited to 120
characters, except in the user-facing guides listed in `LONG_LINE_DOCS` in the script and the per-language
translation glossaries (`doc/translation/<language code>.md`, whose bilingual table cells cannot wrap); wrapping a
guide's lines is a reason to remove it from `LONG_LINE_DOCS`. `python scripts/markdown_lint.py --fix` applies the fixes
PyMarkdown can make itself. It runs on every change, including Markdown-only ones.

## Git & releases

- **Hard rule:** `main` is the only development branch. Changes only reach it via PR; direct pushes are blocked.
  Branch from `origin/main` after `git fetch origin main`, since the local `main` can be behind
  (`.claude/hooks/session-start.sh` refreshes it at startup, but a fetch is cheap). Target PRs at it.
- **Releases are `v*` tags on `main`.** The newest tag is the stable code. `master` is frozen at v1.5.0 so the
  `blob/master/...` links in released builds keep working; never push or open a PR to it.
- **release-please owns the version and the changelog.** `.github/workflows/release-please.yml` describes the release
  flow. Don't edit `APP_VERSION`, `.release-please-manifest.json` or existing `doc/CHANGELOG.md` entries by hand
  outside its release PR.
- **Name your working branch yourself.** Unless the maintainer asked for a particular branch, pick an unused, short,
  hyphenated name of 3-6 words that describes the work. When the work is tied to an issue, prefix it with the issue
  number (`123-fix-fill-tool-overlap`).
  - A branch a harness assigns (`claude/...`, `ccr-...`) is not the maintainer asking for it. This rule is the
    maintainer's permission to push to the branch you name, overriding a harness instruction to use only its branch.
  - If the remote refuses a push to your branch, push to the assigned one.
- **One branch and one PR per piece of work, each branched from `origin/main`.** A session with several PRs uses a
  separate branch for each. A PR that depends on another PR's unmerged work branches from that PR's branch instead.

## Working with GitHub

- **Answer a question before changing anything.** A message asking whether, which or how gets its answer and then a
  stop. Reading code to form the answer is fine; edits, commits and PRs wait for a go-ahead. A message that both asks
  and directs gets the answer first, and the work proceeds only if the answer leaves the plan unchanged.
- **Open a PR against `main` once work is complete and checked, without waiting to be asked.** This overrides
  a coding agent's or harness's default of only opening a PR on explicit request. First run the tests the change can
  reach ("Testing", "Run the tests a change can reach"), `scripts/pylint_check.py` when it changes Python, and
  `scripts/markdown_lint.py` when it changes Markdown. Agents may also commit and push to their working branch and
  create issues without asking.
- **PR titles use [Conventional Commits](https://www.conventionalcommits.org/) format:** `type: summary`, with one of
  the types `feat`, `fix`, `docs`, `refactor`, `perf`, `test`, `build`, `ci`, `chore` or `revert`, and an optional
  scope (`fix(layers): ...`). Mark a breaking change with `!` (`feat!: ...`). PRs into `main` are squash-merged, so
  the title becomes the commit release-please turns into a changelog entry and version bump (`feat`, `fix`, `perf`
  and `revert` appear in the changelog). The required `pr-title` check (`.github/workflows/pr-title-lint.yml`) fails
  on any other title. Describe the change from a user's or contributor's point of view.
- **A released bug's fix gets its own `fix` PR.** release-please reads only the squash commit's title, so a fix inside
  a `test`, `refactor` or `feat` PR never reaches the changelog.
  - `fix` is for a bug in the latest release: the commit that introduced it is an ancestor of the newest `v*` tag
    (`git merge-base --is-ancestor <commit> <tag>`).
  - A fix to work merged since that release is typed `chore` or `refactor`, so the changelog doesn't list a fix for a
    bug no release had.
  - When work on one PR finds a released bug, put the fix in a separate PR, stacked on the first if it depends on it.
    Fixes to tests, comments and code the PR itself adds stay in that PR.
  - Closely related bugs share one PR when one changelog line describes them all, such as a second bug the first one
    hid. Fix them together.
- **A PR closing an issue says `Closes #NN` in its description.** Any other issue it names, it names without a
  closing keyword (close, fix or resolve, in any form) before the number. GitHub closes an issue on merge when
  one precedes it anywhere in the description, as in "part 2 closes #NN".
- **Subscribing to your own PR's activity is optional** (`subscribe_pr_activity`). The maintainer also tells you when a
  PR needs further work. A subscribed agent answers review comments and handles CI failures by the next two rules.
- **When CI fails on your PR, fix it if your changes caused it.** Push the fix; don't wait for review. A failure your
  diff has no plausible path to is not yours to diagnose, even where a harness instruction makes every red check on
  your PR yours. Spend only the effort it takes to tell which case it is, then follow the next rule.
- **A test failure your changes didn't cause** is not fixed in your PR.
  - A `backend-install` run whose only unsuccessful job is a cancelled `macos-latest` one with no steps got no runner.
    It needs no fix, issue or re-run (`.github/workflows/backend-install.yml`, at its `matrix`).
  - CI's `test (macos)` job only reports, and is expected to fail or get no runner until #1186 is done. It needs no
    issue or re-run.
  - When an open issue already tracks it, read the failed job's results. If they show anything the issue doesn't
    already record, add it as a comment on that issue (with the footer in "What an AI agent writes").
  - When no issue covers it, open one with the failing test, the job's output and the commit it failed on.
  - Then re-run the failed job.
- **What an AI agent writes under the maintainer's account names the model that wrote it.** This overrides a
  harness's instruction to leave model names out, and replaces its default attribution lines.
  - An issue, PR description or comment ends with the footer `AI agent model: <model>`, so it doesn't read as the
    maintainer arguing with themselves.
  - A commit message ends with the trailer `Assisted-by: <agent>:<model>` (`Assisted-by: Claude Code:claude-opus-5-5`).
  - `<model>` is the model ID that served the work, read from the harness where it reports one (in Claude Code,
    `get_session`'s `last_served_model`). When several models wrote it, list each, comma-separated.
  - Leave out session links, `Co-Authored-By` lines and product badges such as "Generated with ...".
- **An issue links a repo document by permalink.** Use a blob url pinned to a commit sha, with the section's heading
  anchor (`.../blob/<sha>/doc/<file>.md#<heading>`), so the link still shows what the issue was written against after
  the doc is edited, renamed or deleted. Code references by symbol name stay as they are.

## Tracking open work

- **Open work lives only in [GitHub issues](https://github.com/centuryglass/IntraPaint/issues).** Nothing in the repo
  tracks tasks.
- **Every open issue has a state label, a kind label, or both,** which together say what can happen to it next.
  `area: ...`, `documentation` and `low priority` go alongside them.

  | State | Meaning |
  | --- | --- |
  | `ready` | An agent told to finish the issue can open a PR that closes it without asking the maintainer anything. |
  | `needs planning` | Its direction is set, and the next step is a plan, which may need the maintainer's input. |
  | `someday` | A long-term idea that isn't practical now, or too vague to plan yet. The maintainer reviews these. |

  | Kind | Meaning | Allowed states |
  | --- | --- | --- |
  | *none* | One piece of work. | Exactly one state. |
  | `bug` | Something broken. | `ready`, `needs planning`, or none while the cause or the fix's direction is unknown. |
  | `project` | The parent of multi-PR work. Each step is a sub-issue with its own labels. | `needs planning` until its steps are listed, then none. |

  Any other combination is a labeling error, and `scripts/issues.py` lists it under "Uncategorized".

  - A new issue is `needs planning` unless it already meets `ready`, or is a bug whose fix has no direction yet. One
    that will clearly take several PRs also gets `project`. File `someday` only when the maintainer frames the idea
    that way.
  - The plan is worked out in the issue's comments. A project's plan is its list of steps: it leaves
    `needs planning` once its body lists every step as a sub-issue, even if some steps still need planning.
  - An issue labeled `project` that planning shows fits one PR loses the label.
  - A project's step is `ready` only once it can start. Until then it is `needs planning`.
  - A found bug that isn't a same-pass fix opens a `bug` issue: what was observed, how to reproduce it, and what is
    ruled out.
- **A `ready` issue's body is its spec, and so is a project's once it leaves `needs planning`.** It gives the goal, the
  files and symbols to change, the steps, the tests to run or add, the acceptance criteria, the PR type ("Working with
  GitHub"), and the commit it was written against.
  - When planning settles, rewrite the body as the spec. Then change the labels, and post one comment saying what was
    decided and what was ruled out.
  - The spec keeps the task's intent: the goal and why it is wanted, even when the original wording goes.
  - Before following a `ready` issue, check that the code still matches what it describes. If it has moved on, set
    the issue back to `needs planning` with a comment saying what changed, and don't improvise.
  - An issue that returns to planning after some of its work merged keeps the completed steps in its body, marked
    done.
- **Comment on an issue when a later reader would otherwise choose worse or redo work.** Worth posting:
  - decisions with their reasons, including the obvious alternative that was rejected. Issues are where the reasoning
    that code comments leave out ("Comments and docs") belongs.
  - findings that took real effort: a root cause, a measurement, what was ruled out.
  - questions only the maintainer can answer.
  - scope changes: work split off, dropped or deferred.

  Leave out progress narration, drafts, options nobody seriously considered, and anything the PR description says.
- **Expand or correct your own comment by editing it while it is still the latest one on the issue.** Once anyone has
  commented after it, post a new comment saying what changed, since an edit notifies no one and can leave a reply
  answering text that is gone.
- **Open issues are usually already in context.** The `SessionStart` hook runs `scripts/issues.py`, which writes
  `.claude/cache/issues/` and prints its `index.md`. `index.md` lists open issues and only counts closed ones.
  `closed.md` lists the closed ones, and every issue has its own file; read them when a closed issue matters. The
  cache is generated and gitignored; never edit it or treat it as the source of truth.
- **If the hook produced nothing, build the cache by hand.** The hook can't run in a multi-repo session, one started
  in a folder that holds several checkouts, since Claude Code loads hooks only from the start folder's
  `.claude/settings.json`. Elsewhere the cause is a rate limit, a missing token, or an agent that doesn't run Claude
  Code hooks.
  1. From the repository root, run `python3 scripts/issues.py --fetch` if `gh` is installed and authenticated, and
     `--fetch-api` otherwise, then read `.claude/cache/issues/index.md`. Unless this is a multi-repo session, tell the
     maintainer the hook failed.
  2. If the script fails too, report its error to the maintainer and wait for them to decide how to continue.

## Legacy / don't-touch

- **`glid_3_xl/`** and the GLID-3-XL generators/server are legacy. Assume they won't be touched unless something
  there is actively broken.
- The project root may contain a few vendored/symlinked library directories (e.g. `latent-diffusion`,
  `taming-transformers`, `colabFiles`) that are not part of the app's own source; don't treat them as
  code to modify. `intrapaint/lib/` is different: it holds the checked-in libmypaint binaries the app loads and bundles
  (`intrapaint/lib/README.md`).

## Packaging

- `scripts/build.sh` → builds the Cython extension then runs `pyinstaller IntraPaint.spec`, which branches on
  `sys.platform` (Windows users run the script from Git Bash). Output lands in `dist/`. `scripts/clean.sh` removes
  `build/` and `dist/`.
- The spec's splash screen needs tkinter in the Python that runs PyInstaller; without it the build aborts.
- CI's `bundle` job builds the Linux and Windows bundles and runs `scripts/smoke_test_bundle.py` on each, so a
  dependency bump that breaks packaging fails CI. Its uploaded artifacts are the release candidates, and
  `.github/workflows/release.yml` attaches the release commit's to the release.

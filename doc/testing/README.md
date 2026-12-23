# Manual test plan

A structured test sequence for IntraPaint's UI, organized by area, with the expected result of each step. It is the
checklist for a manual pass before a release, and the list of targets for automated workflow tests.

`python scripts/test_plan.py check` validates every file described here, and `test/scripts/test_plan_test.py` runs
it in CI. `python scripts/test_plan.py pending` counts the topics that still need cases in each area, and
`python scripts/test_plan.py pending <area>` lists them.

## Files

- **One file per area.** An area is a dot-separated name, such as `tool.fill`, and its file is at the path the area
  names: `tool.fill` is in `doc/testing/tool/fill.yaml`. "Area map" says which areas exist and what goes in each.
- **`retired.yaml`** lists the case IDs that were removed from the plan.
- **`test/resources/test_plan/fixtures.yaml`** defines the named starting states that cases use, and the files they
  load are in the same directory.

## Area map

The groups are in the order a full pass runs them. Areas that need no image generator come first, so a tester connects
one only once. The last column is what most of a group's cases need. A case's `backend` field has the final say.

| Order | Areas | Covers | Image generator |
| --- | --- | --- | --- |
| 1 | `app.startup`, `app.recovery`, `app.language` | Launching, crash recovery and other languages | none |
| 2 | `file.*` | Opening and saving images, by format | none |
| 3 | `canvas.*` | The view, rulers, guides and on-canvas markers | none |
| 4 | `tool.*` | One area per tool, and `tool.shared.*` for controls several tools have | none |
| 5 | `menu.*` | Commands that act on the image straight from a menu | none |
| 6 | `panel.*` | The other panels docked around the image | none |
| 7 | `window.*` | The main window's panel docking, and every other window and dialog | none |
| 8 | `panel.generation`, `window.generated_images` and the other generation areas | Generating images | any, then each one |
| 9 | `workflow.*` | Whole tasks that cross areas | any |
| - | `platform.*`, `app.install` | What differs by operating system, and packaged builds | varies |

The generation areas are:

- `tool.generation_area`
- `panel.generation`, with `panel.generation.comfyui` and `panel.generation.webui` for what only one of them has
- `panel.controlnet`
- `window.generated_images`, `window.variation_sweep`, `window.lora`, `window.prompt_styles` and
  `window.scale_image.ai`
- `window.image_generators` and `window.image_generators.install`, which come first, since they connect the generator

The legacy GLID-3-XL generators are left out of the plan.

### Which area a case goes in

Areas use the help-ID tree's names (`intrapaint/resources/config/help_definitions.json`) for tools, panels and windows,
so a control's case is in the area its help ID starts with. The other groups cover what has no help ID of its own. When
a case could go in two places:

- **A command that opens a window goes in that window's area,** and a command that shows a panel goes in
  `window.main.panels`. Commands that act at once go in their menu's area.
- **A control that several tools share goes in `tool.shared.*` once.** A tool's own area covers only what is different
  there.
- **A setting goes in the area of the feature it changes.** `window.settings` covers the window itself, and
  `window.settings.interface` covers the application's appearance.
- **A task that crosses areas goes in `workflow.*`,** as a few long cases. They check that the steps work together, and
  leave each control's details to its own area.

Four menus are split between areas:

| Menu | Areas |
| --- | --- |
| File | `file.*` |
| View | `canvas.*` |
| Generation | `panel.generation`, and the area of each window it opens |
| Window | `window.main.panels`, `window.main.layouts` |

### Adding an area

Add a file when a feature needs its own setup or has more than a few cases. Otherwise add to the area it is part of.
Within a file, order cases so that each needs little change from the one before, and put cases that restart IntraPaint
or change its settings last.

## Area files

```yaml
area: tool.fill
title: Fill tool
written_against: e108a4a1   # the commit the file was last checked against
cases:
  - id: tool.fill:008
    title: Only inside selection limits the fill to selected pixels
    priority: core            # core | standard | edge
    backend: none             # none | mock | comfyui | webui | any
    platforms: [all]          # optional; all | windows | linux-x11 | linux-wayland | macos
    fixtures: [sel_left_of_a] # optional; names from fixtures.yaml
    steps:
      - Select the fill tool and check "Only inside selection".
      - Left-click inside the selected half of square A.
    expect:
      - Only the selected half of square A changes.
    manual_only: optional; why this case can't be automated
pending:                      # topics with no cases yet
  - Fills on a layer with locked transparency
```

A file needs `cases`, `pending` or both. In a case, every field is required except `platforms`, `fixtures` and
`manual_only`. No other field is allowed.

- **`pending`** lists the topics still to write, in the order their cases should run.
  - A topic names a feature or behavior to check, and usually becomes one to three cases.
  - Remove a topic in the change that adds its cases, and remove the field with its last topic.

- **`priority`:**
  - `core` marks the cases of the generate, compare, inpaint loop and the editing it depends on. They make up the
    pre-release pass.
  - `standard` covers the rest of a feature's normal use.
  - `edge` marks rare paths and error handling.
- **`backend`:**
  - `none` runs with no image generator. Most editing cases use it.
  - `mock` runs with `--mode mock`, which generates placeholder images offline.
  - `comfyui` or `webui` is only for a case about that backend.
  - `any` needs some real backend, but not a particular one.
- **`platforms`** defaults to `[all]`. Name platforms only for a case that behaves differently on them, and don't
  combine `all` with a named platform.
- **`steps`** is what the tester does, and **`expect`** is what they should see. Neither may be empty.
  - Name controls by their visible English label, in quotes where the label is more than one word, and name menu
    items by path: Edit > Undo.
  - Write each case so it can run on its own from its fixtures. A case may refer to another case's settings
    ("with the settings from tool.fill:002") instead of repeating them.
  - Write the expected result as intended, not as observed. When the app disagrees, file a `bug` issue and keep the
    intended result.
- **`manual_only`** says why a case can't be automated, such as one that judges how something looks.
- **`written_against`** is updated when the cases and pending topics are rechecked against the app.

### YAML pitfalls

The checker reads every value as text, so `written_against: 1234567` and a step that reads `yes` stay as written. A
few things still change how a line parses:

- A step that starts with a quote must be quoted whole: `- 'Clicking "Save" adds it.'` or reworded.
- A colon followed by a space makes a step a mapping: `- Note: click` fails the check. Reword it, or quote the step.
- A space followed by `#` starts a comment, which drops the rest of the line without an error.
- A long step continues on the next line, indented past its dash.

## Case IDs

A case ID is its area, a colon and a three-digit number: `tool.fill:004`.

- Number new cases from the highest ID the area has used, including retired ones. Order within the file is by
  reading order, not by number.
- **IDs are never renumbered or reused.** Tests, issues and checklists refer to them.
- When a case is removed, add its ID to `retired.yaml` with the reason, such as the case that replaced it:

  ```yaml
  retired:
    - id: tool.fill:007
      reason: Merged into tool.fill:006.
  ```

- Changing a case's steps or expected results keeps its ID while it still tests the same behavior.

## Fixtures

A fixture is a named starting state, shared by manual testers and automated tests so both start from the same place.
`test/resources/test_plan/fixtures.yaml` defines each one:

```yaml
fixtures:
  - name: fill_regions
    description: What the state holds, in enough detail to check it by eye.
    file: fill_regions.png   # optional; in test/resources/test_plan/
    setup:                   # optional; steps for state no file stores, such as a selection
      - Choose File > Open and open fill_regions.png from test/resources/test_plan/.
```

- Names are lowercase letters, digits and underscores.
- A fixture's setup may start by loading another fixture.
- Keep fixture images small and synthetic, with regions a tester can name ("square A") in steps.

## Running a manual pass

1. Build IntraPaint from the commit under test. Set the `INTRAPAINT_DATA_DIR` environment variable to an empty
   directory before starting it, so saved settings don't change the results. Cases that restart IntraPaint keep the
   variable set.
2. Choose the cases: every `core` case for a pre-release pass, or the areas a change touches.
3. For each case, load its fixtures, follow its steps, and compare with every expected result.
4. Record the results in a GitHub issue, by case ID. File a `bug` issue for each failure, naming the case ID.

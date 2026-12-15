# Manual test plan

A structured test sequence for IntraPaint's UI, organized by area, with the expected result of each step. It is the
checklist for a manual pass before a release, and the list of targets for automated workflow tests.

`python scripts/test_plan.py check` validates every file described here, and `test/scripts/test_plan_test.py` runs
it in CI.

## Files

- **One file per area.** An area is a dot-separated name, such as `tool.fill`, and its file is at the path the area
  names: `tool.fill` is in `doc/testing/tool/fill.yaml`. Areas follow the help-ID tree.
- **`retired.yaml`** lists the case IDs that were removed from the plan.
- **`test/resources/test_plan/fixtures.yaml`** defines the named starting states that cases use, and the files they
  load are in the same directory.

## Area files

```yaml
area: tool.fill
title: Fill tool
written_against: e108a4a1   # the commit the cases were last checked against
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
```

Every field is required except `platforms`, `fixtures` and `manual_only`, and no other field is allowed.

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
- **`written_against`** is updated when the cases are rechecked against the app.

### YAML pitfalls

The checker reads every value as text, so `written_against: 1234567` and a step that reads `yes` stay as written. A
few things still change how a line parses:

- A step that starts with a quote must be quoted whole: `- 'Clicking "Save" adds it.'` or reworded.
- A colon followed by a space makes a step a mapping: `- Note: click` fails the check. Reword it, or quote the step.
- A space followed by `#` starts a comment, which drops the rest of the line without an error.
- A long step continues on the next line, indented past its `- `.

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

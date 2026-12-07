# Machine translation process (draft)

**Status: work in progress.** The pilot language, Simplified Chinese, has been through its first batch. Expect the
process to change until the pilot finishes.

How IntraPaint gets AI-generated translations of its UI when the maintainer speaks only English and no native-speaking
reviewer is available. The process aims for translations that are useful to people who don't read English well,
without needing a professional localization budget. It builds on the catalog workflow in
[`intrapaint/resources/translations/README.md`](../intrapaint/resources/translations/README.md).

## When a language is worth shipping

A machine translation ships only when all of these hold. Without them, the language is left out and users get English.

- **English is one click away.** The language picker labels the language as machine-translated, and a user can switch
  back to English at any time. The picker is the Interface > Language setting
  ([`intrapaint/resources/translations/README.md`](../intrapaint/resources/translations/README.md#choosing-a-language)).
  A translation is labeled when its `languages.json` entry has `"machine_translated": true`.
- **Stale translations fall back to English.** When an English string changes, its old translation is dropped until
  it is redone. A translation that no longer matches its source is worse than none. Untranslated strings show in
  English, so a partly translated UI is acceptable.
- **The key terms have been checked against real usage.** If "inpaint", "mask" or "denoising strength" come out wrong,
  the AI features become hard to find, and those are why people use IntraPaint.
- **Models are strong in the language.** If two models from different families disagree on much of the glossary, the
  language waits.

Start with the languages that have the largest Stable Diffusion communities and the most existing terminology to
check against: Simplified Chinese, Japanese and Korean. Spanish, German, French and Brazilian Portuguese come next.

## Process

### 1. English glossary (once, for all languages)

Before any per-language work, extract the terms the UI depends on into one English glossary,
[`doc/translation/glossary.md`](translation/glossary.md). For each term, record:

- a short definition, in IntraPaint's sense of the word;
- where it appears (panel, menu, setting) and one example string;
- whether it is general image-editing vocabulary (layer, selection, opacity), Stable Diffusion vocabulary (inpainting,
  denoising strength, CFG scale, sampler, seed, LoRA, ControlNet) or specific to IntraPaint.

Common UI words that models already translate well (Open, Save, Undo) don't need entries. The glossary is for the few
dozen terms where a wrong or inconsistent choice confuses users.

Writing the glossary also surfaces English strings that can't be translated well, such as sentences assembled from
fragments or plurals made by adding "s". Those get fixed in the English source, or filed as issues.

### 2. Per-language glossary

For each language, decide how every glossary term is rendered, from real usage rather than a model's best guess:

- **Image-editing terms** follow the localized UIs of Photoshop, GIMP and Krita, since users coming from those tools
  expect the same words.
- **Stable Diffusion terms** follow community localizations: the A1111 WebUI and ComfyUI localization packs,
  krita-ai-diffusion's translations, and tutorials written in the language. Often the right answer is to keep the
  English term or transliterate it.
- **Standard dialog and platform wording** follows Qt's own translations and the operating system's conventions.

Each term gets one decision: translate, transliterate or keep in English.

The per-language glossary is a table with these columns, explained in English for the maintainer:

| English term | Chosen rendering | Decision | Source | Confidence | Notes |
| --- | --- | --- | --- | --- | --- |

- **Source** links to where the rendering was found. Links are the one part of the glossary a monolingual maintainer
  can verify: the page must exist and use the term. A claim without a source is marked low confidence.
- **Confidence** is high, medium or low, so the riskiest choices are easy to find.

A short style section follows the table: formality (for example, polite or plain forms), how buttons are phrased,
capitalization and punctuation conventions. An "open questions" list closes the file, as the first thing a future
native-speaking reviewer should check.

All descriptive text in a per-language glossary - the Notes column, the style section and the open questions list -
appears twice: first in the target language, then an English translation of it. A monolingual maintainer reads the
English text; native-speaking reviewers read the target-language text.

Per-language glossaries live beside the English glossary as `doc/translation/<language code>.md`.

#### Glossary format

A script reads the glossaries to check that translations use the chosen renderings
([#674](https://github.com/centuryglass/IntraPaint/issues/674)), so the parts it reads follow a fixed format. It reads
only these:

- the English glossary's **Term** column;
- a per-language glossary's **English term** and **Chosen rendering** columns;
- the comma-separated names after the label of each "Names kept as they are" bullet. The label ends at the first
  colon. A per-language list names the names its language keeps.

Every other column and section is free-form prose for people.

A Term, English term or Chosen rendering cell is a list of items:

| Syntax | Meaning | Example |
| --- | --- | --- |
| `A, B, C` | Separate terms, each its own item. | `Lock, transparency lock` |
| `A / B` | Spellings of one term in the English cells, or accepted renderings in a Chosen rendering cell. Any one matches. | `Vertex / vertices`, `CFG Scale / CFG` |
| `"A"` | Matches only a UI string that is A as a whole, once its `&` accelerator, trailing colon and ellipsis are removed, with case significant. Commas and slashes inside the quotes are part of A. | `"Box"`, `"fill"`, `"Match area, upscale small areas"` |
| `(label)` at the end | A label for the whole cell, not matched. English cells only. | `Isolation (layer group)`, `"Miter", "Bevel", "Round" (line join styles)` |

- **Each per-language row joins one English row.** Its English term cell is a copy of the English Term cell, and
  every English row has exactly one per-language row.
- **A Chosen rendering cell has one item, or one per term.** One item renders every term in the row
  (`Model, checkpoint` is `模型`). Otherwise the items match the terms by position.
- **A term needing two renderings is split in the English glossary.** When a language renders one English term two
  ways, the English row gets a term for each sense, and every language renders each. Neither cell holds a free-form
  explanation or an empty marker such as `—`; those go in Notes.
- **Values a UI shows as a list get their own row of quoted terms,** such as the blend modes, so each value has a
  rendering. Quoting keeps an option value like "Round" from matching other strings that use the word.
- **Unquoted terms match words, not whole strings.** Matching ignores case and accepts the regular English endings
  (-s, -es, -ed, -ing). An irregular form, abbreviation or short label is added as a `/` spelling.
- **The longest term wins.** A match uses up its words, so "Layer group" hides the "layer" in it, and markup,
  `{placeholders}`, `%1` and `&` accelerators are ignored.
- **A rendering matches as a substring of the translation,** ignoring case, spaces and `&` accelerators. A language
  with inflected forms lists them as `/` renderings.
- **Every quoted string in the English glossary's UI strings column is a real UI string that contains a spelling of its
  row's term.** A test checks this against `main.ts`.

### 3. Glossary review

A model from a different family than the one that wrote the glossary reviews it, following "Reviewing as a model"
with each glossary row as the unit under review. The reviewer also re-reads every Source link and reports a link that
is dead or doesn't use the term. Disagreements are settled as "Settling a convention finding" describes, and
low-confidence terms are re-researched.

A native speaker with Stable Diffusion experience is the better reviewer whenever one is available.

### 4. Translation

Translate in batches, one PR per batch. Each batch is translated, reviewed (step 5) and checked (step 6) before the
next one starts, so a problem with the process shows up once instead of in every batch.

- **A batch is one UI area,** such as a panel, a menu or a group of related contexts, sized at about 100-200 strings
  or 1,500 words, so the glossary, the strings and the code that uses them fit in one session.
- **The first batch is a pilot** of about 100 strings drawn from across the catalog, reviewed closely. What it
  teaches goes into the per-language glossary's style section before the next batch.
- **Order batches by what users need first:** short labels shared across the UI, then the image generation UI, then
  the tools, layers, menus and dialogs. The config definition contexts go last, once conventions are settled.
- **The legacy GLID-3-XL contexts stay in English.**
- **Each batch is tracked as a GitHub issue,** and its PR closes it.

For each string:

- **Read the code that uses it.** A `.ts` location names the file only, so search that file for the source text.
  This is required for every string of two words or fewer, every option value and every string with placeholders:
  "Fill" or "Clear" can be a noun or a verb, and models get them wrong without seeing where they are used.
- **Use the glossary's rendering for every glossary term.** A term that needs a decision and isn't in the glossary
  goes into the English glossary and the per-language glossary in the same PR, before the strings that use it.
- **Keep the source's mechanics:** every `{name}` and `%1` placeholder, HTML tags, line breaks, and the `&`
  accelerator in the form the style section gives. Rich text shows a line break inside a paragraph as a space, so a
  language written without spaces moves its line breaks to where its style section allows one.
- **A string that names another UI string uses that string's translation,** such as a message that says to click
  "Activate". When the named string belongs to a later batch, the batch PR lists the rendering it used, and that batch
  uses the same words.
- **Flag a string instead of forcing it.** A string that can't be translated correctly as written (assembled from
  fragments, one English string with two meanings in one context, an English-only plural) stays untranslated. The fix
  goes to the English source in a separate PR, such as a `_tr` disambiguation or a rewording, or into an issue. The
  batch PR lists the flagged strings.

The first batch of a language adds its `languages.json` entry, with `"machine_translated": true`. Edit the `.ts` file
directly, then run `python scripts/build_translations.py` to normalize it and build its `.qm`
file. An entry is either translated and marked finished, or left empty. The build compiles with `-nounfinished`, so
an unfinished entry shows English instead of its draft.

A glossary term the check flags and the translation should not render the glossary's way (the word has another sense in
that string, as the steps of a setup guide are not sampling steps) is exempted in the entry's translator comment with a
line `glossary: not "Term"` and the reason. `Term` is the English spelling as the glossary writes it. The check fails on
an exemption whose term the source no longer contains.

The batch PR names the translating model and the reviewing model, lists the flagged strings, summarizes the review's
findings and how each was resolved, and names the UI sheets checked (step 6).

### 5. Batch review

A model from a different family than the translator reviews each batch, following "Reviewing as a model". It runs as
an agent in a checkout of the batch branch, so it can read the glossaries, the code that uses each string and the
batches before it. It is not given the translator's notes or reasoning, or the batch PR's description, so it judges
the translation rather than the argument for it.

The translator, or the agent running the batch, answers every finding:

- **Accepted** findings are fixed in the batch.
- **Rejected** findings get a one-line reason. A rejected meaning finding is settled by reading the code again with
  the reviewer's reason in hand. If it is still unclear, the string is flagged (step 4).
- **Convention findings** are settled outside the batch ("Settling a convention finding"). The batch keeps the
  current rendering until then, so the file stays consistent.

The review table and the answers go in the batch PR, in a collapsed `<details>` section.

When the agent running the batch can't call a model from another family, the maintainer runs the reviewing model on
the batch branch with "Reviewing as a model" as its instructions, and posts the table it returns on the batch PR. The
PR stays a draft until the review is answered.

#### Settling a convention finding

A convention finding disputes a rendering that the glossary or earlier batches already use ("Reviewing as a model").
It is settled once for the whole file, never string by string inside a batch.

- **Its standing depends on where the convention came from.** A glossary row with a Source link is overturned only by
  stronger evidence of real usage. A rendering an earlier batch chose without a glossary row has only the weight of
  that batch's choice, and needs no more than a better argument.
- **When the finding's evidence doesn't settle it,** a third model, from a family other than the reviewer's and
  where possible the translator's, gets both renderings unlabeled, with the source string, the code that uses it and
  the glossary row if there is one. It picks one and says why. It is not told which rendering is current.
- **An accepted finding** becomes its own PR, or an issue when it waits on other work, that changes the glossary and
  every affected string together. A rendering with no glossary row gets one in that PR.
- **A rejected finding** is recorded with its reason in the Notes of the rendering's glossary row, so later reviewers
  see it was considered. A rendering with no glossary row gets one.
- **A finding only a native speaker can settle** goes to the per-language glossary's open questions, and the current
  rendering stands until it is decided.

### Reviewing as a model

A review model reports specific problems rather than an overall verdict, since models asked whether something is good
tend to say yes. For every unit under review (a translated string, or a glossary row), it:

1. **Back-translates the translation into English without looking at the source,** then compares the two. A
   difference in meaning is a finding. Back-translations are the part of a review a monolingual maintainer can read.
2. **Checks it against each category below,** and reports every problem as a finding in one category.
3. **Writes one table row,** with the back-translation filled in for every unit, including those with no findings,
   so a missing check is visible.

| Category | A finding when |
| --- | --- |
| Meaning | The translation says something the source doesn't, or reads a noun as a verb, in the context of the code. |
| Glossary | A glossary term isn't rendered as the glossary says, or a term is rendered differently from earlier batches. |
| Mechanics | A placeholder, tag, line break or accelerator differs from the source, or punctuation, spacing or the accelerator form breaks the style section. |
| Register | The wording is unnatural, too literal, or in a different register than the style section asks for. |
| Length | A compact control (button, label, combo box item, column header) gets a translation much longer than the source. |
| Convention | A rendering the glossary or earlier batches use is worse than an alternative, though the unit follows it. |

**Precedent decides a finding's category, never whether it is reported.** A rendering that a reviewer considers
better than an established one is a Convention finding, at whatever confidence the evidence supports. Consistency with
earlier batches shows a rendering is consistent, not that it is right, so it is no reason to drop the finding. Report
the finding instead of describing it in prose. A Convention finding gives, in its Problem cell:

- the back-translation of the proposed rendering, beside the current one in the Back-translation column;
- the evidence for it: links to localized UIs or community usage in the format of the glossary's Source column, or
  the reason no such source exists;
- how many existing strings use the current rendering (`grep` on the `.ts` file is enough).

Its Suggested fix is the proposed rendering. A Convention finding is reported once, on the first unit that uses the
rendering, rather than on every unit.

The table has these columns, with one row per unit and one finding per row (repeat the unit for a second finding):

| Context | Source | Translation | Back-translation | Category | Problem | Suggested fix | Confidence |
| --- | --- | --- | --- | --- | --- | --- | --- |

Category, Problem and Suggested fix stay empty for a unit with no findings. Confidence is high, medium or low, and a
low-confidence finding says what would settle it.

### 6. Checks

Automated checks run on every translation file after every batch:

- placeholders, HTML markup and keyboard accelerators match the source, with the accelerator in the form the
  language's style section gives (`python scripts/build_translations.py --check` fails on a mismatch);
- no two translations in one context share an accelerator (the same script; a context stands in for a menu);
- glossary terms are used wherever the English term appears (the same script; it needs a glossary for the language in
  `doc/translation/`);
- punctuation and spacing follow the language's style section, where a rule can be checked mechanically (the same
  script; the rules are `STYLE_RULES` and `LABEL_COLONS` in it, so a new language's checkable rules are added there).

Then run `python scripts/capture_ui.py --sheet --language <code>` (and `--windows --language <code>`) for the batch's
panels and windows, and look for clipped or overflowing text, which needs no knowledge of the language to spot.
Capturing the same sheets in English and comparing each cell's problems in the two sheets' `.json` files shows what the
translation added. CJK glyphs come from the system's fonts, so the result depends on the machine. The batch PR names the
sheets checked.

Once every batch is merged, a model from a different family than the translator makes a consistency pass over the
whole file, following "Reviewing as a model" for the Glossary category only, and lists every English string that has
more than one translation across contexts. Each one either has a context that explains the difference, or is unified.

## Maintenance

- **Translations are updated in batches before releases,** never as a requirement on ordinary PRs. A PR that adds or
  changes strings is not blocked by missing translations.
- **New terms go into the English glossary first,** then each language's glossary, before their strings are
  translated.
- **User reports are the main source of native-speaker review.** The README and the language picker say the language
  is machine-translated and how to report bad wording.

## Open questions

- Which models to use for translation and for review. Each batch PR records the models it used.
- Whether to use a hosted platform such as Weblate if volunteer translators appear.

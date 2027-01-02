# Changelog and release notes

## [2.0.0](https://github.com/centuryglass/IntraPaint/compare/v1.6.0...v2.0.0) (2027-01-02)


### ⚠ BREAKING CHANGES

* always stop IntraPaint-launched ComfyUI on exit ([#1580](https://github.com/centuryglass/IntraPaint/issues/1580))

### Features

* always stop IntraPaint-launched ComfyUI on exit ([#1580](https://github.com/centuryglass/IntraPaint/issues/1580)) ([6f25114](https://github.com/centuryglass/IntraPaint/commit/6f25114375289d6103b052470efb2c6195418331)), refs [#1549](https://github.com/centuryglass/IntraPaint/issues/1549)
* download a curated starter model from the backend window ([#1554](https://github.com/centuryglass/IntraPaint/issues/1554)) ([c943447](https://github.com/centuryglass/IntraPaint/commit/c9434477a6acb5e4ae742eb0101012c70b50f072))
* **generation:** choose existing model folders for a launched ComfyUI ([#1491](https://github.com/centuryglass/IntraPaint/issues/1491)) ([abb30ed](https://github.com/centuryglass/IntraPaint/commit/abb30eddc9d27c810e1ff245f2bc9af33ba9be42))
* **generation:** install ComfyUI with uv and comfy-cli ([#1483](https://github.com/centuryglass/IntraPaint/issues/1483)) ([9184ee1](https://github.com/centuryglass/IntraPaint/commit/9184ee1c44d863d1545e9f83f529ccbbf2541d89)), refs [#867](https://github.com/centuryglass/IntraPaint/issues/867)
* **generation:** offer a model's recommended settings when it is selected without a pick ([#1637](https://github.com/centuryglass/IntraPaint/issues/1637)) ([792ca73](https://github.com/centuryglass/IntraPaint/commit/792ca73f810fb6549cb35c037b9a749870ab58ce))
* **generation:** test variations across ComfyUI models ([#1643](https://github.com/centuryglass/IntraPaint/issues/1643)) ([82925a4](https://github.com/centuryglass/IntraPaint/commit/82925a43c5360fa7f9aeea4e7f812b82658004ae))
* **generation:** test variations for ControlNet settings ([#1492](https://github.com/centuryglass/IntraPaint/issues/1492)) ([6cab846](https://github.com/centuryglass/IntraPaint/commit/6cab846b7343e2eb7ae041be6aa4d26f1d12cdc7)), refs [#1059](https://github.com/centuryglass/IntraPaint/issues/1059)
* **help:** help IDs, reference definitions and What's This mode ([#1620](https://github.com/centuryglass/IntraPaint/issues/1620)) ([9fea2a7](https://github.com/centuryglass/IntraPaint/commit/9fea2a7ded60c88e8c8c65f4f99d14adc743c5d7))
* **layers:** add Ungroup to a layer group's right-click menu ([#1644](https://github.com/centuryglass/IntraPaint/issues/1644)) ([5568336](https://github.com/centuryglass/IntraPaint/commit/5568336d5eb94b4f4ad5bd1bbf61a212a9e9859a))
* offer a starter model's recommended settings when it is picked ([#1592](https://github.com/centuryglass/IntraPaint/issues/1592)) ([d339fb3](https://github.com/centuryglass/IntraPaint/commit/d339fb3f4bebd2278aa1abcf209d80beea717c52)), refs [#1551](https://github.com/centuryglass/IntraPaint/issues/1551)
* refresh backend model lists without reconnecting ([#1584](https://github.com/centuryglass/IntraPaint/issues/1584)) ([fea33b5](https://github.com/centuryglass/IntraPaint/commit/fea33b5d0f08a57cd98ca6d2782fb8c33ec24bcf)), refs [#1583](https://github.com/centuryglass/IntraPaint/issues/1583)
* **tools:** add Sample merged to the filter tool ([#1591](https://github.com/centuryglass/IntraPaint/issues/1591)) ([974205f](https://github.com/centuryglass/IntraPaint/commit/974205f2e3c51a7ec5371f0c2d798e557312823f)), refs [#1226](https://github.com/centuryglass/IntraPaint/issues/1226)
* **tools:** add Sample merged to the smudge tool ([#1609](https://github.com/centuryglass/IntraPaint/issues/1609)) ([94918c7](https://github.com/centuryglass/IntraPaint/commit/94918c7a71c7f820f9e910e59ee911bddc3c7171)), refs [#1227](https://github.com/centuryglass/IntraPaint/issues/1227)
* **translation:** add Simplified Chinese batch 10, files and metadata ([#1602](https://github.com/centuryglass/IntraPaint/issues/1602)) ([ff8c04e](https://github.com/centuryglass/IntraPaint/commit/ff8c04e7900157d1d91716d54889570a6563a553))
* **translation:** add Simplified Chinese batch 11 ([#1603](https://github.com/centuryglass/IntraPaint/issues/1603)) ([3e28d45](https://github.com/centuryglass/IntraPaint/commit/3e28d45c58aff608b7b782a2e41dce287fd36505))
* **translation:** add Simplified Chinese batch 8 part 2, cached image generation values ([#1559](https://github.com/centuryglass/IntraPaint/issues/1559)) ([fcdc166](https://github.com/centuryglass/IntraPaint/commit/fcdc1662f8df4bfec30dd1ebbc93d02dbc28969d))
* **translation:** add Simplified Chinese batch 9 part 1, menu items and their tooltips ([#1577](https://github.com/centuryglass/IntraPaint/issues/1577)) ([3787a76](https://github.com/centuryglass/IntraPaint/commit/3787a761c7891cc3f1127c324219145d809817a0))
* **translation:** add Simplified Chinese batch 9 part 2, keybindings ([#1589](https://github.com/centuryglass/IntraPaint/issues/1589)) ([148ebe2](https://github.com/centuryglass/IntraPaint/commit/148ebe2b05919417327543f301c315e165f3d7cc))
* **ui:** add an undo history panel ([#1646](https://github.com/centuryglass/IntraPaint/issues/1646)) ([12c3581](https://github.com/centuryglass/IntraPaint/commit/12c3581a0e8ad3a39b1b11bec436df7c1dfd1f88))
* **ui:** call the backend window "Image Generators" ([#1500](https://github.com/centuryglass/IntraPaint/issues/1500)) ([b002636](https://github.com/centuryglass/IntraPaint/commit/b00263679a7e283093c4773854abcf76d8885d5a))
* **ui:** choose a starter model when installing ComfyUI ([#1629](https://github.com/centuryglass/IntraPaint/issues/1629)) ([48640f7](https://github.com/centuryglass/IntraPaint/commit/48640f71137a746fb4546442ccbfa83ed250ffae)), refs [#1550](https://github.com/centuryglass/IntraPaint/issues/1550)
* **ui:** install ComfyUI from the backend manager ([#1497](https://github.com/centuryglass/IntraPaint/issues/1497)) ([54c9097](https://github.com/centuryglass/IntraPaint/commit/54c9097d8a4aee5155b7d441f35c64cfd7e98656))
* **ui:** log in to a password-protected WebUI from its Image Generators page ([#1634](https://github.com/centuryglass/IntraPaint/issues/1634))  ([c59e945](https://github.com/centuryglass/IntraPaint/commit/c59e945c80469919683f556fd732d10bb21434c3))
* **ui:** move a whole docked panel group from the dock menu ([#1480](https://github.com/centuryglass/IntraPaint/issues/1480)) ([a84089f](https://github.com/centuryglass/IntraPaint/commit/a84089ffe81f9a6b937292f405d83586cf77a13d)), refs [#1475](https://github.com/centuryglass/IntraPaint/issues/1475)
* **ui:** offer image generator setup when IntraPaint starts without one ([#1501](https://github.com/centuryglass/IntraPaint/issues/1501)) ([98936ff](https://github.com/centuryglass/IntraPaint/commit/98936ff84675647a1a184c75cd087f3735a9796b)), refs [#871](https://github.com/centuryglass/IntraPaint/issues/871)
* **ui:** show the color panel's Save and Remove as icon buttons beside the saved colors ([#1578](https://github.com/centuryglass/IntraPaint/issues/1578)) ([4933916](https://github.com/centuryglass/IntraPaint/commit/4933916c66eb80262b2ec068f3f1ddd91cec59aa)), refs [#1432](https://github.com/centuryglass/IntraPaint/issues/1432)
* **ui:** show when a backend is connecting, and why a connection failed ([#1662](https://github.com/centuryglass/IntraPaint/issues/1662)) ([db6567d](https://github.com/centuryglass/IntraPaint/commit/db6567d3720a1c68cf14be1b6c7b2754da64e100))
* **ui:** warn when a computer is unlikely to run a local image generator ([#1626](https://github.com/centuryglass/IntraPaint/issues/1626)) ([d8fad98](https://github.com/centuryglass/IntraPaint/commit/d8fad9825e14d94be2bc16bae35387981059dc46))
* **undo:** cap undo history by memory as well as step count ([#1503](https://github.com/centuryglass/IntraPaint/issues/1503)) ([162aa1d](https://github.com/centuryglass/IntraPaint/commit/162aa1da8086db3c4897ae6bdcfe04893702544a)), refs [#1153](https://github.com/centuryglass/IntraPaint/issues/1153)


### Bug Fixes

* **backends:** find the Python of a ComfyUI install IntraPaint created ([#1556](https://github.com/centuryglass/IntraPaint/issues/1556)) ([e250ff8](https://github.com/centuryglass/IntraPaint/commit/e250ff85e0fa9a10ce74801b727ad7c7ac682871))
* **build:** single-source the app version ([#1573](https://github.com/centuryglass/IntraPaint/issues/1573)) ([1ff4d57](https://github.com/centuryglass/IntraPaint/commit/1ff4d575c7c7f2b00f6304d715075a904ae84391)), refs [#1110](https://github.com/centuryglass/IntraPaint/issues/1110)
* **config:** drop stale "Unbound by default" from Toggle selection shape ([#1610](https://github.com/centuryglass/IntraPaint/issues/1610)) ([323fa6c](https://github.com/centuryglass/IntraPaint/commit/323fa6cc238b056de1dceedc3ef5b314bbb4223e)), refs [#1593](https://github.com/centuryglass/IntraPaint/issues/1593)
* **config:** keep the selected scheduler and ComfyUI model config between sessions ([#1648](https://github.com/centuryglass/IntraPaint/issues/1648)) ([fbb54c9](https://github.com/centuryglass/IntraPaint/commit/fbb54c94201080d4a2a7ee879c46d7aa250b429b))
* describe what File &gt; Save and Save as do ([#1576](https://github.com/centuryglass/IntraPaint/issues/1576)) ([bb954ed](https://github.com/centuryglass/IntraPaint/commit/bb954ed88d8752245c555c0d98ce5ebb31b7af5b))
* disable selection resizing and crop to selection when nothing is selected ([#1623](https://github.com/centuryglass/IntraPaint/issues/1623)) ([f9495ba](https://github.com/centuryglass/IntraPaint/commit/f9495ba99a471c8be471bbd8b9a2488524324dce))
* **generation:** connect to a ComfyUI running on the CPU ([#1485](https://github.com/centuryglass/IntraPaint/issues/1485)) ([82bbc66](https://github.com/centuryglass/IntraPaint/commit/82bbc6607b704eaf3910331d0e8d86d9d638a143)), refs [#1484](https://github.com/centuryglass/IntraPaint/issues/1484)
* **generation:** free ComfyUI's launch task when it finishes, not at a later garbage collection ([#1487](https://github.com/centuryglass/IntraPaint/issues/1487)) ([8052864](https://github.com/centuryglass/IntraPaint/commit/8052864a3eba4bea2006897e472ac216aa419b38))
* keep a list control for option lists that start empty ([#1612](https://github.com/centuryglass/IntraPaint/issues/1612)) ([eae9cb4](https://github.com/centuryglass/IntraPaint/commit/eae9cb4b75e36767a3dd707a494df5d505d2d46d)), refs [#1595](https://github.com/centuryglass/IntraPaint/issues/1595)
* keep a started AsyncTask alive until its signals are delivered ([#1499](https://github.com/centuryglass/IntraPaint/issues/1499)) ([217bcc0](https://github.com/centuryglass/IntraPaint/commit/217bcc0b4a1bfb31f489dcce7df1a04e0424a0ed)), refs [#1498](https://github.com/centuryglass/IntraPaint/issues/1498)
* **layers:** expand scaled layers with the canvas ([#1645](https://github.com/centuryglass/IntraPaint/issues/1645)) ([c6d7f8b](https://github.com/centuryglass/IntraPaint/commit/c6d7f8b65992df1e91d2be2462ab42f35f2a38db))
* **layers:** keep rotated and offset layers in place when scaling the image ([#1523](https://github.com/centuryglass/IntraPaint/issues/1523)) ([e108a4a](https://github.com/centuryglass/IntraPaint/commit/e108a4a14f99776031ed190e875a41586e0813be))
* **layers:** make Cut, Copy and Clear work on empty groups and groups holding text ([#1653](https://github.com/centuryglass/IntraPaint/issues/1653)) ([544344d](https://github.com/centuryglass/IntraPaint/commit/544344df48353072a60d6b8b054e2e51b7fdeab3))
* **layers:** restore the generation area when undoing a crop, canvas resize or image scale ([#1656](https://github.com/centuryglass/IntraPaint/issues/1656)) ([1efc31c](https://github.com/centuryglass/IntraPaint/commit/1efc31cff99734d6d152f6584a0259031dd98bf1))
* **metadata:** refuse text entry names a PNG file can't store ([#1613](https://github.com/centuryglass/IntraPaint/issues/1613)) ([a2d046d](https://github.com/centuryglass/IntraPaint/commit/a2d046d0c0b4cd434a9608d2eab61270ffbbf2ad)), refs [#1601](https://github.com/centuryglass/IntraPaint/issues/1601)
* **settings:** label the Apply model presets and Confirm panel removal options ([#1605](https://github.com/centuryglass/IntraPaint/issues/1605)) ([0b4a07f](https://github.com/centuryglass/IntraPaint/commit/0b4a07fbf52a60c266de2389c01ded540b9186a2))
* **settings:** open the settings window wide enough for its widest page ([#1526](https://github.com/centuryglass/IntraPaint/issues/1526)) ([63433f7](https://github.com/centuryglass/IntraPaint/commit/63433f7b54594cacae96f1740843f792dc516387))
* show a local backend once when it is both saved and on its default port ([#1557](https://github.com/centuryglass/IntraPaint/issues/1557)) ([0379f3f](https://github.com/centuryglass/IntraPaint/commit/0379f3fdbbd8640bacedc9190eee8c0790f0ec48)), refs [#1547](https://github.com/centuryglass/IntraPaint/issues/1547)
* show every key binding in the settings window when the UI is translated ([#1574](https://github.com/centuryglass/IntraPaint/issues/1574)) ([e27219c](https://github.com/centuryglass/IntraPaint/commit/e27219c448cc9d1ff2eb677020c1ee0d4185d7dc))
* show the navigation zoom tool's own gestures in its input hint ([#1570](https://github.com/centuryglass/IntraPaint/issues/1570)) ([f6876df](https://github.com/centuryglass/IntraPaint/commit/f6876df0e63b89116a9fe0fb6d43f400d52d9094)), refs [#1044](https://github.com/centuryglass/IntraPaint/issues/1044)
* stop a managed ComfyUI that a crashed IntraPaint left running ([#1546](https://github.com/centuryglass/IntraPaint/issues/1546)) ([074ac36](https://github.com/centuryglass/IntraPaint/commit/074ac369a8cb914dd67c937503fbde7429b3836a)), refs [#1541](https://github.com/centuryglass/IntraPaint/issues/1541)
* **tools:** disable the fill tool's controls when it is first opened on a locked layer ([#1530](https://github.com/centuryglass/IntraPaint/issues/1530)) ([6a34a45](https://github.com/centuryglass/IntraPaint/commit/6a34a4594a38dc03388104a3670d49a72f0f8999))
* **tools:** keep layers above a dragged layer on top of its drag preview ([#1654](https://github.com/centuryglass/IntraPaint/issues/1654)) ([96c855b](https://github.com/centuryglass/IntraPaint/commit/96c855b09a881dcf74a8ae7c3ec9079b06e55ab7))
* **ui:** compare reopened options with the area they were generated for ([#1672](https://github.com/centuryglass/IntraPaint/issues/1672)) ([c94f59d](https://github.com/centuryglass/IntraPaint/commit/c94f59d5579459d1fab4ca19372a552007936aef))
* **ui:** keep the Image Generators Log scrolled to the end while it follows new lines ([#1540](https://github.com/centuryglass/IntraPaint/issues/1540)) ([d7d8833](https://github.com/centuryglass/IntraPaint/commit/d7d883364262ecc70950aed19a19c2892ee46120))
* **ui:** keep the zoom's ratio to the fit scale when the view resizes ([#1571](https://github.com/centuryglass/IntraPaint/issues/1571)) ([c1401a4](https://github.com/centuryglass/IntraPaint/commit/c1401a40e58c3bd01cba713f5c9c1449a26646c6)), refs [#1522](https://github.com/centuryglass/IntraPaint/issues/1522)
* **ui:** keep Undo, Cut, Paste and Clear from editing the image while choosing an option ([#1666](https://github.com/centuryglass/IntraPaint/issues/1666)) ([39ff8b7](https://github.com/centuryglass/IntraPaint/commit/39ff8b710fa3409b8032928dfeb1a32b7f74d14b))
* **ui:** open the Remove menu when right-clicking a saved gradient ([#1572](https://github.com/centuryglass/IntraPaint/issues/1572)) ([0749eee](https://github.com/centuryglass/IntraPaint/commit/0749eee7d7f10eb76efd4f3da6c502226eefe8cc))
* **ui:** raise and restore already-open non-modal windows ([#1533](https://github.com/centuryglass/IntraPaint/issues/1533)) ([b078def](https://github.com/centuryglass/IntraPaint/commit/b078defa564140751cdd75241bf53dcc3087e6b5))
* **ui:** reset the view when the image size changes ([#1525](https://github.com/centuryglass/IntraPaint/issues/1525)) ([64b9b5e](https://github.com/centuryglass/IntraPaint/commit/64b9b5ebb79958fe093af9ee7690dfc3884866d7)), refs [#1520](https://github.com/centuryglass/IntraPaint/issues/1520)
* **ui:** stop leaking layout items when panels rearrange ([#1652](https://github.com/centuryglass/IntraPaint/issues/1652)) ([7cd40ad](https://github.com/centuryglass/IntraPaint/commit/7cd40ad0130e30199af961ce06cd9ab8f45017ff))
* **ui:** stop showing a started ComfyUI as not reachable ([#1661](https://github.com/centuryglass/IntraPaint/issues/1661)) ([76637bf](https://github.com/centuryglass/IntraPaint/commit/76637bf8b0895ffd12550baf42da10b184b0390f))
* **ui:** stop the stop color dialog from crashing on Wayland when opened from a section popover ([#1537](https://github.com/centuryglass/IntraPaint/issues/1537)) ([fd2118b](https://github.com/centuryglass/IntraPaint/commit/fd2118b5487abb4f4706bd254928d87e82eae733))
* **ui:** wrap long plain-text tooltips at 60 characters ([#1534](https://github.com/centuryglass/IntraPaint/issues/1534)) ([333dfc4](https://github.com/centuryglass/IntraPaint/commit/333dfc46085c2b939e0848a1ad742a51bcf9ae7f)), refs [#1529](https://github.com/centuryglass/IntraPaint/issues/1529)


### Performance Improvements

* **undo:** share image data between undo steps ([#1638](https://github.com/centuryglass/IntraPaint/issues/1638)) ([35a7ba0](https://github.com/centuryglass/IntraPaint/commit/35a7ba0a39242b97916eca55f3c804128386993f))

## [1.6.0](https://github.com/centuryglass/IntraPaint/compare/v1.5.0...v1.6.0) (2026-12-09)

1.6.0 makes Stable Diffusion backends much easier to set up, adds gradients and multi-layer editing, and brings a partial Simplified Chinese translation. The highlights are below, and the complete list of changes follows them.

### Upgrading from 1.5

- **The "Select image generator" window is now a backend list.** It shows each saved ComfyUI or WebUI server with a live status, and a server that doesn't answer shows the reason there instead of prompting for a new URL. ([#1365](https://github.com/centuryglass/IntraPaint/issues/1365))
- **Escape, Enter and Tab can't be bound to actions,** since dialogs and focus navigation need them. A saved binding that uses one is removed at startup, with a warning listing what was removed. Modified forms such as Shift+Enter and Ctrl+Tab still work. ([#1261](https://github.com/centuryglass/IntraPaint/issues/1261))
- **"Zoom to changes" is on by default** in the generated image selector, and only appears when it applies. ([#1046](https://github.com/centuryglass/IntraPaint/issues/1046))
- The canvas bar's navigation window button is gone. The Navigation panel still opens from its rail icon, Window > Panels and Ctrl+Alt+W. ([#1455](https://github.com/centuryglass/IntraPaint/issues/1455))

### Backend setup

- **Find existing installs:** the backend window scans this computer for ComfyUI, Forge and A1111, including installs managed by Stability Matrix, Krita AI Diffusion and ComfyUI Desktop, and adds them in one click. ([#1389](https://github.com/centuryglass/IntraPaint/issues/1389))
- **Setup checks** on each backend's page name problems such as a missing `--api` or `--listen` flag, with a fix for each. ([#1389](https://github.com/centuryglass/IntraPaint/issues/1389))
- **IntraPaint can run your ComfyUI for you.** A ComfyUI install you set up yourself can be started when IntraPaint needs it and stopped on switch or quit, with Start, Stop and Restart buttons, extra launch arguments and a live log. ([#1387](https://github.com/centuryglass/IntraPaint/issues/1387), [#1441](https://github.com/centuryglass/IntraPaint/issues/1441))
- Checking whether a WebUI is available no longer opens its login prompt. ([#1474](https://github.com/centuryglass/IntraPaint/issues/1474))

### Image generation and inpainting

- **Test variations:** right-click CFG scale, denoising strength, steps, CLIP skip, the sampler or masked content and choose "Test variations..." to generate one fixed-seed image per value, each captioned with its value. ([#1242](https://github.com/centuryglass/IntraPaint/issues/1242), [#1280](https://github.com/centuryglass/IntraPaint/issues/1280))
- **Scheduler dropdown** under the sampler. ([#1311](https://github.com/centuryglass/IntraPaint/issues/1311))
- **Cleaner ComfyUI inpainting edges:** results are applied from ComfyUI's own blend mask instead of an estimate, so the blur band no longer picks up a softened copy of the image. ([#1219](https://github.com/centuryglass/IntraPaint/issues/1219))
- Limited-context inpainting results show and save at the resolution they were generated at, and alpha lock holds when inpainting past a layer's edge.
- Tooltips explain ControlNet control types, preprocessors and models.

### Layers and tools

- **Multiple layer selection:** select several layers to group, merge, or set opacity and blend mode on all of them at once. ([#1085](https://github.com/centuryglass/IntraPaint/issues/1085), [#1192](https://github.com/centuryglass/IntraPaint/issues/1192), [#1230](https://github.com/centuryglass/IntraPaint/issues/1230), [#1381](https://github.com/centuryglass/IntraPaint/issues/1381))
- **Gradients** in the fill, shape and text tools, with a compact gradient editor and a row of saved gradients shared between tools. ([#1281](https://github.com/centuryglass/IntraPaint/issues/1281), [#1388](https://github.com/centuryglass/IntraPaint/issues/1388), [#1449](https://github.com/centuryglass/IntraPaint/issues/1449), [#1420](https://github.com/centuryglass/IntraPaint/issues/1420))
- **Quick stroke card:** right-click in the brush, pen, eraser or smudge tool for size, opacity, hardness and colors at the cursor. ([#1103](https://github.com/centuryglass/IntraPaint/issues/1103))
- The transform tool can skew layers, the clone stamp can sample all layers merged, and Edit gains Fill with foreground/background color and Stroke selection.
- MyPaint brush strokes use the brush color's alpha.

### Interface

- **Ruler guides:** drag from a ruler to place a guide. ([#1147](https://github.com/centuryglass/IntraPaint/issues/1147))
- **Rotate and flip the view** from the View menu, keys or the canvas bar, without changing the image. ([#1435](https://github.com/centuryglass/IntraPaint/issues/1435), [#1446](https://github.com/centuryglass/IntraPaint/issues/1446))
- A **Tools menu**, panels you can remove and restore from Window > Panels, and dock rails that fit crowded edges with compact buttons and an overflow menu.
- Layer content outside the image bounds is hatched, and a "Hide canvas extras" toggle hides guides, outlines and other markers.
- Key bindings are recorded by pressing keys, with conflicts flagged as you enter them.
- Image size dialogs show per-layer memory use, and file dialogs list each image format.

### Translation and metadata

- **Simplified Chinese (machine-translated)** covers most of the interface, and Qt's standard buttons and dialogs follow the chosen language. ([#1145](https://github.com/centuryglass/IntraPaint/issues/1145))
- **Standalone metadata editor:** `IntraPaint --metadata <image>` opens only the metadata window, and `--print` writes the metadata to the console. The editor's metadata window can save metadata to the file without re-saving the image. ([#1076](https://github.com/centuryglass/IntraPaint/issues/1076))
- On Linux, `scripts/file_manager_integration.py` adds a "View/edit metadata" action to file managers' right-click menus. ([#1354](https://github.com/centuryglass/IntraPaint/issues/1354))
- .ora files with text layers whose font is missing ask what to do with them.

### Performance

- Selections are stored in tiles and edit quickly even with many regions, and selection-based tools read only the selected area.
- Layer property changes skip raster redraws, and hidden or removed layers free their memory.

### Notable fixes

- Scaling the image scales the selection with it.
- Changing the active layer no longer clears redo or adds undo steps, and a transform handle drag is one undo step.
- Rotated and skewed layers stay smooth on the canvas and when merged down, and layers at whole-number scales stay sharp.
- Zooming keeps the point under the cursor fixed, and Reset view stays accurate after image size changes.
- Several panel docking fixes on Wayland, and panel moves no longer leave a copy behind.
- Clear selected pixels from the layer menu no longer replaces copied content.
- Uncaught errors, including those on worker threads, are logged and shown in the error dialog, which links to GitHub issues.

<details><summary>All changes in this release</summary>

### Features

* Add extra loading widget variations ([#1349](https://github.com/centuryglass/IntraPaint/issues/1349)) ([fdcadbd](https://github.com/centuryglass/IntraPaint/commit/fdcadbd3183de44bc9dc97f6e360cb3f29cafc5e))
* **config:** reserve Escape, Enter and Tab, and note keys other controls use first ([#1261](https://github.com/centuryglass/IntraPaint/issues/1261)) ([5cfc74e](https://github.com/centuryglass/IntraPaint/commit/5cfc74eccc78a4df0555e037686708c292104d14)), closes [#1134](https://github.com/centuryglass/IntraPaint/issues/1134)
* **controlnet:** tooltips on control types, preprocessors and models ([#1430](https://github.com/centuryglass/IntraPaint/issues/1430)) ([39f8208](https://github.com/centuryglass/IntraPaint/commit/39f8208fc53c004c2dd22eeaf75f4b7d714245fa)), closes [#1392](https://github.com/centuryglass/IntraPaint/issues/1392)
* **file formats:** ask what to do with .ora text layers whose font is missing ([#1294](https://github.com/centuryglass/IntraPaint/issues/1294)) ([37625a9](https://github.com/centuryglass/IntraPaint/commit/37625a912bb3589701b070800d19e359fc90393e)), closes [#145](https://github.com/centuryglass/IntraPaint/issues/145)
* **generation:** add a Qt wrapper for running a managed ComfyUI install ([#1348](https://github.com/centuryglass/IntraPaint/issues/1348)) ([62360a9](https://github.com/centuryglass/IntraPaint/commit/62360a9ac1a8b68c6d3497207b8544cb85d0de69))
* **generation:** add a scheduler dropdown under the sampler ([#1311](https://github.com/centuryglass/IntraPaint/issues/1311)) ([05b3455](https://github.com/centuryglass/IntraPaint/commit/05b3455fb3b6e7a78e64820082607d0ee409e866))
* **generation:** build ComfyUI inpainting patches from the backend's unblended output ([#1219](https://github.com/centuryglass/IntraPaint/issues/1219)) ([0d006ec](https://github.com/centuryglass/IntraPaint/commit/0d006ecd6822a1a079782997b6a399080ad979c7)), closes [#924](https://github.com/centuryglass/IntraPaint/issues/924)
* **generation:** start a saved ComfyUI install when it isn't running, and stop it on switch and quit ([#1387](https://github.com/centuryglass/IntraPaint/issues/1387)) ([07df9d7](https://github.com/centuryglass/IntraPaint/commit/07df9d796dcdfb36590dd278682bfb1faca687a2)), closes [#861](https://github.com/centuryglass/IntraPaint/issues/861)
* **generation:** test variations for dropdown generation settings ([#1280](https://github.com/centuryglass/IntraPaint/issues/1280)) ([de41f06](https://github.com/centuryglass/IntraPaint/commit/de41f06113b01cb4796686ab37fa0f903e49c6c0))
* **generation:** test variations for numeric generation settings ([#1242](https://github.com/centuryglass/IntraPaint/issues/1242)) ([8249a04](https://github.com/centuryglass/IntraPaint/commit/8249a0442ef7577e181a4d11e445a3ae3532b2b2))
* **layers:** group selected layers ([#1192](https://github.com/centuryglass/IntraPaint/issues/1192)) ([2e99586](https://github.com/centuryglass/IntraPaint/commit/2e995863f7bb6785b2e8ddb47f5bb283dabf938f))
* **layers:** merge selected layers ([#1230](https://github.com/centuryglass/IntraPaint/issues/1230)) ([a735770](https://github.com/centuryglass/IntraPaint/commit/a73577003ec8aae71ad79460dbd5c10d72de109f))
* **layers:** select multiple layers ([#1085](https://github.com/centuryglass/IntraPaint/issues/1085)) ([0a0d5f7](https://github.com/centuryglass/IntraPaint/commit/0a0d5f7b57bd5cec0dbb36f922a4f597d6776460))
* **layers:** set opacity and blend mode for every selected layer ([#1381](https://github.com/centuryglass/IntraPaint/issues/1381)) ([29dea77](https://github.com/centuryglass/IntraPaint/commit/29dea774c771aa16e7efe8232f711fd29aef9d18)), closes [#1246](https://github.com/centuryglass/IntraPaint/issues/1246)
* **platform:** add a "View/edit metadata" right-click action to Linux file managers ([#1354](https://github.com/centuryglass/IntraPaint/issues/1354)) ([24a5ade](https://github.com/centuryglass/IntraPaint/commit/24a5ade2cc3e0e57cdcdb2d3a3c137ef9c63e58c))
* saved gradients ([#1420](https://github.com/centuryglass/IntraPaint/issues/1420)) ([218755d](https://github.com/centuryglass/IntraPaint/commit/218755dc204231197e3c6c06c757fce1f579fa1b)), closes [#1195](https://github.com/centuryglass/IntraPaint/issues/1195)
* standalone metadata mode (`--metadata`) and metadata-only saves ([#1076](https://github.com/centuryglass/IntraPaint/issues/1076)) ([3ec8221](https://github.com/centuryglass/IntraPaint/commit/3ec82210557baa38ad7e3175b9d7a7cc1247bcca))
* **tools:** add Sample merged to the clone stamp tool ([#1390](https://github.com/centuryglass/IntraPaint/issues/1390)) ([d13a457](https://github.com/centuryglass/IntraPaint/commit/d13a457e78cb6c63b8b087b8abf18e307070b517)), closes [#1225](https://github.com/centuryglass/IntraPaint/issues/1225)
* **tools:** delete button for gradient stops and gradient pattern previews ([#1292](https://github.com/centuryglass/IntraPaint/issues/1292)) ([05afb6e](https://github.com/centuryglass/IntraPaint/commit/05afb6eae8bb46d60823b69c02665235eeb3cc0f)), closes [#1291](https://github.com/centuryglass/IntraPaint/issues/1291)
* **tools:** gradient fills in the fill tool ([#1281](https://github.com/centuryglass/IntraPaint/issues/1281)) ([9888864](https://github.com/centuryglass/IntraPaint/commit/9888864398e56123c410405c944b6046313ac7c9))
* **tools:** gradient outlines and fills in the shape tool ([#1388](https://github.com/centuryglass/IntraPaint/issues/1388)) ([f6ea034](https://github.com/centuryglass/IntraPaint/commit/f6ea034e2d378abb2d044c4101cdd4a77bce97a5)), closes [#1194](https://github.com/centuryglass/IntraPaint/issues/1194)
* **tools:** gradient text and backgrounds in the text tool ([#1449](https://github.com/centuryglass/IntraPaint/issues/1449)) ([5ed0bf1](https://github.com/centuryglass/IntraPaint/commit/5ed0bf1fe567cb84e15bb2431c77d61d4db2314d))
* **tools:** right-click opens a quick stroke card in the brush, pen, eraser and smudge tools ([#1103](https://github.com/centuryglass/IntraPaint/issues/1103)) ([3b7c9b7](https://github.com/centuryglass/IntraPaint/commit/3b7c9b7506ea6430ce30171568a232273fc803a6))
* **tools:** skew layers with the transform tool ([#1217](https://github.com/centuryglass/IntraPaint/issues/1217)) ([71642f4](https://github.com/centuryglass/IntraPaint/commit/71642f4fc8930b3a51f1718c5fde5f46b0074ad6))
* **translation:** add Simplified Chinese batch 1, shared labels and filters ([#1129](https://github.com/centuryglass/IntraPaint/issues/1129)) ([df6d5eb](https://github.com/centuryglass/IntraPaint/commit/df6d5eb155963418991d12d31b9549b34a946cdb))
* **translation:** add Simplified Chinese batch 2, image generation panels ([#1164](https://github.com/centuryglass/IntraPaint/issues/1164)) ([e6d20f9](https://github.com/centuryglass/IntraPaint/commit/e6d20f9a29e6901fd858d45a37d96875bfa861dc))
* **translation:** add Simplified Chinese batch 3, generator setup and error messages ([ee4315f](https://github.com/centuryglass/IntraPaint/commit/ee4315fe131b6ed7ab0aa35b572f0d5dc01f1956))
* **translation:** add Simplified Chinese batch 4, tools and tool panels ([#1221](https://github.com/centuryglass/IntraPaint/issues/1221)) ([80c27df](https://github.com/centuryglass/IntraPaint/commit/80c27df67735a38862c35636cadc47d9e13880cb))
* **translation:** add Simplified Chinese batch 5, layers and color ([#1229](https://github.com/centuryglass/IntraPaint/issues/1229)) ([5a966b1](https://github.com/centuryglass/IntraPaint/commit/5a966b1922b4c96e77c22f66b389d427c38e01ec))
* **translation:** add Simplified Chinese batch 6, windows, menus and dialogs ([#1398](https://github.com/centuryglass/IntraPaint/issues/1398)) ([0d3939e](https://github.com/centuryglass/IntraPaint/commit/0d3939e49a4be007eaef640155d758cb0fbcd7aa))
* **translation:** add Simplified Chinese batch 7, application settings ([#1405](https://github.com/centuryglass/IntraPaint/issues/1405)) ([92a8849](https://github.com/centuryglass/IntraPaint/commit/92a8849bdb006a250bf7b09b4f4b3e67fec21366))
* **translation:** add Simplified Chinese batch 8 part 1, cached tool and panel values ([#1448](https://github.com/centuryglass/IntraPaint/issues/1448)) ([1c5dc21](https://github.com/centuryglass/IntraPaint/commit/1c5dc2102fcb00e0bc79ad5de2709287d6ae7ddb))
* **translation:** add the Simplified Chinese pilot batch ([#1040](https://github.com/centuryglass/IntraPaint/issues/1040)) ([b136521](https://github.com/centuryglass/IntraPaint/commit/b136521e789f3e5e5942e733885cc7313aad58cf))
* turn on "Zoom to changes" by default and hide it when it doesn't apply ([#1046](https://github.com/centuryglass/IntraPaint/issues/1046)) ([98fa3bd](https://github.com/centuryglass/IntraPaint/commit/98fa3bded383778f63e8dd4ab9d01a99341c040a)), closes [#1035](https://github.com/centuryglass/IntraPaint/issues/1035)
* **ui:** add a "Hide canvas extras" toggle ([#1216](https://github.com/centuryglass/IntraPaint/issues/1216)) ([f916e9e](https://github.com/centuryglass/IntraPaint/commit/f916e9ed857e90748c2f4ddcb2280e942ffb411f))
* **ui:** add a Tools menu for choosing the active tool ([#1467](https://github.com/centuryglass/IntraPaint/issues/1467)) ([353d871](https://github.com/centuryglass/IntraPaint/commit/353d8710b1dbf38bf5ecb5c5bab80554c67bd978))
* **ui:** add a view rotation control to the canvas bar ([#1446](https://github.com/centuryglass/IntraPaint/issues/1446)) ([a391ccc](https://github.com/centuryglass/IntraPaint/commit/a391cccdc396ac17f2dfb65ca3719cc7b4c28302))
* **ui:** add Edit &gt; Fill with foreground/background color and Stroke selection ([#1131](https://github.com/centuryglass/IntraPaint/issues/1131)) ([6d493f8](https://github.com/centuryglass/IntraPaint/commit/6d493f803e72fb402bb56943ceebd4a9cadfb507)), closes [#921](https://github.com/centuryglass/IntraPaint/issues/921)
* **ui:** add launch settings and start, stop and restart for launchable backends ([#1441](https://github.com/centuryglass/IntraPaint/issues/1441)) ([47ecd32](https://github.com/centuryglass/IntraPaint/commit/47ecd3268fde069e6ed1e845c99d5097bebbe259))
* **ui:** add ruler guides dragged out of the rulers ([#1147](https://github.com/centuryglass/IntraPaint/issues/1147)) ([78d254b](https://github.com/centuryglass/IntraPaint/commit/78d254bc97993e5781b116a3c2b51c5cbf7bcae9))
* **ui:** cap side panel sections at one shared column width ([#1433](https://github.com/centuryglass/IntraPaint/issues/1433)) ([a26348a](https://github.com/centuryglass/IntraPaint/commit/a26348a30cd766c7b8a2b518f2b098ebe2e91b4e))
* **ui:** compact gradient editor layout ([#1434](https://github.com/centuryglass/IntraPaint/issues/1434)) ([b93cc4a](https://github.com/centuryglass/IntraPaint/commit/b93cc4a0e444af691f37e5e8112ecf0aba81a1d8)), closes [#1431](https://github.com/centuryglass/IntraPaint/issues/1431)
* **ui:** find existing backends and show setup problems with their fixes ([#1389](https://github.com/centuryglass/IntraPaint/issues/1389)) ([7cb80eb](https://github.com/centuryglass/IntraPaint/commit/7cb80eb2e2ffdfaf2e98bb388831eab74ad3a6d0))
* **ui:** fit crowded dock rails with compact buttons and an overflow menu ([#1468](https://github.com/centuryglass/IntraPaint/issues/1468)) ([67ac6cc](https://github.com/centuryglass/IntraPaint/commit/67ac6cc155382889f6fdeff491a2a5b886f1e834)), closes [#955](https://github.com/centuryglass/IntraPaint/issues/955)
* **ui:** hatch layer content that lies outside the image bounds ([#1128](https://github.com/centuryglass/IntraPaint/issues/1128)) ([649eb59](https://github.com/centuryglass/IntraPaint/commit/649eb594959ab379bbb21caf01d3be9744f258c0))
* **ui:** host the Color dock in a DockPanel, so its orientation follows its size ([#1442](https://github.com/centuryglass/IntraPaint/issues/1442)) ([a3e3841](https://github.com/centuryglass/IntraPaint/commit/a3e3841fda21a8b59a1d1022575fd67104f4db06)), closes [#1439](https://github.com/centuryglass/IntraPaint/issues/1439)
* **ui:** let users remove panels and add them back from Window &gt; Panels ([#1456](https://github.com/centuryglass/IntraPaint/issues/1456)) ([661aad8](https://github.com/centuryglass/IntraPaint/commit/661aad8d247ec04ae6dd38d9036e4e93a323421d)), closes [#951](https://github.com/centuryglass/IntraPaint/issues/951)
* **ui:** link the error dialog to GitHub issues and match the app's dialogs ([#1344](https://github.com/centuryglass/IntraPaint/issues/1344)) ([3e459d7](https://github.com/centuryglass/IntraPaint/commit/3e459d7aa2e8a88228c2172da20ad72e259aff5f))
* **ui:** list each image format in the file dialogs' type dropdown ([#1125](https://github.com/centuryglass/IntraPaint/issues/1125)) ([647a29b](https://github.com/centuryglass/IntraPaint/commit/647a29ba3506d39855fad43064e8edb6db40cf14))
* **ui:** load Qt's own translations so standard buttons and dialogs follow the UI language ([#1145](https://github.com/centuryglass/IntraPaint/issues/1145)) ([58f1c62](https://github.com/centuryglass/IntraPaint/commit/58f1c62b38eb3de75975880e8de0c5460c4fdb97))
* **ui:** outline popover panels like floating docks ([#1084](https://github.com/centuryglass/IntraPaint/issues/1084)) ([921c5b7](https://github.com/centuryglass/IntraPaint/commit/921c5b76341203b7756266fb45e13b4ff1f1af85))
* **ui:** put the gradient color pair button on the angle row ([#1436](https://github.com/centuryglass/IntraPaint/issues/1436)) ([57f4ae7](https://github.com/centuryglass/IntraPaint/commit/57f4ae722fc3af7d41c054e82d29efa32e93fa17))
* **ui:** record key bindings by pressing keys and flag conflicts as they are entered ([#1101](https://github.com/centuryglass/IntraPaint/issues/1101)) ([35b41c1](https://github.com/centuryglass/IntraPaint/commit/35b41c1c3fa7b66c334309a8f4ea62dd4960f724))
* **ui:** remove the navigation window button from the canvas bar ([#1455](https://github.com/centuryglass/IntraPaint/issues/1455)) ([1e4e563](https://github.com/centuryglass/IntraPaint/commit/1e4e563d53cde2bb10951e4ed85f0b1cc3d50598)), closes [#1451](https://github.com/centuryglass/IntraPaint/issues/1451)
* **ui:** replace the generator selection window with a list of saved backends ([#1365](https://github.com/centuryglass/IntraPaint/issues/1365)) ([bb470a9](https://github.com/centuryglass/IntraPaint/commit/bb470a9d4bbbc9e63dc42654dd43e89f3be19279))
* **ui:** rotate and flip the main view from the View menu and keys ([#1435](https://github.com/centuryglass/IntraPaint/issues/1435)) ([627a276](https://github.com/centuryglass/IntraPaint/commit/627a27672d0881aed8cafa94eb09a244037e340d))
* **ui:** show per-layer memory in image size dialogs ([#1170](https://github.com/centuryglass/IntraPaint/issues/1170)) ([84594d8](https://github.com/centuryglass/IntraPaint/commit/84594d843ddd0042c52b14b7dcbd5be8c9bd311f))
* **ui:** show the color panel's Save and Remove below the saved colors ([#1428](https://github.com/centuryglass/IntraPaint/issues/1428)) ([fdf1147](https://github.com/centuryglass/IntraPaint/commit/fdf1147c2d23a3eda8d04eaa86a936928c2caa8d)), closes [#1423](https://github.com/centuryglass/IntraPaint/issues/1423)


### Bug Fixes

* **brushes:** apply the brush color's alpha to MyPaint brush strokes ([#1063](https://github.com/centuryglass/IntraPaint/issues/1063)) ([39eea0f](https://github.com/centuryglass/IntraPaint/commit/39eea0fd55b4b3a39367e6410b52fdbbe7c53de5)), closes [#82](https://github.com/centuryglass/IntraPaint/issues/82)
* **config:** allow binding the comma key ([#1167](https://github.com/centuryglass/IntraPaint/issues/1167)) ([98c6a75](https://github.com/centuryglass/IntraPaint/commit/98c6a75af0935ab09c4d0c5395ffde3eab0336c9))
* **config:** describe CLIP skip as skipping text encoder layers ([#1165](https://github.com/centuryglass/IntraPaint/issues/1165)) ([04bacab](https://github.com/centuryglass/IntraPaint/commit/04bacab64c690e2aff4b973990f4872975fc2e1d))
* **config:** stop PySide "Failed to disconnect" warnings when connections are removed twice ([#1309](https://github.com/centuryglass/IntraPaint/issues/1309)) ([5dd89ca](https://github.com/centuryglass/IntraPaint/commit/5dd89ca2886758ce2b6473de824a66a7561b21f7)), closes [#1293](https://github.com/centuryglass/IntraPaint/issues/1293)
* correct the Edit mode description and the WebUI setup guide's first sentence ([#1042](https://github.com/centuryglass/IntraPaint/issues/1042)) ([8d483de](https://github.com/centuryglass/IntraPaint/commit/8d483de1721b8b17d68cbfcad5b4645b2e9dbc4e))
* correct typos in the ComfyUI and WebUI setup guides ([ee4315f](https://github.com/centuryglass/IntraPaint/commit/ee4315fe131b6ed7ab0aa35b572f0d5dc01f1956))
* don't crash building soft inpainting hint without Ink style ([#1116](https://github.com/centuryglass/IntraPaint/issues/1116)) ([d16f270](https://github.com/centuryglass/IntraPaint/commit/d16f270c46ee7862b613f6bb68cac41f3c8ebbfe)), closes [#1115](https://github.com/centuryglass/IntraPaint/issues/1115)
* **generation:** load the GLID web generator when --mode auto finds the web service ([#1080](https://github.com/centuryglass/IntraPaint/issues/1080)) ([feef69b](https://github.com/centuryglass/IntraPaint/commit/feef69bd43620456040045499375040c59e57e77))
* **generation:** restore limited-context crops whose size matches the generation area ([#1255](https://github.com/centuryglass/IntraPaint/issues/1255)) ([d6370dc](https://github.com/centuryglass/IntraPaint/commit/d6370dcdf259b20e47bddff0bc682aad350a1886)), closes [#1251](https://github.com/centuryglass/IntraPaint/issues/1251)
* **generation:** show and save limited-context inpaint results at the resolution they were generated at ([#1250](https://github.com/centuryglass/IntraPaint/issues/1250)) ([17c0174](https://github.com/centuryglass/IntraPaint/commit/17c0174a58ed94a71a2f6fe9e1232a540f95750b)), closes [#1088](https://github.com/centuryglass/IntraPaint/issues/1088)
* **generation:** stop --mode auto probing after a default --server_url match ([#1082](https://github.com/centuryglass/IntraPaint/issues/1082)) ([207d9b4](https://github.com/centuryglass/IntraPaint/commit/207d9b45dbdebbe1579680e32a4d3c477e72afa3))
* **generation:** stop clicks on the selector's bars from picking an option ([#1273](https://github.com/centuryglass/IntraPaint/issues/1273)) ([d4ced2c](https://github.com/centuryglass/IntraPaint/commit/d4ced2cc884bf3da8f191e18ea9b7ef54ef583fc))
* **generation:** stop the WebUI availability check from opening the login prompt ([#1474](https://github.com/centuryglass/IntraPaint/issues/1474)) ([3b8577a](https://github.com/centuryglass/IntraPaint/commit/3b8577abbf7c186768099d8fcb4a0192bdbbf622)), closes [#1315](https://github.com/centuryglass/IntraPaint/issues/1315)
* handle empty key bindings in hints and tooltips ([#1043](https://github.com/centuryglass/IntraPaint/issues/1043)) ([0c1c6e8](https://github.com/centuryglass/IntraPaint/commit/0c1c6e881819b74ab61b9203be9ce9677bff8d4f))
* keep a loaded TIFF's metadata copyable, so saving after opening a TIFF works ([#1068](https://github.com/centuryglass/IntraPaint/issues/1068)) ([b916a76](https://github.com/centuryglass/IntraPaint/commit/b916a76f11f9488f49e0049c0029dc059372a59c))
* keep the active layer outline thin on scaled layers ([#1213](https://github.com/centuryglass/IntraPaint/issues/1213)) ([3a061b1](https://github.com/centuryglass/IntraPaint/commit/3a061b18d247b8c2a316e7e92be6e76588a8f59d))
* **layers:** changing the active layer no longer clears redo or adds undo steps ([#1252](https://github.com/centuryglass/IntraPaint/issues/1252)) ([02fd3f9](https://github.com/centuryglass/IntraPaint/commit/02fd3f914aee918aa5b55f1fef87e5f34b684c52)), closes [#1245](https://github.com/centuryglass/IntraPaint/issues/1245)
* **layers:** join layer-name lists in errors with the translated separator ([#1263](https://github.com/centuryglass/IntraPaint/issues/1263)) ([47382e9](https://github.com/centuryglass/IntraPaint/commit/47382e998c61cce4024fc3938bfcf4308d0bd4dd)), closes [#1228](https://github.com/centuryglass/IntraPaint/issues/1228)
* **layers:** keep alpha lock when inpainting past a layer's edge ([#1342](https://github.com/centuryglass/IntraPaint/issues/1342)) ([fbe37c2](https://github.com/centuryglass/IntraPaint/commit/fbe37c25289fe2e7ad1915e07d07f469f24292e4)), closes [#732](https://github.com/centuryglass/IntraPaint/issues/732)
* **layers:** keep layers at uneven whole-number scales sharp, and keep scaled layers' edges when expanding the canvas ([#1198](https://github.com/centuryglass/IntraPaint/issues/1198)) ([9562b60](https://github.com/centuryglass/IntraPaint/commit/9562b6066ee1e335c2b11f4d9c187292df94872d)), closes [#1143](https://github.com/centuryglass/IntraPaint/issues/1143)
* **layers:** smooth-sample rotated layers when merging down ([#1458](https://github.com/centuryglass/IntraPaint/issues/1458)) ([4e9578c](https://github.com/centuryglass/IntraPaint/commit/4e9578cbe75961f5ee596a318f90ea538a1b0209))
* **layers:** stop the layer menu's Clear selected pixels from replacing copied content ([#1284](https://github.com/centuryglass/IntraPaint/issues/1284)) ([fba38f8](https://github.com/centuryglass/IntraPaint/commit/fba38f84fc331b68644ff329bbaabe3466264a15))
* log every uncaught exception and show worker-thread errors in the error dialog ([#1041](https://github.com/centuryglass/IntraPaint/issues/1041)) ([32d8cbf](https://github.com/centuryglass/IntraPaint/commit/32d8cbf3c6d4cbe1a60119def5bdcd242134f380)), closes [#912](https://github.com/centuryglass/IntraPaint/issues/912)
* **menus:** keep each generator's menu actions calling that generator ([#1264](https://github.com/centuryglass/IntraPaint/issues/1264)) ([6bf89f0](https://github.com/centuryglass/IntraPaint/commit/6bf89f05971f20785ce38205f496dc844cd8ffff)), closes [#1257](https://github.com/centuryglass/IntraPaint/issues/1257)
* respect the animation setting in line and path previews ([#1360](https://github.com/centuryglass/IntraPaint/issues/1360)) ([ee945f5](https://github.com/centuryglass/IntraPaint/commit/ee945f53e38f51590743fc3844aea3000e961241))
* **scripts:** stop the gh issue cache fetch dropping issues past 500 ([#1461](https://github.com/centuryglass/IntraPaint/issues/1461)) ([4411d16](https://github.com/centuryglass/IntraPaint/commit/4411d1645a01a5d4841d0ce82587f31bf63c89bb))
* **selection:** scale the selection mask when scaling the image ([#1304](https://github.com/centuryglass/IntraPaint/issues/1304)) ([48a641a](https://github.com/centuryglass/IntraPaint/commit/48a641a2b4ec0baff6a806dae99ec16dc24d800b)), closes [#1303](https://github.com/centuryglass/IntraPaint/issues/1303)
* **settings:** correct setting descriptions that name hidden option values or stale UI ([#1404](https://github.com/centuryglass/IntraPaint/issues/1404)) ([8c6e400](https://github.com/centuryglass/IntraPaint/commit/8c6e400fc48e4904ccfc654c54803f1f5e7dd7c7))
* stop logging pattern and brush errors on first launch ([#1341](https://github.com/centuryglass/IntraPaint/issues/1341)) ([7466580](https://github.com/centuryglass/IntraPaint/commit/746658040daa2697eda11c3b476d43f6f743dd98))
* **test:** free AsyncTask closures and test lambdas that kept ImageStacks alive ([#1083](https://github.com/centuryglass/IntraPaint/issues/1083)) ([b15fa9f](https://github.com/centuryglass/IntraPaint/commit/b15fa9f47f86f67ebef33e5581013b51662a9373))
* **test:** name settings window captures after the untranslated category ([#1079](https://github.com/centuryglass/IntraPaint/issues/1079)) ([57359c5](https://github.com/centuryglass/IntraPaint/commit/57359c5ad0a40ee27acb2d0211d37729c14fb343))
* **tools:** keep a flipped layer flipped when its width or height is typed ([#1210](https://github.com/centuryglass/IntraPaint/issues/1210)) ([f626be2](https://github.com/centuryglass/IntraPaint/commit/f626be2b1a656ad447d69ef334d080a2e13b3086))
* **tools:** keep a layer's skew through transform panel edits and menu rotate/flip ([#1138](https://github.com/centuryglass/IntraPaint/issues/1138)) ([8e39622](https://github.com/centuryglass/IntraPaint/commit/8e39622759fd05bd1f8a9140e39a0f06b238678b)), closes [#1121](https://github.com/centuryglass/IntraPaint/issues/1121)
* **tools:** let Revert restore a layer group's transform after the group moves ([#1211](https://github.com/centuryglass/IntraPaint/issues/1211)) ([07abde4](https://github.com/centuryglass/IntraPaint/commit/07abde405ac263ea5ed6c0c465804a2403e9d2fe))
* **tools:** make a transform handle drag one undo step ([#1215](https://github.com/centuryglass/IntraPaint/issues/1215)) ([6c237d0](https://github.com/centuryglass/IntraPaint/commit/6c237d087a5685b47b40f95081c530e15fd4ad09))
* **tools:** make the transform tool's scale and rotate arrows visible on any background ([#1443](https://github.com/centuryglass/IntraPaint/issues/1443)) ([c1d8d79](https://github.com/centuryglass/IntraPaint/commit/c1d8d799bab5dc74fa9af2f785590de8f26de733))
* **tools:** reveal pen pressure links in every stroke panel and card once a tablet is seen ([#1120](https://github.com/centuryglass/IntraPaint/issues/1120)) ([8c2d708](https://github.com/centuryglass/IntraPaint/commit/8c2d70823493f6a55d2f2e52b1a839762f1c1fc0)), closes [#1119](https://github.com/centuryglass/IntraPaint/issues/1119)
* **tools:** stop the brush line preview lingering after line mode ends ([#1463](https://github.com/centuryglass/IntraPaint/issues/1463)) ([057a8ec](https://github.com/centuryglass/IntraPaint/commit/057a8ec8df318a7f94179a13a8fdb5fa7a5d6520))
* **tools:** update brush cursor when the active layer is hidden or shown ([#1118](https://github.com/centuryglass/IntraPaint/issues/1118)) ([4c08b4b](https://github.com/centuryglass/IntraPaint/commit/4c08b4b4dfe6e31a6f7e9b53065c4437304cd243)), closes [#1117](https://github.com/centuryglass/IntraPaint/issues/1117)
* **ui:** always smooth rotated and skewed layers on the canvas below 16x zoom ([#1260](https://github.com/centuryglass/IntraPaint/issues/1260)) ([47748ac](https://github.com/centuryglass/IntraPaint/commit/47748ac41e6f9f9335f70f89720ea8f6fad01b72)), closes [#1144](https://github.com/centuryglass/IntraPaint/issues/1144)
* **ui:** close a floated panel's old place right away on Wayland ([#1271](https://github.com/centuryglass/IntraPaint/issues/1271)) ([916ec90](https://github.com/centuryglass/IntraPaint/commit/916ec901ef40dd44cebe0acb839cf43760d2a1b3))
* **ui:** drop a panel's stale minimum size when its content shrinks ([#1328](https://github.com/centuryglass/IntraPaint/issues/1328)) ([bcb115c](https://github.com/centuryglass/IntraPaint/commit/bcb115cceb8d9a2f5ebeffacce4d2b2d94c06ba7))
* **ui:** keep drag selection outlines thin when zoomed in ([#1460](https://github.com/centuryglass/IntraPaint/issues/1460)) ([216d6b6](https://github.com/centuryglass/IntraPaint/commit/216d6b6d35f26b9638a55d945ca9359468be393b))
* **ui:** keep floating panels in place while the image selector shows ([#1407](https://github.com/centuryglass/IntraPaint/issues/1407)) ([7837d4d](https://github.com/centuryglass/IntraPaint/commit/7837d4dac648b6aa3d5049b8d287e9d8d899796c)), closes [#1323](https://github.com/centuryglass/IntraPaint/issues/1323)
* **ui:** keep Reset view accurate after image size changes, and track the view position in one place ([#1097](https://github.com/centuryglass/IntraPaint/issues/1097)) ([6d6808b](https://github.com/centuryglass/IntraPaint/commit/6d6808b2a8d68a2dbac8a660cdc3d18e9a383702)), closes [#1075](https://github.com/centuryglass/IntraPaint/issues/1075)
* **ui:** keep the color panel's ring out of the next strip column ([#1437](https://github.com/centuryglass/IntraPaint/issues/1437)) ([abe3ab6](https://github.com/centuryglass/IntraPaint/commit/abe3ab664ea72014adf5d66c8d0ae6c57f8cc466))
* **ui:** keep the point under the cursor fixed when zooming, and don't divide by zero before content_size is set ([#1062](https://github.com/centuryglass/IntraPaint/issues/1062)) ([fe7e356](https://github.com/centuryglass/IntraPaint/commit/fe7e356d78781341be3f528f4179f33b633b5265))
* **ui:** keep translated menu titles containing "." from splitting into extra submenus ([#1256](https://github.com/centuryglass/IntraPaint/issues/1256)) ([74bc76e](https://github.com/centuryglass/IntraPaint/commit/74bc76e8d9e5e0b65fa3f482d8e8e7218995a003)), closes [#1008](https://github.com/centuryglass/IntraPaint/issues/1008)
* **ui:** let focused number fields keep their navigation keys ([#1150](https://github.com/centuryglass/IntraPaint/issues/1150)) ([9a71b77](https://github.com/centuryglass/IntraPaint/commit/9a71b77675317ea8d9dd0aa80cda29071baa428c))
* **ui:** let the brush dynamics description span its section ([#1214](https://github.com/centuryglass/IntraPaint/issues/1214)) ([d67bfda](https://github.com/centuryglass/IntraPaint/commit/d67bfda1fa97f7c59f298d0c9db08f0ca0b2e066))
* **ui:** list the edges in Window &gt; Move all panels to edge ([#1069](https://github.com/centuryglass/IntraPaint/issues/1069)) ([34e2fba](https://github.com/centuryglass/IntraPaint/commit/34e2fba58cc844388fe0d1037e76b61bd9a40284))
* **ui:** localize separators between display list items ([#1171](https://github.com/centuryglass/IntraPaint/issues/1171)) ([4048d22](https://github.com/centuryglass/IntraPaint/commit/4048d22df2725a1e7143774cb3b8dfdcd6b8892e))
* **ui:** place panels dragged onto a dock rail on Wayland ([#1269](https://github.com/centuryglass/IntraPaint/issues/1269)) ([58a4cec](https://github.com/centuryglass/IntraPaint/commit/58a4cecae9cfa3b62f61704b38ba3ca4a5275f4a))
* **ui:** size the settings and generator windows from their content ([#1462](https://github.com/centuryglass/IntraPaint/issues/1462)) ([b11a95f](https://github.com/centuryglass/IntraPaint/commit/b11a95f390922cc16790c75ca7c82344ad321182))
* **ui:** stop a resize during panel planning from fixing a stale minimum size ([#1310](https://github.com/centuryglass/IntraPaint/issues/1310)) ([d2157df](https://github.com/centuryglass/IntraPaint/commit/d2157df3bc8896ec2436ca1f2602498b088735ac))
* **ui:** stop panel moves from leaving a copy of the panel in its old place ([#1266](https://github.com/centuryglass/IntraPaint/issues/1266)) ([09a82ff](https://github.com/centuryglass/IntraPaint/commit/09a82ffab824221f393ab9d156328168522085ce))
* **ui:** title a failed generation "Image generation failed", not "Inpainting failure" ([#1399](https://github.com/centuryglass/IntraPaint/issues/1399)) ([2605215](https://github.com/centuryglass/IntraPaint/commit/2605215c3d3d036ed9e079a9f734efa7c5544fbb))
* **ui:** use Qt plural forms for counted display text ([#1061](https://github.com/centuryglass/IntraPaint/issues/1061)) ([45c1456](https://github.com/centuryglass/IntraPaint/commit/45c14560ad9ce7cce09988c712942e74e8b356b4))
* **ui:** widen dialog control columns instead of clipping long size labels ([#1243](https://github.com/centuryglass/IntraPaint/issues/1243)) ([5cfffee](https://github.com/centuryglass/IntraPaint/commit/5cfffeead5b3fa347521cf730ebecb5812888066)), closes [#1166](https://github.com/centuryglass/IntraPaint/issues/1166)


### Performance Improvements

* **layers:** skip raster redraws on property changes and free rasters of hidden or removed layers ([#1066](https://github.com/centuryglass/IntraPaint/issues/1066)) ([bc69106](https://github.com/centuryglass/IntraPaint/commit/bc6910696417dfd9e39849a675e667c26bd31ead))
* **selection:** keep selection edits fast on selections with many regions ([#1258](https://github.com/centuryglass/IntraPaint/issues/1258)) ([63a5adc](https://github.com/centuryglass/IntraPaint/commit/63a5adc14c1b72cd832ac42ab0d14ef07e449854)), closes [#672](https://github.com/centuryglass/IntraPaint/issues/672)
* **selection:** read only the selected area in fill, stroke, copy and selection tools ([#1320](https://github.com/centuryglass/IntraPaint/issues/1320)) ([c59f498](https://github.com/centuryglass/IntraPaint/commit/c59f4986406200135369d99085f9eddc762b0719))
* **selection:** store the selection mask in tiles ([#1313](https://github.com/centuryglass/IntraPaint/issues/1313)) ([b3606da](https://github.com/centuryglass/IntraPaint/commit/b3606da7a4699d60857ed342db43178d18796b68)), closes [#1175](https://github.com/centuryglass/IntraPaint/issues/1175)

</details>

## [1.5.0](https://github.com/centuryglass/IntraPaint/compare/v1.4.0...v1.5.0) (2026-11-17)

1.5.0 is a large release. Most of the interface has been redesigned, there are new file formats and generation options, and many long-standing bugs are fixed. The highlights are below, and the complete list of changes follows them.

### Upgrading from 1.4

- **Default keyboard shortcuts follow common editor conventions.** Old bindings stay as second keys where they are still free. Shortcuts you customized keep your settings. ([#807](https://github.com/centuryglass/IntraPaint/issues/807))
  - Hold Space and left-drag to pan. Ctrl-drag panning and its modifier setting are gone.
  - The speed modifier key is gone. Shift+arrow keys move further, brush size steps scale with the brush size, and the 1-0 keys set brush opacity.
  - Select image generator is Ctrl+F4.
- **Some controls were renamed:** "Interrogate" is "Describe", "Inpaint full resolution" padding is "Context", the selection fill tool is "Magic wand", and guidance is "CFG scale" everywhere.
- **Config files keep only the settings you changed**, plus a version number, so a changed default now reaches installs that never customized it. ([#636](https://github.com/centuryglass/IntraPaint/issues/636))

### Interface

- **Dockable panels.** Panels dock to any window edge, tab together, or float. Each edge has an icon rail for switching panels, which you can also drag to move them. Window > Layouts saves named layouts, and the default layout is picked to suit the window size.
- **Every panel was redesigned** to fit the space it's given, switching between side and strip layouts and collapsing sections to summaries when space is short: tools, generation, layers, color, ControlNet, MyPaint brushes, text, shapes and the selection tools.
- **Live stroke previews** with the real brush in the Draw, Eraser, Smudge, Clone stamp and Filter panels.
- **Reorganized menus.** The menu bar has new Layer, Select, Generation, View and Window menus. New items include File > Open Recent, View > Full screen, Edit > Copy merged (Ctrl+Shift+C), Filters > Repeat last filter (Ctrl+F), Edit > Keyboard shortcuts, and About, bug report and release notes entries in Help.
- **Redesigned dialogs:** settings (with a category sidebar and search), new image, image scale, resize canvas (with an anchor grid and a draggable preview), filters (with a side-by-side preview and compare), and the generated image selector.
- **Rich tooltips** show key bindings as keycaps. Message boxes have titles, icons and buttons named for their actions.
- **UI language setting,** with machine-translated languages labeled as such.
- Images dropped on the window open, and IntraPaint asks to save only when there are unsaved changes.

### Image generation and inpainting

- **Soft inpainting** (WebUI Soft Inpainting script or ComfyUI's DifferentialDiffusion) and a **mask blur** control, so inpainting results blend without a hard edge.
- **Inpainting results are applied as patches**, so other layers are no longer copied into the target layer. When the target layer can't show a result correctly, the result goes on a new top layer.
- **Reopen the last batch** of generated options (Shift+F4), keeping the original content, with an option to use the current content instead.
- **Searchable LoRA card grid** with a weight slider, and a rebuilt ControlNet panel that shows the enabled unit count while it is hidden.
- The generation area tool, prompt style window and loading indicators were redesigned, and you can type multi-digit numbers to pick generated options past 9.

### Layers, files and metadata

- **Animated images:** GIF, WebP, APNG and AVIF open as one layer per frame, and the top-level layers save back as an animation. Multi-page TIFFs open one layer per page.
- **Crash recovery:** IntraPaint autosaves a recovery copy while you edit and offers to restore it after a crash.
- **Metadata is kept:** EXIF, XMP, IPTC, DPI and every A1111 generation field survive saving, including in .ora files. A new window views and edits image metadata, and IntraPaint warns before a save would drop metadata or layers.
- .ora files keep other programs' data when re-saved, and embedded non-sRGB color profiles are converted on load.
- Image > Transform flips and rotates the whole image.

### Tools

- Selection tools gain replace and intersect modes with Shift and Alt modifiers, and show the selection's bounds.
- Brush size shows as an outline with a crosshair, and Alt + right-drag changes it.
- Right-click picks the background color with the eyedropper, and lists the layers under the cursor in the layer transform tool.
- The shape, text and new image tools use the foreground and background colors.
- On native Wayland, the color picker can pick screen colors through the desktop portal.

### Performance

- Layer groups and the canvas re-render only the tiles and areas that changed.
- Selections trace and edit much faster on large images.
- Saving and filter previews run off the UI thread.
- Idle CPU use is lower: the dock tab bar no longer loops on relayout, and hotkeys are polled only while the window is active.

### Notable fixes

- Erasing or merging down onto an alpha-locked layer no longer changes its colors or alpha. Merging down onto a translucent layer keeps the merged layer's strength.
- Blur and sharpen no longer darken edges next to transparency, and contrast gives the same result on a selection as on the whole image.
- Hue, Saturation, Color and Luminosity layers no longer darken pixels outside the layer.
- Clone stamp with a fixed source stays aligned near the left and top edges.
- Finished group transforms no longer affect layers added to the group later.
- Opening an image asks about unsaved changes first, and opening or creating an image clears the undo history.
- Saving keeps XMP, IPTC and the JPEG comment, and warns when a flat save of a lone layer group would lose layers.
- Shape tool settings survive a language change, and seed field edits are saved as numbers.
- MyPaint brushes with slow tracking start each stroke at its first point.

<details><summary>All changes in this release</summary>

### Features

* add Image &gt; Transform to flip and rotate the whole image ([#980](https://github.com/centuryglass/IntraPaint/issues/980)) ([a260035](https://github.com/centuryglass/IntraPaint/commit/a2600355c5264679aa079d65668616302b044fd0))
* autosave a crash recovery copy and offer to restore it ([#790](https://github.com/centuryglass/IntraPaint/issues/790)) ([9b2bb54](https://github.com/centuryglass/IntraPaint/commit/9b2bb546b497ba6cf0fce360d63fe90e1ade45ee)), closes [#726](https://github.com/centuryglass/IntraPaint/issues/726)
* **color:** pick screen colors on native Wayland through the desktop portal ([#1017](https://github.com/centuryglass/IntraPaint/issues/1017)) ([d6e172f](https://github.com/centuryglass/IntraPaint/commit/d6e172f938c2e5b62e3eefa373259ac80dc5ef0e))
* **config:** allow any key binding to be left empty ([#1001](https://github.com/centuryglass/IntraPaint/issues/1001)) ([076c41a](https://github.com/centuryglass/IntraPaint/commit/076c41a88d5fcc330340f1d04c5e9a17c66628ec)), closes [#979](https://github.com/centuryglass/IntraPaint/issues/979)
* **config:** save only non-default values and version saved config files ([#636](https://github.com/centuryglass/IntraPaint/issues/636)) ([9b16b3f](https://github.com/centuryglass/IntraPaint/commit/9b16b3ff286f47cf5e4bbd7dee5fa9508c321988)), closes [#624](https://github.com/centuryglass/IntraPaint/issues/624)
* **controlnet:** rebuild the ControlNet tab with unit state on its tabs and a summary for units that are off ([#537](https://github.com/centuryglass/IntraPaint/issues/537)) ([1646623](https://github.com/centuryglass/IntraPaint/commit/1646623b7dcb7b970bec6b2d95e7323e4130e338))
* **edit:** add Copy merged, bound to Ctrl+Shift+C ([#993](https://github.com/centuryglass/IntraPaint/issues/993)) ([c6e08ff](https://github.com/centuryglass/IntraPaint/commit/c6e08ffb4516f24de0658932a44cf8fa00108f58))
* **eraser:** preview erasing in the Eraser panel ([#431](https://github.com/centuryglass/IntraPaint/issues/431)) ([b2c0d1b](https://github.com/centuryglass/IntraPaint/commit/b2c0d1b6949ddd62397a9165f6846e8e7b047bbf))
* **file formats:** save top-level layers as an animated GIF, WebP, APNG or AVIF ([#650](https://github.com/centuryglass/IntraPaint/issues/650)) ([552899e](https://github.com/centuryglass/IntraPaint/commit/552899ed36decb849da8d2ad8cf519ed776a8068))
* **file-formats:** add an image metadata model that keeps every A1111 field ([#825](https://github.com/centuryglass/IntraPaint/issues/825)) ([d226025](https://github.com/centuryglass/IntraPaint/commit/d226025bc3d1da131bd4bf7bda9adc7bc1b3448c))
* **filters:** add Filters &gt; Repeat last filter (Ctrl+F) ([#977](https://github.com/centuryglass/IntraPaint/issues/977)) ([e3397b5](https://github.com/centuryglass/IntraPaint/commit/e3397b516b0214253f2611807da9839291a1dbf1)), closes [#918](https://github.com/centuryglass/IntraPaint/issues/918)
* **filters:** put the filter dialog's preview beside its controls, fit to the screen, with compare ([#768](https://github.com/centuryglass/IntraPaint/issues/768)) ([e5d1819](https://github.com/centuryglass/IntraPaint/commit/e5d1819806944f1de2c03e73b18c09b92a9ad796))
* follow editor key conventions, add Space-to-pan, remove the speed modifier ([#807](https://github.com/centuryglass/IntraPaint/issues/807)) ([9f12453](https://github.com/centuryglass/IntraPaint/commit/9f12453d8dc56956a4d2a4864c2e9c8e78d3cf62))
* **generation:** add soft inpainting option for Stable Diffusion inpainting ([#700](https://github.com/centuryglass/IntraPaint/issues/700)) ([bab490e](https://github.com/centuryglass/IntraPaint/commit/bab490e83e0c1fe19746bd5a76954a79f0600f63))
* **generation:** apply results on a new top layer when the target can't show them correctly ([#858](https://github.com/centuryglass/IntraPaint/issues/858)) ([f4c4323](https://github.com/centuryglass/IntraPaint/commit/f4c4323976f1cf6bca8ad31316501279fde3669f))
* **generation:** arrange the generation panel by how often each control is used ([#477](https://github.com/centuryglass/IntraPaint/issues/477)) ([e401127](https://github.com/centuryglass/IntraPaint/commit/e40112730af5e75c7201478163258ff69fc335e7)), closes [#450](https://github.com/centuryglass/IntraPaint/issues/450) [#321](https://github.com/centuryglass/IntraPaint/issues/321)
* **generation:** keep the original content when reopening a batch and add a current-content option ([#847](https://github.com/centuryglass/IntraPaint/issues/847)) ([f662f79](https://github.com/centuryglass/IntraPaint/commit/f662f791cf0e98c174fb8c2bf207664aea52775a))
* **generation:** redesign the generated image selector ([#608](https://github.com/centuryglass/IntraPaint/issues/608)) ([f90c901](https://github.com/centuryglass/IntraPaint/commit/f90c901e643efaeb67735d6dd253776bf6a33c4e)), closes [#326](https://github.com/centuryglass/IntraPaint/issues/326)
* **generation:** show when tiling is on, and ignore inpaint full resolution while it is ([#534](https://github.com/centuryglass/IntraPaint/issues/534)) ([52ed341](https://github.com/centuryglass/IntraPaint/commit/52ed341c410e8bba2cab671330825ae0fc116e52))
* **inpaint:** mask blur control, and inpainting results without a hard edge ([#339](https://github.com/centuryglass/IntraPaint/issues/339)) ([9c34ef9](https://github.com/centuryglass/IntraPaint/commit/9c34ef9e6cc1204274c8ca71734f448ab961efe4))
* keep EXIF, XMP, IPTC and DPI in .ora files ([#902](https://github.com/centuryglass/IntraPaint/issues/902)) ([a6d66df](https://github.com/centuryglass/IntraPaint/commit/a6d66dfede6345a1409f8bc657cbeb0d159cd62a)), closes [#890](https://github.com/centuryglass/IntraPaint/issues/890)
* **layers:** add a selected-layer header, uniform rows and an image strip to the layer panel ([#596](https://github.com/centuryglass/IntraPaint/issues/596)) ([a3c5acd](https://github.com/centuryglass/IntraPaint/commit/a3c5acdf5a2c7a8b36a516fbaf23d3505bd17ace)), closes [#319](https://github.com/centuryglass/IntraPaint/issues/319)
* **layers:** add NonDestructiveLayer base and .ora extension hooks ([#702](https://github.com/centuryglass/IntraPaint/issues/702)) ([5a4db17](https://github.com/centuryglass/IntraPaint/commit/5a4db1726e3f4c46fecc841bf900fe8dfb9578ed))
* **layers:** grouped context menu, Duplicate, F2 rename, drop hints and thumbnail size ([#640](https://github.com/centuryglass/IntraPaint/issues/640)) ([d282a9b](https://github.com/centuryglass/IntraPaint/commit/d282a9bb0e192cc2686c0f7b4b5a574d4f75e1c5)), closes [#320](https://github.com/centuryglass/IntraPaint/issues/320)
* **layers:** show a layer's size and position in its thumbnail's tooltip ([#757](https://github.com/centuryglass/IntraPaint/issues/757)) ([ee02f55](https://github.com/centuryglass/IntraPaint/commit/ee02f55f3ebdec75fda056935924d41b24b6ecf1))
* **navigation:** segmented mode toggle, dimmed outside view and an aspect-fit viewer ([#539](https://github.com/centuryglass/IntraPaint/issues/539)) ([ddac1f6](https://github.com/centuryglass/IntraPaint/commit/ddac1f60bb98ac1d9426dd979fccb41947e4e715))
* open animated GIF, WebP, APNG and AVIF files as one layer per frame ([#331](https://github.com/centuryglass/IntraPaint/issues/331)) ([43c571c](https://github.com/centuryglass/IntraPaint/commit/43c571c8a6cbbc2b9a1ce65511d87fdf64beef66)), closes [#329](https://github.com/centuryglass/IntraPaint/issues/329)
* **ora:** keep other programs' data when re-saving .ora files ([#740](https://github.com/centuryglass/IntraPaint/issues/740)) ([6e0f5f7](https://github.com/centuryglass/IntraPaint/commit/6e0f5f7111c79046cf8286515317c3c001bb5361))
* Reopen the last batch of generated image options ([#300](https://github.com/centuryglass/IntraPaint/issues/300)) ([2da6bd5](https://github.com/centuryglass/IntraPaint/commit/2da6bd5a2575f7207d57bcfab5e2b867614c8148))
* **scripts:** add --edit-mode flag to capture_ui.py ([#428](https://github.com/centuryglass/IntraPaint/issues/428)) ([f1a683c](https://github.com/centuryglass/IntraPaint/commit/f1a683cfaef47c8a6ba33648045de1836ad7b1c4))
* **scripts:** export the loading preview as a looping GIF ([#442](https://github.com/centuryglass/IntraPaint/issues/442)) ([1da9b54](https://github.com/centuryglass/IntraPaint/commit/1da9b540808aabfa62ec4b794c0656dca4e673c6))
* **selection:** add replace/intersect modes and Shift/Alt modifiers to selection tools ([#287](https://github.com/centuryglass/IntraPaint/issues/287)) ([9c59120](https://github.com/centuryglass/IntraPaint/commit/9c591202087188d24c872f70cf0b6c2441f2aed2))
* **selection:** show the selection's bounds in the Selection section ([#835](https://github.com/centuryglass/IntraPaint/issues/835)) ([0d3fefe](https://github.com/centuryglass/IntraPaint/commit/0d3fefe8ef07f2f3ace42dfb96fb9eaff3582921)), closes [#756](https://github.com/centuryglass/IntraPaint/issues/756)
* **tools:** change brush size with Alt + right-drag ([#994](https://github.com/centuryglass/IntraPaint/issues/994)) ([869fa3b](https://github.com/centuryglass/IntraPaint/commit/869fa3b560c7b6aebdd3d2c59a85a94a75c7f2d1)), closes [#749](https://github.com/centuryglass/IntraPaint/issues/749)
* **tools:** edit context pins with the right button in every selection tool ([#328](https://github.com/centuryglass/IntraPaint/issues/328)) ([ae0b9be](https://github.com/centuryglass/IntraPaint/commit/ae0b9beb23411c1212d818bc2a4513fa1743742c))
* **tools:** eyedropper right-click picks the background color ([#707](https://github.com/centuryglass/IntraPaint/issues/707)) ([0af5f7c](https://github.com/centuryglass/IntraPaint/commit/0af5f7ce74cc6c841330246327511bdf5a50654a))
* **tools:** mark the clone stamp source with a dashed outline and crosshair ([#855](https://github.com/centuryglass/IntraPaint/issues/855)) ([78bbc14](https://github.com/centuryglass/IntraPaint/commit/78bbc1460e53d1fe92250ac1f91c4a04fba10945))
* **tools:** right-click lists layers under the cursor in the layer transform tool ([#738](https://github.com/centuryglass/IntraPaint/issues/738)) ([57a5b05](https://github.com/centuryglass/IntraPaint/commit/57a5b052a9745a03b6a0cbd773e2a2aa2d2bfc3c))
* **tools:** show brush size with an outline and a fixed-size crosshair ([#748](https://github.com/centuryglass/IntraPaint/issues/748)) ([adf58d6](https://github.com/centuryglass/IntraPaint/commit/adf58d655a1d7ecc78ac88ba39167af6134e51d5)), closes [#745](https://github.com/centuryglass/IntraPaint/issues/745)
* **tools:** show the text layer's top-left corner in the Text tool's X/Y ([#908](https://github.com/centuryglass/IntraPaint/issues/908)) ([618db8c](https://github.com/centuryglass/IntraPaint/commit/618db8cc0334a3d4ac78be01b238aff00c90ec70)), closes [#907](https://github.com/centuryglass/IntraPaint/issues/907)
* **tools:** show the transformation origin's position in the Transform panel's X/Y ([#903](https://github.com/centuryglass/IntraPaint/issues/903)) ([3e4516c](https://github.com/centuryglass/IntraPaint/commit/3e4516c308a8d3d101fbfeb3fafb851442e16743)), closes [#124](https://github.com/centuryglass/IntraPaint/issues/124)
* **tools:** use the foreground and background colors in the shape, text and new image tools ([#793](https://github.com/centuryglass/IntraPaint/issues/793)) ([f28fdc3](https://github.com/centuryglass/IntraPaint/commit/f28fdc3b0d360b509fd757f21cba85392abbc9be))
* **translation:** check markup and accelerators and stop unfinished drafts shipping ([#765](https://github.com/centuryglass/IntraPaint/issues/765)) ([f8ec574](https://github.com/centuryglass/IntraPaint/commit/f8ec5745c12347215a17ee42de78cbc95fc18163)), closes [#674](https://github.com/centuryglass/IntraPaint/issues/674)
* type multi-digit numbers to focus generated options past 9 ([#795](https://github.com/centuryglass/IntraPaint/issues/795)) ([4bfcb58](https://github.com/centuryglass/IntraPaint/commit/4bfcb5886cd67acbcaa18f0dc3811925a4f52ab1))
* **ui:** add --language to capture_ui.py ([#974](https://github.com/centuryglass/IntraPaint/issues/974)) ([39dddb5](https://github.com/centuryglass/IntraPaint/commit/39dddb568bc3b82b0c42166b5585912cf697495c)), closes [#675](https://github.com/centuryglass/IntraPaint/issues/675)
* **ui:** add a dock context menu to tab panels together or move them to a window edge ([#369](https://github.com/centuryglass/IntraPaint/issues/369)) ([a02e21b](https://github.com/centuryglass/IntraPaint/commit/a02e21b5fc7aa8edf7f6f212808eac9d0d331f0e))
* **ui:** add a drag notch to docked panels' upper-left corners ([#391](https://github.com/centuryglass/IntraPaint/issues/391)) ([9f62efb](https://github.com/centuryglass/IntraPaint/commit/9f62efb4c17bc197451622fa54ca2ac1576435da))
* **ui:** add a Layouts menu for saving, applying and managing panel layouts ([#654](https://github.com/centuryglass/IntraPaint/issues/654)) ([c9cef0b](https://github.com/centuryglass/IntraPaint/commit/c9cef0bdacf5a4c53289df29d6384d24e8dfb1ae))
* **ui:** add a setting for a static loading indicator ([#473](https://github.com/centuryglass/IntraPaint/issues/473)) ([abeb772](https://github.com/centuryglass/IntraPaint/commit/abeb7726300ad022f39454570e659555f2b2214b))
* **ui:** add a toggle for the selection overlay fill ([#854](https://github.com/centuryglass/IntraPaint/issues/854)) ([8aee76f](https://github.com/centuryglass/IntraPaint/commit/8aee76f34b7290b96bcbd4b55e798c35ebb57160))
* **ui:** add a trailing pinned column and opt-in column packing to strip docks ([#453](https://github.com/centuryglass/IntraPaint/issues/453)) ([c718301](https://github.com/centuryglass/IntraPaint/commit/c718301bbceb622919c8246e34f620bc01a0af8b))
* **ui:** add a UI language setting that labels machine-translated languages ([#724](https://github.com/centuryglass/IntraPaint/issues/724)) ([485c07e](https://github.com/centuryglass/IntraPaint/commit/485c07e4ef9ffcc2369625d28a736ae4836f274b)), closes [#673](https://github.com/centuryglass/IntraPaint/issues/673)
* **ui:** add a View menu for view-only actions ([#367](https://github.com/centuryglass/IntraPaint/issues/367)) ([d6f592a](https://github.com/centuryglass/IntraPaint/commit/d6f592aece55c2348e5bbb16af1753c4c759adc6))
* **ui:** add a window to view and edit image metadata ([#853](https://github.com/centuryglass/IntraPaint/issues/853)) ([870227f](https://github.com/centuryglass/IntraPaint/commit/870227fef29efea9eb8c3ee4ed56bbc3994c0513))
* **ui:** add Edit &gt; Keyboard shortcuts and Help menu About, About Qt, bug report and release notes entries ([#925](https://github.com/centuryglass/IntraPaint/issues/925)) ([b286977](https://github.com/centuryglass/IntraPaint/commit/b2869775f41a66b8fe1f3847a705bf5ef5b6fe94)), closes [#753](https://github.com/centuryglass/IntraPaint/issues/753)
* **ui:** add File &gt; Open Recent and open image files dropped on the window ([#798](https://github.com/centuryglass/IntraPaint/issues/798)) ([a4b726a](https://github.com/centuryglass/IntraPaint/commit/a4b726a0bb3c67d38be463f2251b76ce22a6760f))
* **ui:** Add five variations to the loading indicators ([#454](https://github.com/centuryglass/IntraPaint/issues/454)) ([394e4e4](https://github.com/centuryglass/IntraPaint/commit/394e4e42a422c7f373f7a28b5328587d4b4b3e67))
* **ui:** add GeometryBlock for position, size, scale and angle fields ([#308](https://github.com/centuryglass/IntraPaint/issues/308)) ([#361](https://github.com/centuryglass/IntraPaint/issues/361)) ([820a24d](https://github.com/centuryglass/IntraPaint/commit/820a24d4b5428cd55bc62e56ceeecb2d9ac3b064))
* **ui:** add menu separators to Edit and replace the layer and navigation windows with docks ([#813](https://github.com/centuryglass/IntraPaint/issues/813)) ([9ce3f34](https://github.com/centuryglass/IntraPaint/commit/9ce3f34d8e49af313b6caddbdcfcf2d19e5099ac))
* **ui:** add orientation and size class model with DockPanel ([#356](https://github.com/centuryglass/IntraPaint/issues/356)) ([3aa0dbf](https://github.com/centuryglass/IntraPaint/commit/3aa0dbf472287e4fc6fbde9bdbec635c8ee80c3f))
* **ui:** add panel sections, header, disabled banner and button weights ([#306](https://github.com/centuryglass/IntraPaint/issues/306)) ([#355](https://github.com/centuryglass/IntraPaint/issues/355)) ([faca47f](https://github.com/centuryglass/IntraPaint/commit/faca47f5593a01b4bd9b4de6e67f26902a389876))
* **ui:** add section headers to the stroke block and a More popover to the Tools panel ([#399](https://github.com/centuryglass/IntraPaint/issues/399)) ([55ce24a](https://github.com/centuryglass/IntraPaint/commit/55ce24a3aa23e40ead530061cebee2bae040fc7f))
* **ui:** add SegmentedControl for short choices ([#354](https://github.com/centuryglass/IntraPaint/issues/354)) ([3bcbb91](https://github.com/centuryglass/IntraPaint/commit/3bcbb9147595eccb0672d7af3603fce4de7b53d5))
* **ui:** add SliderField and NumberField input fields ([#304](https://github.com/centuryglass/IntraPaint/issues/304)) ([#350](https://github.com/centuryglass/IntraPaint/issues/350)) ([7169b77](https://github.com/centuryglass/IntraPaint/commit/7169b77dcaaa9993c0413dc025f255870952ed8d))
* **ui:** add View &gt; Full screen, move Select image generator to Alt+G ([#976](https://github.com/centuryglass/IntraPaint/issues/976)) ([4651766](https://github.com/centuryglass/IntraPaint/commit/4651766a38f953b9e1ab59080fa669107b58dcc2)), closes [#919](https://github.com/centuryglass/IntraPaint/issues/919)
* **ui:** cycle the Diffusion Ring through all its images ([#466](https://github.com/centuryglass/IntraPaint/issues/466)) ([66b09d1](https://github.com/centuryglass/IntraPaint/commit/66b09d1655b8e135cefc45869162596d8d66f510))
* **ui:** divide the generation panel's pinned sections, fix prompt spacing ([#542](https://github.com/centuryglass/IntraPaint/issues/542)) ([5e29f3f](https://github.com/centuryglass/IntraPaint/commit/5e29f3f307dcc1e0b42f407001f347d00b0944b7))
* **ui:** dock panels with QDockWidget instead of custom tab boxes ([#358](https://github.com/centuryglass/IntraPaint/issues/358)) ([30fd230](https://github.com/centuryglass/IntraPaint/commit/30fd230a5f72e5f94d00f590570be9632aab7dca))
* **ui:** drag panels by their rail buttons, and hide docked panels' title bars ([#385](https://github.com/centuryglass/IntraPaint/issues/385)) ([db6d001](https://github.com/centuryglass/IntraPaint/commit/db6d0016682a5c90053ad3708e78b4fb6f875615))
* **ui:** fit panels to their measured space, and show the brush preview wherever it fits ([#393](https://github.com/centuryglass/IntraPaint/issues/393)) ([641e19f](https://github.com/centuryglass/IntraPaint/commit/641e19fda851d8b9758f3cf235bacb01f1b3719d))
* **ui:** focus the resolution field from the generation area's Edit button ([#776](https://github.com/centuryglass/IntraPaint/issues/776)) ([12415df](https://github.com/centuryglass/IntraPaint/commit/12415df83eb1515660d3eb8c3b7dad4b3f871cf6))
* **ui:** give the MyPaint brush grid the tool panel's spare space ([#965](https://github.com/centuryglass/IntraPaint/issues/965)) ([030a39d](https://github.com/centuryglass/IntraPaint/commit/030a39da0b4586fe6920ff19754628e3498c0a1d))
* **ui:** icon rails for panel docks, recent tools and Generate ([#363](https://github.com/centuryglass/IntraPaint/issues/363)) ([b5d403e](https://github.com/centuryglass/IntraPaint/commit/b5d403eaa6f64aae4b46cafa69ff71be3619c4ad))
* **ui:** improve selection icons, default selection color ([#573](https://github.com/centuryglass/IntraPaint/issues/573)) ([5685b53](https://github.com/centuryglass/IntraPaint/commit/5685b539c4a5741935fb67324e6ef5007f38bad1))
* **ui:** keep tab groups open and ordered by what they show ([#588](https://github.com/centuryglass/IntraPaint/issues/588)) ([0fc2bf4](https://github.com/centuryglass/IntraPaint/commit/0fc2bf4d3b7e22f653230c1bdd4e209e381b9dce)), closes [#579](https://github.com/centuryglass/IntraPaint/issues/579)
* **ui:** label the resize canvas position fields as offsets ([#948](https://github.com/centuryglass/IntraPaint/issues/948)) ([98e469d](https://github.com/centuryglass/IntraPaint/commit/98e469d609f2df0c640f84c59aeb3284b005c0aa))
* **ui:** let a DockPanel section collapse to its summary by fit ([#468](https://github.com/centuryglass/IntraPaint/issues/468)) ([1b702b8](https://github.com/centuryglass/IntraPaint/commit/1b702b8b72f84217a2823aa1725813208ddd500c))
* **ui:** let the Generate button stretch and show the request summary ([#882](https://github.com/centuryglass/IntraPaint/issues/882)) ([703f916](https://github.com/centuryglass/IntraPaint/commit/703f9160b3c4aed4b45a3de72738a68f4636e0ca))
* **ui:** line up each group's rail buttons with its panels ([#383](https://github.com/centuryglass/IntraPaint/issues/383)) ([93000c3](https://github.com/centuryglass/IntraPaint/commit/93000c32c33485055c8653f657d711859b3a5194))
* **ui:** make Color threshold and filter wheel steps finer ([#944](https://github.com/centuryglass/IntraPaint/issues/944)) ([3a61bd1](https://github.com/centuryglass/IntraPaint/commit/3a61bd15b2df0c4db6029fded6be0f93148fe1c1)), closes [#938](https://github.com/centuryglass/IntraPaint/issues/938)
* **ui:** mark settings that differ from their default ([#850](https://github.com/centuryglass/IntraPaint/issues/850)) ([caca9d4](https://github.com/centuryglass/IntraPaint/commit/caca9d479639aa18e03fc500335953cbb26ed36f))
* **ui:** mark the Manual resolution rule on the canvas and in both panels ([#833](https://github.com/centuryglass/IntraPaint/issues/833)) ([7212cde](https://github.com/centuryglass/IntraPaint/commit/7212cde10beebfcd820b0b3c6a43d5091dfb3aed))
* **ui:** move eraser, smudge, clone stamp, fill and filter panels onto the stroke block ([#377](https://github.com/centuryglass/IntraPaint/issues/377)) ([2833514](https://github.com/centuryglass/IntraPaint/commit/2833514dd4dddf1dc504edde10d0365cf17b78a4))
* **ui:** move guidance and steps into the generation action block ([#594](https://github.com/centuryglass/IntraPaint/issues/594)) ([2377194](https://github.com/centuryglass/IntraPaint/commit/23771944dd1c6165f141554ecbd8d2760bd64234))
* **ui:** move Layers, Color and Navigation into their own dock group ([#365](https://github.com/centuryglass/IntraPaint/issues/365)) ([0099b07](https://github.com/centuryglass/IntraPaint/commit/0099b07e0345a21857dfcd4700f0d81d9d6ec13f))
* **ui:** outline docks, rails and separators in a themed panel edge color ([#514](https://github.com/centuryglass/IntraPaint/issues/514)) ([471afa4](https://github.com/centuryglass/IntraPaint/commit/471afa4747e3e81a17909ba088b33b60022c3b3a))
* **ui:** pack the stroke tool panels' strip sections into columns ([#671](https://github.com/centuryglass/IntraPaint/issues/671)) ([170a874](https://github.com/centuryglass/IntraPaint/commit/170a8742a53a27136ba720c048d49f977a9d0f5c))
* **ui:** per-tool brush crosshairs with a setting to disable them ([#842](https://github.com/centuryglass/IntraPaint/issues/842)) ([e605e37](https://github.com/centuryglass/IntraPaint/commit/e605e3715113b6d66e6aa8b5fc07885edf3813ff))
* **ui:** pick a random loading indicator design for each load ([#333](https://github.com/centuryglass/IntraPaint/issues/333)) ([6c6c763](https://github.com/centuryglass/IntraPaint/commit/6c6c763076ad422e371efb7238670b9012c850c4))
* **ui:** pick the default panel layout by window size ([#981](https://github.com/centuryglass/IntraPaint/issues/981)) ([ba714e5](https://github.com/centuryglass/IntraPaint/commit/ba714e5e004ccda315cee85a46808a6d3e6df974))
* **ui:** plan a panel's orientation from its size, not its dock area ([#447](https://github.com/centuryglass/IntraPaint/issues/447)) ([9dec84d](https://github.com/centuryglass/IntraPaint/commit/9dec84ddd7b0d4d1a2c74ae764adf45abf9c7fab))
* **ui:** plan the color picker by fit, with collapsible sections ([#990](https://github.com/centuryglass/IntraPaint/issues/990)) ([165ab85](https://github.com/centuryglass/IntraPaint/commit/165ab8561db6f00e437bf1cca7e598cf70d512c7)), closes [#989](https://github.com/centuryglass/IntraPaint/issues/989)
* **ui:** polish the Color dock: picker icon, inset, tab icons, wrapped picking message ([#1022](https://github.com/centuryglass/IntraPaint/issues/1022)) ([636b8ea](https://github.com/centuryglass/IntraPaint/commit/636b8ea79eca1d981d4e9535d1cf4d5b3f4b555e))
* **ui:** preview clone stamping in the Clone stamp tool panel ([#535](https://github.com/centuryglass/IntraPaint/issues/535)) ([b6786c1](https://github.com/centuryglass/IntraPaint/commit/b6786c1a684e3101dca0e29488f7b8e68b06b436)), closes [#405](https://github.com/centuryglass/IntraPaint/issues/405)
* **ui:** preview filtering in the Filter tool panel ([#478](https://github.com/centuryglass/IntraPaint/issues/478)) ([4578ea6](https://github.com/centuryglass/IntraPaint/commit/4578ea606d08b98f7546c17a4bf5d588d93cdd07))
* **ui:** preview smudging in the Smudge tool panel ([#470](https://github.com/centuryglass/IntraPaint/issues/470)) ([481a04c](https://github.com/centuryglass/IntraPaint/commit/481a04cb20bd398b4516bedc3c640e8f410ef507))
* **ui:** prompt style window actions beside the list, shared footer, {prompt} highlight ([#784](https://github.com/centuryglass/IntraPaint/issues/784)) ([5a9016f](https://github.com/centuryglass/IntraPaint/commit/5a9016f08cdc9897a7ab365ae402c3691d7fb0e3)), closes [#670](https://github.com/centuryglass/IntraPaint/issues/670)
* **ui:** rebuild the Stable Diffusion panel as sections with a pinned Generate and a pinned strip prompt column ([#436](https://github.com/centuryglass/IntraPaint/issues/436)) ([597e377](https://github.com/centuryglass/IntraPaint/commit/597e377b0fd34708c3d14ddfb2fe36ee9649beda))
* **ui:** redesign the canvas bottom bar ([#590](https://github.com/centuryglass/IntraPaint/issues/590))  ([2c40f07](https://github.com/centuryglass/IntraPaint/commit/2c40f07ca834c77f93679c7a5abef78a6cbb5442))
* **ui:** redesign the generation area tool panel ([#614](https://github.com/centuryglass/IntraPaint/issues/614)) ([f7bf9ab](https://github.com/centuryglass/IntraPaint/commit/f7bf9ab375cdfd68b50f8d270712b8540dd3d325)), closes [#323](https://github.com/centuryglass/IntraPaint/issues/323)
* **ui:** redesign the image scale dialog with a mode control and GeometryBlock size ([#782](https://github.com/centuryglass/IntraPaint/issues/782)) ([fd64114](https://github.com/centuryglass/IntraPaint/commit/fd641149ded0f057328c54028dec51c8896a226f))
* **ui:** redesign the layer transform panel around the geometry block, with Revert and Clear transform ([#522](https://github.com/centuryglass/IntraPaint/issues/522)) ([d9f3070](https://github.com/centuryglass/IntraPaint/commit/d9f3070bbb7ab731154d1f240b197a9ffee867e4))
* **ui:** redesign the MyPaint brush panel with named tiles, category chips, favorites and brush dynamics ([#400](https://github.com/centuryglass/IntraPaint/issues/400)) ([f1dc7a2](https://github.com/centuryglass/IntraPaint/commit/f1dc7a2025fad025c8c62bfbb69a839d0fca6fc2))
* **ui:** redesign the new image dialog with GeometryBlock size, presets and background swatches ([#669](https://github.com/centuryglass/IntraPaint/issues/669)) ([#787](https://github.com/centuryglass/IntraPaint/issues/787)) ([d6bfd4d](https://github.com/centuryglass/IntraPaint/commit/d6bfd4d46bc7abe1fea2a8d6628ba815d29cde44))
* **ui:** redesign the resize canvas dialog with an anchor grid and draggable preview ([#773](https://github.com/centuryglass/IntraPaint/issues/773)) ([be754cd](https://github.com/centuryglass/IntraPaint/commit/be754cd25a9cddc54e37eea45fe9a5cebbabb77f)), closes [#668](https://github.com/centuryglass/IntraPaint/issues/668)
* **ui:** redesign the selection tool panels ([#315](https://github.com/centuryglass/IntraPaint/issues/315)) ([#430](https://github.com/centuryglass/IntraPaint/issues/430)) ([c9d4439](https://github.com/centuryglass/IntraPaint/commit/c9d443971f5d8add8daf090366e9a334cbdea6fd))
* **ui:** redesign the settings window with a category sidebar, search and typed controls ([#712](https://github.com/centuryglass/IntraPaint/issues/712)) ([55ec414](https://github.com/centuryglass/IntraPaint/commit/55ec414d5c7f0023345daf6a97085a999917f103))
* **ui:** redesign the shape tool panel with segmented shape type and join, and one Outline section ([#475](https://github.com/centuryglass/IntraPaint/issues/475)) ([035cb79](https://github.com/centuryglass/IntraPaint/commit/035cb790e3b2acfce282a61849db496ecb6e93bb)), closes [#316](https://github.com/centuryglass/IntraPaint/issues/316)
* **ui:** redesign the text tool panel with text box first, Font and Style sections, and one box-fit choice ([#479](https://github.com/centuryglass/IntraPaint/issues/479)) ([51ae401](https://github.com/centuryglass/IntraPaint/commit/51ae4014c85573343edbfbda47277c5ed3a89374)), closes [#317](https://github.com/centuryglass/IntraPaint/issues/317) [#255](https://github.com/centuryglass/IntraPaint/issues/255)
* **ui:** render the brush stroke preview with the real brush ([#415](https://github.com/centuryglass/IntraPaint/issues/415)) ([a022ec5](https://github.com/centuryglass/IntraPaint/commit/a022ec52ba4fe915e30e0ffb09b28d077e8eda17))
* **ui:** reorganize the menu bar into Layer, Select, Generation and Window menus ([#814](https://github.com/centuryglass/IntraPaint/issues/814)) ([1c6f656](https://github.com/centuryglass/IntraPaint/commit/1c6f65634d242f7b13c7f14a50d4ed3665b12d4a))
* **ui:** replace the generation area tool icon with a lit window ([#709](https://github.com/centuryglass/IntraPaint/issues/709)) ([bfa1bfb](https://github.com/centuryglass/IntraPaint/commit/bfa1bfbc7d62944b4acb11f23eda7a9d13ff825c))
* **ui:** restore the strip action column width and move the backend name above Generate ([#816](https://github.com/centuryglass/IntraPaint/issues/816)) ([1a519d4](https://github.com/centuryglass/IntraPaint/commit/1a519d4cf71a870663c8c790f0be1132afe29dd4))
* **ui:** restore window geometry safely across display changes ([#351](https://github.com/centuryglass/IntraPaint/issues/351)) ([48e6838](https://github.com/centuryglass/IntraPaint/commit/48e6838ba25e95edf456c10f7585f394d87322cf))
* **ui:** restyle the GLID and test generator panels onto kit sections ([#639](https://github.com/centuryglass/IntraPaint/issues/639)) ([3f37ebf](https://github.com/centuryglass/IntraPaint/commit/3f37ebf1a258793ac5bda75b93764e8673c6973d))
* **ui:** rich tooltips with keycap-styled key bindings ([#347](https://github.com/centuryglass/IntraPaint/issues/347)) ([cde9140](https://github.com/centuryglass/IntraPaint/commit/cde9140ad97d98e48e7426f577a3dbacce19faf9))
* **ui:** rounded menus and tooltips with hard shadows ([#291](https://github.com/centuryglass/IntraPaint/issues/291)) ([3c4ec08](https://github.com/centuryglass/IntraPaint/commit/3c4ec08206c3fc4d3b395e80012f580cd14a03b0))
* **ui:** scale panel width thresholds with the application font ([#764](https://github.com/centuryglass/IntraPaint/issues/764)) ([b28b07d](https://github.com/centuryglass/IntraPaint/commit/b28b07d13643fd452f43c1516f1b0c6ba79b179b))
* **ui:** searchable LoRA card grid with a weight slider ([#780](https://github.com/centuryglass/IntraPaint/issues/780)) ([696dd6b](https://github.com/centuryglass/IntraPaint/commit/696dd6bf5d76dd33da96e910e991125b1b46460d))
* **ui:** shape panel color sources get their own line, strips stack sections, add a preview ([#841](https://github.com/centuryglass/IntraPaint/issues/841)) ([88b84af](https://github.com/centuryglass/IntraPaint/commit/88b84af6f3729d162bca92be26361c48a8316bac))
* **ui:** share strip column packing and use it in more tool panels ([#887](https://github.com/centuryglass/IntraPaint/issues/887)) ([d63ddc9](https://github.com/centuryglass/IntraPaint/commit/d63ddc911ae0365a4d6ac0fe184fcc48e2319c82))
* **ui:** shared dialog footer button row ([#695](https://github.com/centuryglass/IntraPaint/issues/695)) ([81c7b31](https://github.com/centuryglass/IntraPaint/commit/81c7b31ee73085ea721ce94fc511bc98b761c89c))
* **ui:** shared stroke block for paint tool panels, starting with Draw ([#373](https://github.com/centuryglass/IntraPaint/issues/373)) ([3ba3015](https://github.com/centuryglass/IntraPaint/commit/3ba301588f39c0c50ea9b2b4408b5677e9742194))
* **ui:** show a floating panel's rail button in its own title bar ([#386](https://github.com/centuryglass/IntraPaint/issues/386)) ([d2588e4](https://github.com/centuryglass/IntraPaint/commit/d2588e4c207b19d74b12c5c72565ce366dbe7f2e))
* **ui:** show key bindings in tool and layer button tooltips ([#290](https://github.com/centuryglass/IntraPaint/issues/290)) ([55b201a](https://github.com/centuryglass/IntraPaint/commit/55b201ac4eafaf0c4ad7093ca85e43d23f0fbf76))
* **ui:** show one panel per dock group, with the edge rails as its only tabs ([#379](https://github.com/centuryglass/IntraPaint/issues/379)) ([63e0f8a](https://github.com/centuryglass/IntraPaint/commit/63e0f8ae8cd6c367b0af0aa21ee0c36fc104afd6))
* **ui:** show tabs in the Color dock when it is too small for both Wheel and Sliders ([#1020](https://github.com/centuryglass/IntraPaint/issues/1020)) ([f7e5992](https://github.com/centuryglass/IntraPaint/commit/f7e59924b2ad1be3e2ebc0a816c51eb58c965976))
* **ui:** show the enabled ControlNet unit count on its rail button while the panel is hidden ([#471](https://github.com/centuryglass/IntraPaint/issues/471)) ([2cb8d25](https://github.com/centuryglass/IntraPaint/commit/2cb8d2544499ade76614342fc15210fe296670b3)), closes [#451](https://github.com/centuryglass/IntraPaint/issues/451)
* **ui:** show the layer count in the floating layer panel's title bar ([#617](https://github.com/centuryglass/IntraPaint/issues/617)) ([1b8be96](https://github.com/centuryglass/IntraPaint/commit/1b8be966817a702e9cb5a690ffbbd6303d6b6955)), closes [#607](https://github.com/centuryglass/IntraPaint/issues/607)
* **ui:** show the shortest key on tool buttons when all keys don't fit ([#838](https://github.com/centuryglass/IntraPaint/issues/838)) ([6a236a5](https://github.com/centuryglass/IntraPaint/commit/6a236a5ac4bf8493dffac4bb4bd233f1cbb07a31))
* **ui:** show titles, icons and action-named buttons in message boxes ([#705](https://github.com/centuryglass/IntraPaint/issues/705)) ([ad26a90](https://github.com/centuryglass/IntraPaint/commit/ad26a9055f4a93230e3a71b9b38063e64c5176ec))
* **ui:** slim tool strip with an active tool header, and a minimum canvas size ([#370](https://github.com/centuryglass/IntraPaint/issues/370)) ([00d509e](https://github.com/centuryglass/IntraPaint/commit/00d509e9ce195f512d65e58a86610f524e4c85ce))
* **ui:** split a panel beside a group from the dock menu, and share panel moves in dock_placement ([#384](https://github.com/centuryglass/IntraPaint/issues/384)) ([6f347ad](https://github.com/centuryglass/IntraPaint/commit/6f347ad605127e11fd78de1f55dd068760947b5c))
* **ui:** stack the generation strip's action fields in a narrower column ([#777](https://github.com/centuryglass/IntraPaint/issues/777)) ([61efe5f](https://github.com/centuryglass/IntraPaint/commit/61efe5f6809440cc9eec38cfa449a90a2997d6ae))
* **ui:** store named dock layouts and apply them at runtime ([#649](https://github.com/centuryglass/IntraPaint/issues/649)) ([2f01cf1](https://github.com/centuryglass/IntraPaint/commit/2f01cf12ab86f4a488b2af303b51dda490fd9092))
* **ui:** track unsaved changes and ask to save only when there are some ([#848](https://github.com/centuryglass/IntraPaint/issues/848)) ([0016e5d](https://github.com/centuryglass/IntraPaint/commit/0016e5d00365d6d5393636d9f2749f708782c69e)), closes [#125](https://github.com/centuryglass/IntraPaint/issues/125)
* **ui:** use two tool columns in the horizontal tool panel when buttons keep their size ([#395](https://github.com/centuryglass/IntraPaint/issues/395)) ([480c3f9](https://github.com/centuryglass/IntraPaint/commit/480c3f92b9f23bc98280a626eb2ca531ba2c8474))
* **ui:** warn before a save loses data, in one dialog that can cancel or save as .ora ([#809](https://github.com/centuryglass/IntraPaint/issues/809)) ([17a6abc](https://github.com/centuryglass/IntraPaint/commit/17a6abc0a33451df362cfbb700bd0bfec517fe18)), closes [#136](https://github.com/centuryglass/IntraPaint/issues/136)
* warn before a save drops EXIF, XMP, IPTC or comment data ([#911](https://github.com/centuryglass/IntraPaint/issues/911)) ([86b7daa](https://github.com/centuryglass/IntraPaint/commit/86b7daa61e4a682030db525c02da484380320042))


### Bug Fixes

* **agents:** pin issue fetches to origin and add the OpenCode issue-cache hook ([#298](https://github.com/centuryglass/IntraPaint/issues/298)) ([6263b11](https://github.com/centuryglass/IntraPaint/commit/6263b117bc98b3af9f51ebd205291050bc676cae))
* **autosave:** keep the recovery copy when quitting from the error dialog ([#930](https://github.com/centuryglass/IntraPaint/issues/930)) ([d64a9d8](https://github.com/centuryglass/IntraPaint/commit/d64a9d806087d086e30cc415f07bc75814ad4b35))
* **brush-preview:** keep the stroke visible against the preview background ([#434](https://github.com/centuryglass/IntraPaint/issues/434)) ([533ba5e](https://github.com/centuryglass/IntraPaint/commit/533ba5e5fbf5258f35023c4a5122d96f531c2cc9))
* **brush:** declare mypaint_brush_stroke_to with its 8 arguments ([#1016](https://github.com/centuryglass/IntraPaint/issues/1016)) ([7f1207a](https://github.com/centuryglass/IntraPaint/commit/7f1207ac6115bbb732d8e2f508785ddf96e8f04e)), closes [#991](https://github.com/centuryglass/IntraPaint/issues/991)
* **brush:** erasing an alpha-locked layer leaves its pixels unchanged ([#785](https://github.com/centuryglass/IntraPaint/issues/785)) ([da2f837](https://github.com/centuryglass/IntraPaint/commit/da2f83799f51f804c66f3daee78de1d6f3a3c8cb)), closes [#154](https://github.com/centuryglass/IntraPaint/issues/154)
* **brushes:** open a collapsed Brush dynamics section in a popover ([#973](https://github.com/centuryglass/IntraPaint/issues/973)) ([277fa8b](https://github.com/centuryglass/IntraPaint/commit/277fa8b73eb701172b4d06dd2ddb314cfeecf0be))
* **brushes:** paint MyPaint mouse strokes at mid pressure ([#971](https://github.com/centuryglass/IntraPaint/issues/971)) ([a4da465](https://github.com/centuryglass/IntraPaint/commit/a4da465bf18f7df361355ff5e949d71f6f60fbdb))
* **brushes:** show the line preview as soon as the line modifier is pressed ([#1004](https://github.com/centuryglass/IntraPaint/issues/1004)) ([7f37498](https://github.com/centuryglass/IntraPaint/commit/7f374985330ca0af81790ad18e3d18e0a679b02d)), closes [#998](https://github.com/centuryglass/IntraPaint/issues/998)
* **brushes:** start MyPaint strokes at their first point with slow tracking ([#1000](https://github.com/centuryglass/IntraPaint/issues/1000)) ([8f047de](https://github.com/centuryglass/IntraPaint/commit/8f047de35f440fea20248f6e4258d2ef4a4c1990)), closes [#969](https://github.com/centuryglass/IntraPaint/issues/969)
* **brushes:** stop fully opaque MyPaint pixels wrapping to transparent ([#831](https://github.com/centuryglass/IntraPaint/issues/831)) ([e823d89](https://github.com/centuryglass/IntraPaint/commit/e823d899fd6602dc27ae7483ec0134cce365a601))
* **brushes:** stop MyPaintLayerSurface callbacks from leaking the surface ([#559](https://github.com/centuryglass/IntraPaint/issues/559)) ([889d6e6](https://github.com/centuryglass/IntraPaint/commit/889d6e6806dd2c96a2f83aa8294523551bfed74b))
* **canvas:** keep alpha in layer pixmaps so transparency shows behind erased or hidden opaque content ([#983](https://github.com/centuryglass/IntraPaint/issues/983)) ([7307adf](https://github.com/centuryglass/IntraPaint/commit/7307adf6abbaddc2067d625aef5cebf4220a63ad))
* clear undo history when opening or creating an image, and drop the previous image's generated options ([#337](https://github.com/centuryglass/IntraPaint/issues/337)) ([18b6d72](https://github.com/centuryglass/IntraPaint/commit/18b6d72b361010efea868437abf4b2165053845d))
* **clone-stamp:** keep the fixed source aligned when a stamp is clipped at the left or top edge ([#788](https://github.com/centuryglass/IntraPaint/issues/788)) ([01ceb22](https://github.com/centuryglass/IntraPaint/commit/01ceb226ed5c7fed26bef81b7f9cd7e1f8d7f7f0)), closes [#163](https://github.com/centuryglass/IntraPaint/issues/163)
* **comfyui:** wrap batch seeds at ComfyUI's seed limit ([#889](https://github.com/centuryglass/IntraPaint/issues/889)) ([0c4b17f](https://github.com/centuryglass/IntraPaint/commit/0c4b17ff4a7246ea442f2a02d80117a0330b828f))
* **config:** correct typos and swapped backend names in setting labels ([#518](https://github.com/centuryglass/IntraPaint/issues/518)) ([064879a](https://github.com/centuryglass/IntraPaint/commit/064879a30ae6f32e2f017dd326924a4b5f7b819d))
* **config:** disconnect widget config callbacks on destroyed ([#462](https://github.com/centuryglass/IntraPaint/issues/462)) ([f7c4ce9](https://github.com/centuryglass/IntraPaint/commit/f7c4ce9b89bb4d5f4957a12547c4fbc7e960bfd7))
* **config:** report speed-modifier keybinding conflicts instead of raising KeyError ([#359](https://github.com/centuryglass/IntraPaint/issues/359)) ([eb35be6](https://github.com/centuryglass/IntraPaint/commit/eb35be6b848875512b35528ece7daf5053f296d8)), closes [#357](https://github.com/centuryglass/IntraPaint/issues/357)
* **config:** show the WebUI setting type error instead of its translation context ([#566](https://github.com/centuryglass/IntraPaint/issues/566)) ([5d3af58](https://github.com/centuryglass/IntraPaint/commit/5d3af5888d833e8e4fc2c7d2d59796eeacf3b402))
* **config:** show translated option names while saving the stored option ([#340](https://github.com/centuryglass/IntraPaint/issues/340)) ([cb16639](https://github.com/centuryglass/IntraPaint/commit/cb16639fe4ed255d07330a7b5605b157b4263f6c))
* **config:** stop quit-time errors when removing config connections ([#851](https://github.com/centuryglass/IntraPaint/issues/851)) ([a1f4568](https://github.com/centuryglass/IntraPaint/commit/a1f4568678e45a63e6fd99590204a7279149187f))
* **config:** stop translating stored config option strings ([#336](https://github.com/centuryglass/IntraPaint/issues/336)) ([db102b0](https://github.com/centuryglass/IntraPaint/commit/db102b0900f8e3b74f16d36b643c883191a39696))
* **config:** store seed field edits as integers ([#888](https://github.com/centuryglass/IntraPaint/issues/888)) ([b9cd267](https://github.com/centuryglass/IntraPaint/commit/b9cd267a6a47e269593a395a29b745b77a2d830f)), closes [#879](https://github.com/centuryglass/IntraPaint/issues/879)
* **config:** take slider ranges from the definitions, not saved files ([#940](https://github.com/centuryglass/IntraPaint/issues/940)) ([675d363](https://github.com/centuryglass/IntraPaint/commit/675d363785e1db30558cd79405daabd228fc3382)), closes [#937](https://github.com/centuryglass/IntraPaint/issues/937)
* **controlnet:** save a control image path typed into the path field ([#536](https://github.com/centuryglass/IntraPaint/issues/536)) ([69d3579](https://github.com/centuryglass/IntraPaint/commit/69d357906f6632fb4a6a0cf9d9b4f6ea4ce84c36))
* **controlnet:** show a unit list and a preview column in strips ([#591](https://github.com/centuryglass/IntraPaint/issues/591)) ([2762c96](https://github.com/centuryglass/IntraPaint/commit/2762c9634c16f597df2a19a2c8112bce2657c038)), closes [#583](https://github.com/centuryglass/IntraPaint/issues/583)
* fall back to a system lrelease when PySide6 doesn't bundle one ([#641](https://github.com/centuryglass/IntraPaint/issues/641)) ([31b6770](https://github.com/centuryglass/IntraPaint/commit/31b67702d3a791879a311ad57edbdefc4c3c429b))
* **file formats:** keep the root stack's isolate flag when loading a layer stack ([#786](https://github.com/centuryglass/IntraPaint/issues/786)) ([4c52e6b](https://github.com/centuryglass/IntraPaint/commit/4c52e6b8de45311ea2afe4caf9d593392d40481c))
* **file formats:** remove the temp copy extracted when loading an .ora file ([#766](https://github.com/centuryglass/IntraPaint/issues/766)) ([2d379d6](https://github.com/centuryglass/IntraPaint/commit/2d379d69f643b77480239bcf6b399f358adf1504))
* **file-formats:** convert embedded non-sRGB ICC profiles to sRGB on load ([#819](https://github.com/centuryglass/IntraPaint/issues/819)) ([6cbb21d](https://github.com/centuryglass/IntraPaint/commit/6cbb21dcdd32f9c6e84cec085d8d482a9c08a321))
* **file:** ask before opening an image over unsaved changes ([#934](https://github.com/centuryglass/IntraPaint/issues/934)) ([7e00e15](https://github.com/centuryglass/IntraPaint/commit/7e00e1548f0d344c1c672635896f110bd3e78404)), closes [#797](https://github.com/centuryglass/IntraPaint/issues/797)
* **filters:** blur and sharpen no longer darken color next to transparency ([#750](https://github.com/centuryglass/IntraPaint/issues/750)) ([3f5b560](https://github.com/centuryglass/IntraPaint/commit/3f5b560c089c643e76ba7c73483a817779ae4e44)), closes [#161](https://github.com/centuryglass/IntraPaint/issues/161)
* **filters:** pivot contrast on a fixed mid-gray ([#472](https://github.com/centuryglass/IntraPaint/issues/472)) ([33323cb](https://github.com/centuryglass/IntraPaint/commit/33323cb98c93992b69ba09ae777e248eb850dfc1)), closes [#192](https://github.com/centuryglass/IntraPaint/issues/192)
* **filters:** stop applying a filter leaving its task in a reference cycle ([#589](https://github.com/centuryglass/IntraPaint/issues/589)) ([fc971dd](https://github.com/centuryglass/IntraPaint/commit/fc971dd7af42cfcde438e69b7b9968d82c046355))
* **formats:** keep EPS files away from Ghostscript through Qt's image plugins ([#292](https://github.com/centuryglass/IntraPaint/issues/292)) ([89bfe5f](https://github.com/centuryglass/IntraPaint/commit/89bfe5f93f1cd905320796e71726972a15414736))
* **generation:** apply inpainting results as patches so other layers aren't copied into the target layer ([#799](https://github.com/centuryglass/IntraPaint/issues/799)) ([c0f37de](https://github.com/centuryglass/IntraPaint/commit/c0f37de032c3cabf55d33d98d79b1635821b1393))
* **generation:** flatten transparent generation area pixels onto a gray backdrop before sending ([#755](https://github.com/centuryglass/IntraPaint/issues/755)) ([545db46](https://github.com/centuryglass/IntraPaint/commit/545db465d7d0344c8fe1f80db29d9e3c96fd1fc5))
* **generation:** keep the view position when stepping between options after zooming ([#802](https://github.com/centuryglass/IntraPaint/issues/802)) ([dca6df3](https://github.com/centuryglass/IntraPaint/commit/dca6df3fcb5cd37e733f15d716ea15798b7bed93))
* **generation:** run WebUI generation through sd-backend-client ([#275](https://github.com/centuryglass/IntraPaint/issues/275)) ([8f637fb](https://github.com/centuryglass/IntraPaint/commit/8f637fb9bb4d192543837d7b77f24804dd0525c5))
* hide context pins and their controls when no image generator is connected ([#997](https://github.com/centuryglass/IntraPaint/issues/997)) ([7195e0c](https://github.com/centuryglass/IntraPaint/commit/7195e0c1a50732530b0efc00f5a283835dfcbe38))
* honor modifiers in key sequences passed to register_keybinding ([#794](https://github.com/centuryglass/IntraPaint/issues/794)) ([a25abda](https://github.com/centuryglass/IntraPaint/commit/a25abda5eeb95076560bff14fe8c970e19a14876))
* **hotkeys:** filter key presses on focused windows, and report stale event sources ([#463](https://github.com/centuryglass/IntraPaint/issues/463)) ([8599e7a](https://github.com/centuryglass/IntraPaint/commit/8599e7a5027604bb0b7bc7c9fd4b46563153e412))
* **hotkeys:** stop removed shortcuts from coming back when their key is rebound ([#893](https://github.com/centuryglass/IntraPaint/issues/893)) ([85034a3](https://github.com/centuryglass/IntraPaint/commit/85034a32dc1e5ce9ba77694f8947a2c588a581fe))
* keep XMP, IPTC and the JPEG comment when saving ([#892](https://github.com/centuryglass/IntraPaint/issues/892)) ([a6e067b](https://github.com/centuryglass/IntraPaint/commit/a6e067bfc71254e01847aa3b0ee1a274c1999ec3)), closes [#878](https://github.com/centuryglass/IntraPaint/issues/878)
* **layers:** end group transforms once applied ([#832](https://github.com/centuryglass/IntraPaint/issues/832)) ([ab254a9](https://github.com/centuryglass/IntraPaint/commit/ab254a93dd6f68e19bf9859778b3c710d7d5ff26)), closes [#178](https://github.com/centuryglass/IntraPaint/issues/178)
* **layers:** handle select previous/next layer with the root group active ([#972](https://github.com/centuryglass/IntraPaint/issues/972)) ([453b8b6](https://github.com/centuryglass/IntraPaint/commit/453b8b6a68b9e864cfc89a501376436bd83773b5))
* **layers:** hold a layer's parent weakly so groups don't leave reference cycles ([#564](https://github.com/centuryglass/IntraPaint/issues/564)) ([b83f6e5](https://github.com/centuryglass/IntraPaint/commit/b83f6e5be5a8774cc5c1854adb91185c57bb716b))
* **layers:** keep a base layer's alpha when merging down onto an alpha-locked layer ([#701](https://github.com/centuryglass/IntraPaint/issues/701)) ([ab5001c](https://github.com/centuryglass/IntraPaint/commit/ab5001c328ffb80ae68fd5ad1de799792f53fea9)), closes [#212](https://github.com/centuryglass/IntraPaint/issues/212)
* **layers:** keep layers' visibility when undoing changes made inside a hidden group ([#452](https://github.com/centuryglass/IntraPaint/issues/452)) ([a319ac9](https://github.com/centuryglass/IntraPaint/commit/a319ac93cf8200a092015db3c0dd25de4ef1f81d))
* **layers:** keep the merged top layer's strength when merging down onto a translucent layer ([#845](https://github.com/centuryglass/IntraPaint/issues/845)) ([8ea51cf](https://github.com/centuryglass/IntraPaint/commit/8ea51cf4bffcf0be85b58024d908dc13f5b79aeb)), closes [#211](https://github.com/centuryglass/IntraPaint/issues/211)
* **layers:** leave rotated layers unexpanded when expanding the canvas ([#886](https://github.com/centuryglass/IntraPaint/issues/886)) ([27fff12](https://github.com/centuryglass/IntraPaint/commit/27fff129158ccd5e99a6a0150fe83889c8e8a25d))
* **layers:** let visibility changes bypass the locked-layer check ([#444](https://github.com/centuryglass/IntraPaint/issues/444)) ([7a81cb6](https://github.com/centuryglass/IntraPaint/commit/7a81cb64355e87e3d8d83045bf57defe807ccf42))
* **layers:** make ImageStack.batching_content_updates nestable and exception-safe ([#282](https://github.com/centuryglass/IntraPaint/issues/282)) ([90c1072](https://github.com/centuryglass/IntraPaint/commit/90c1072b3a43a965c040ed252a65a5aa2869cdae))
* **layers:** name every loaded image's layer "layer 1" ([#349](https://github.com/centuryglass/IntraPaint/issues/349)) ([6f43de2](https://github.com/centuryglass/IntraPaint/commit/6f43de2cf51a5437fef8127f31cbf59ed7ff64c5))
* **layers:** refresh main menu's Flatten state when active layer opacity, mode or transform changes ([#984](https://github.com/centuryglass/IntraPaint/issues/984)) ([345b1ff](https://github.com/centuryglass/IntraPaint/commit/345b1ff68977cc7cdbb8ff12359eba7939c8cfae))
* **layers:** stop recursive_child_layers leaving a reference cycle ([#502](https://github.com/centuryglass/IntraPaint/issues/502)) ([df5bdd2](https://github.com/centuryglass/IntraPaint/commit/df5bdd2e91b408f18fd9ab5ab4e96404ac5f5294))
* **layers:** toggle a layer's visibility without changing its group or siblings ([#469](https://github.com/centuryglass/IntraPaint/issues/469)) ([6b90882](https://github.com/centuryglass/IntraPaint/commit/6b908827da4693ffcde4db24aad0afa626d621c1))
* **navigation:** hide the navigation window's zoom slider and hints when they don't fit ([#540](https://github.com/centuryglass/IntraPaint/issues/540)) ([abc3a5e](https://github.com/centuryglass/IntraPaint/commit/abc3a5e1977932ee5040a977715aacd057653dff))
* **ora:** name the merged image mergedimage.png, as the OpenRaster spec requires ([#741](https://github.com/centuryglass/IntraPaint/issues/741)) ([8cc0515](https://github.com/centuryglass/IntraPaint/commit/8cc0515fcceb5ced18bb5b285a72af13dce30f3e))
* **rendering:** keep pixels outside an HSL-mode layer unchanged ([#779](https://github.com/centuryglass/IntraPaint/issues/779)) ([473c9da](https://github.com/centuryglass/IntraPaint/commit/473c9daaa7dde49cfa24382f4dbaf34d57f513fd)), closes [#151](https://github.com/centuryglass/IntraPaint/issues/151)
* **save:** warn that layers are lost when flat-saving a lone layer group ([#929](https://github.com/centuryglass/IntraPaint/issues/929)) ([2572ff9](https://github.com/centuryglass/IntraPaint/commit/2572ff93187f586fc1e615f74a1f32da548703dc)), closes [#849](https://github.com/centuryglass/IntraPaint/issues/849)
* separate file names in the "Could not open" layer error ([#1009](https://github.com/centuryglass/IntraPaint/issues/1009)) ([4670000](https://github.com/centuryglass/IntraPaint/commit/46700002555970f0b92b0cfdf40481d77795ba13))
* serialize binary image metadata when saving ([#803](https://github.com/centuryglass/IntraPaint/issues/803)) ([e87b33c](https://github.com/centuryglass/IntraPaint/commit/e87b33cee12a0a27c1df25292c659d274c9cb142))
* silence benign Qt warning when dragging docks under Wayland ([#644](https://github.com/centuryglass/IntraPaint/issues/644)) ([113dd7b](https://github.com/centuryglass/IntraPaint/commit/113dd7b8251652ef917480fe9b9b16005d9513bd))
* skip inpainting ControlNet units outside Inpaint mode, and say so ([#781](https://github.com/centuryglass/IntraPaint/issues/781)) ([28f0c07](https://github.com/centuryglass/IntraPaint/commit/28f0c0747f15491d78492a9101b4c40311d35b11)), closes [#759](https://github.com/centuryglass/IntraPaint/issues/759)
* **smudge:** stop smudging from building opacity out of nearly transparent pixels ([#840](https://github.com/centuryglass/IntraPaint/issues/840)) ([49e79c7](https://github.com/centuryglass/IntraPaint/commit/49e79c70cbf8eaaf3ce789cc29f93499ba9ae417))
* stop outline and preview line animations while hidden or empty ([#610](https://github.com/centuryglass/IntraPaint/issues/610)) ([b9418f4](https://github.com/centuryglass/IntraPaint/commit/b9418f42b4122a3d7bddf144593f4fa7210d6492))
* stop slow middle-click and space-drag pans from drifting off course ([#935](https://github.com/centuryglass/IntraPaint/issues/935)) ([6f6965a](https://github.com/centuryglass/IntraPaint/commit/6f6965a4e3e0a3f5e78ecca9ff7d51c76f03b364))
* stop startup timer warnings and a stray window from the layer panel ([#623](https://github.com/centuryglass/IntraPaint/issues/623)) ([22c7c14](https://github.com/centuryglass/IntraPaint/commit/22c7c14402e66d59de100e67388b848e72506659))
* stop the window clamp from resizing the main window forever ([#611](https://github.com/centuryglass/IntraPaint/issues/611)) ([088189d](https://github.com/centuryglass/IntraPaint/commit/088189ddc69939cc0ca823bc359b7ead2e5a1ce1))
* stop writing generation parameters to a second ImageDescription tag ([#880](https://github.com/centuryglass/IntraPaint/issues/880)) ([e776366](https://github.com/centuryglass/IntraPaint/commit/e776366b90b50e1ad854f776fa4689cff1fe80c0))
* **tools,ui:** require both drag dimensions to create a text layer, and stop a thumbnail paint crash on a zero-size layer ([#804](https://github.com/centuryglass/IntraPaint/issues/804)) ([58ca7bd](https://github.com/centuryglass/IntraPaint/commit/58ca7bdcf8cf3efcf71ca468cebad44df5b094b2))
* **tools:** clamp brush size keybindings at the size range edges ([#485](https://github.com/centuryglass/IntraPaint/issues/485)) ([8b2430f](https://github.com/centuryglass/IntraPaint/commit/8b2430f16bb00293910af68a99622159f5b1da67))
* **tools:** composite translucent fill colors instead of replacing pixels ([#791](https://github.com/centuryglass/IntraPaint/issues/791)) ([7b87ed9](https://github.com/centuryglass/IntraPaint/commit/7b87ed9b2bf9ecd6ea61c19f2d6c0e3de606f95e))
* **tools:** keep the transform tool's aspect ratio lock after selecting another layer ([#523](https://github.com/centuryglass/IntraPaint/issues/523)) ([a87ed09](https://github.com/centuryglass/IntraPaint/commit/a87ed098a9e6975d0c4d72e8d45bc47207f5720d))
* **tools:** save untranslated shape tool options in Cache ([#517](https://github.com/centuryglass/IntraPaint/issues/517)) ([1e7e8ff](https://github.com/centuryglass/IntraPaint/commit/1e7e8ffd6048b0be7dfe17e1adfa9d049a6a7aab)), closes [#476](https://github.com/centuryglass/IntraPaint/issues/476)
* **tools:** skip hidden layers when picking a layer by clicking the canvas ([#735](https://github.com/centuryglass/IntraPaint/issues/735)) ([4b0a77d](https://github.com/centuryglass/IntraPaint/commit/4b0a77ddae5222db875345838a08005c9bc29f46))
* treat an empty modifier binding as unbound instead of raising ([#438](https://github.com/centuryglass/IntraPaint/issues/438)) ([8cf0a6b](https://github.com/centuryglass/IntraPaint/commit/8cf0a6bf64de7debb3da5d27b3ef7df5fe5344f0))
* **ui:** align a wrapped panel header's details with the icon's left edge ([#986](https://github.com/centuryglass/IntraPaint/issues/986)) ([a9dcb77](https://github.com/centuryglass/IntraPaint/commit/a9dcb777fc0710cdfd83b1eee733be74a3e38f9e))
* **ui:** align generation panel fields at expanded side widths ([#593](https://github.com/centuryglass/IntraPaint/issues/593)) ([358dda5](https://github.com/centuryglass/IntraPaint/commit/358dda5ef987cb14b87f529d47a1a9e371a6bdb2))
* **ui:** break the reference cycles tool control panels were left in ([#560](https://github.com/centuryglass/IntraPaint/issues/560)) ([a068389](https://github.com/centuryglass/IntraPaint/commit/a068389c230d8b4a317246867fadc00255925d6e)), closes [#549](https://github.com/centuryglass/IntraPaint/issues/549)
* **ui:** call the base resizeEvent from ImagePanel ([#567](https://github.com/centuryglass/IntraPaint/issues/567)) ([ed3ee15](https://github.com/centuryglass/IntraPaint/commit/ed3ee15cd835cdeff1554f9d04ad98c0d6be85c3))
* **ui:** call the denoising step count "Steps" everywhere ([#634](https://github.com/centuryglass/IntraPaint/issues/634)) ([4a5c27e](https://github.com/centuryglass/IntraPaint/commit/4a5c27ecab0c2d9e2e27c382046be2b81ec17e6f))
* **ui:** call the generation area by one name ([#621](https://github.com/centuryglass/IntraPaint/issues/621)) ([7c77715](https://github.com/centuryglass/IntraPaint/commit/7c777154d875ae8ef273a38c6e9bbc9670c349ed))
* **ui:** call the guidance setting "CFG scale" everywhere ([#632](https://github.com/centuryglass/IntraPaint/issues/632)) ([fc3baad](https://github.com/centuryglass/IntraPaint/commit/fc3baad1d1faa9c58f8b515472125e8bfb3cba7f))
* **ui:** cap Fill tool pattern row at the threshold slider's width ([#772](https://github.com/centuryglass/IntraPaint/issues/772)) ([b1af1d5](https://github.com/centuryglass/IntraPaint/commit/b1af1d5b7f38c69da4cdedadec9f6db7dbf96848)), closes [#582](https://github.com/centuryglass/IntraPaint/issues/582)
* **ui:** cap side-mode color panel width and center the wheel ([#1013](https://github.com/centuryglass/IntraPaint/issues/1013)) ([250fdee](https://github.com/centuryglass/IntraPaint/commit/250fdee4ef733e7c922dbd8505cc3a74a68647a4))
* **ui:** cap the file dialog to the screen of the window that opens it ([#737](https://github.com/centuryglass/IntraPaint/issues/737)) ([efcd881](https://github.com/centuryglass/IntraPaint/commit/efcd8812f0b06e66202dfcff1b080ff839ac3e5d))
* **ui:** cap the Filter brush section at the Stroke section's width in a strip ([#898](https://github.com/centuryglass/IntraPaint/issues/898)) ([026a56c](https://github.com/centuryglass/IntraPaint/commit/026a56c65deaaf9e920865394c10dbaa1cf76670))
* **ui:** correct small panel bugs from the UI panel review ([#346](https://github.com/centuryglass/IntraPaint/issues/346)) ([5ee1be9](https://github.com/centuryglass/IntraPaint/commit/5ee1be921c2d217028e63b978d57ff65d3d0055a))
* **ui:** count the pinned column's scroll bar in a strip panel's minimum width ([#796](https://github.com/centuryglass/IntraPaint/issues/796)) ([b840cfd](https://github.com/centuryglass/IntraPaint/commit/b840cfd654608cbb2187441594e52a6444d6f7da))
* **ui:** draw keycaps as black text on a white plate ([#388](https://github.com/centuryglass/IntraPaint/issues/388)) ([7f56294](https://github.com/centuryglass/IntraPaint/commit/7f5629418ddb6432b6e5a251d318aa7b6952c015))
* **ui:** draw the outline of floating panels over their content ([#605](https://github.com/centuryglass/IntraPaint/issues/605)) ([6863f5a](https://github.com/centuryglass/IntraPaint/commit/6863f5ae158d4d854ee3f04f449f820b5c79c6ef))
* **ui:** free dropped panels without a cyclic collection, and delete FlowLayout's items ([#464](https://github.com/centuryglass/IntraPaint/issues/464)) ([cd18ec7](https://github.com/centuryglass/IntraPaint/commit/cd18ec7411e9c2a12bc01e17fb50ba83528b72a9))
* **ui:** give the panel corner notch the dock menu and a triangle-shaped hit area ([#409](https://github.com/centuryglass/IntraPaint/issues/409)) ([4c89b84](https://github.com/centuryglass/IntraPaint/commit/4c89b847652c4e61da8536168cb0d14809fab363))
* **ui:** give the stroke tools' checkboxes their own rows in strips ([#646](https://github.com/centuryglass/IntraPaint/issues/646)) ([f1ea158](https://github.com/centuryglass/IntraPaint/commit/f1ea15858dfa18e09df7ee490a8e66ff04150ef6))
* **ui:** hide a dock before tabifying it, so 'Tab with' works on Qt 6.12 ([#604](https://github.com/centuryglass/IntraPaint/issues/604)) ([561a1d4](https://github.com/centuryglass/IntraPaint/commit/561a1d464be2cffe463eaa29fa1f9a071c492f50))
* **ui:** highlight the selected background swatch in the new image modal ([#839](https://github.com/centuryglass/IntraPaint/issues/839)) ([5a59fa0](https://github.com/centuryglass/IntraPaint/commit/5a59fa0c5f445a823b806534ac84c5af525774df))
* **ui:** hold panel section and fit-item callbacks weakly ([#505](https://github.com/centuryglass/IntraPaint/issues/505)) ([b065534](https://github.com/centuryglass/IntraPaint/commit/b065534789976263ae1fea2cf6d21101e34e53be))
* **ui:** ignore a filter preview render that finishes after its dialog is deleted ([#783](https://github.com/centuryglass/IntraPaint/issues/783)) ([bf063b6](https://github.com/centuryglass/IntraPaint/commit/bf063b61352d71d10d06fbc25b5af036a39b9d17)), closes [#778](https://github.com/centuryglass/IntraPaint/issues/778)
* **ui:** improve generated image selector grid, strip and loading cells ([#767](https://github.com/centuryglass/IntraPaint/issues/767)) ([584e4f4](https://github.com/centuryglass/IntraPaint/commit/584e4f4da7e5f1b65c9745c48d3f3fa94dcdfa77))
* **ui:** Improve loading indicator text formatting ([#368](https://github.com/centuryglass/IntraPaint/issues/368)) ([62a8ded](https://github.com/centuryglass/IntraPaint/commit/62a8dedcbbf0e4f05a892907cf4c9d4c253eb612))
* **ui:** inset docked panels from the window edge ([#456](https://github.com/centuryglass/IntraPaint/issues/456)) ([23d7b97](https://github.com/centuryglass/IntraPaint/commit/23d7b978b4805f60848e4dc73a96352e1d44af3c))
* **ui:** keep a dropdown's saved choice when its options reload ([#987](https://github.com/centuryglass/IntraPaint/issues/987)) ([7ae26ef](https://github.com/centuryglass/IntraPaint/commit/7ae26ef0e2e2b0c04d7ef5e5ad5dac497adf6d25))
* **ui:** keep a panel's More button at the top right when its header is hidden ([#982](https://github.com/centuryglass/IntraPaint/issues/982)) ([5c368d5](https://github.com/centuryglass/IntraPaint/commit/5c368d5809611bcb03576a04efe8c57db47fe32f))
* **ui:** keep a size field's boxes visible after it changes orientation ([#435](https://github.com/centuryglass/IntraPaint/issues/435)) ([fcd8987](https://github.com/centuryglass/IntraPaint/commit/fcd8987db2676b78eda9ed2646e6508662a8f387))
* **ui:** keep a small layer panel in side mode and drop its early scroll bar ([#637](https://github.com/centuryglass/IntraPaint/issues/637)) ([36d5d24](https://github.com/centuryglass/IntraPaint/commit/36d5d2466b07832c2909285e7a75da92f58f413e))
* **ui:** keep a wrapped panel header's details flush left ([#954](https://github.com/centuryglass/IntraPaint/issues/954)) ([e9164e1](https://github.com/centuryglass/IntraPaint/commit/e9164e195852e61d077910844110242f82105721))
* **ui:** keep filter dialogs within the screen size ([#697](https://github.com/centuryglass/IntraPaint/issues/697)) ([d6ec48e](https://github.com/centuryglass/IntraPaint/commit/d6ec48e39f4c8e2e4a152a988ebefeeb45519f8e))
* **ui:** keep generated image selector zoom as a ratio and drop it when the frame changes ([#281](https://github.com/centuryglass/IntraPaint/issues/281)) ([409554d](https://github.com/centuryglass/IntraPaint/commit/409554dc0e8620a4d2742d6c6a35caab6eaa2161))
* **ui:** keep modal dialogs above the main window and stop LoRA/style windows blocking it ([#805](https://github.com/centuryglass/IntraPaint/issues/805)) ([6ad9bf2](https://github.com/centuryglass/IntraPaint/commit/6ad9bf2c9e64fd7fdb2a9f9e52ed3b83daa474e7))
* **ui:** keep stroke block controls grouped and capped in side and strip layouts ([#397](https://github.com/centuryglass/IntraPaint/issues/397)) ([25389e7](https://github.com/centuryglass/IntraPaint/commit/25389e7ae323e21df2564937719ad5f2c4a57fa8))
* **ui:** label the generation resolution consistently, and fix the mislabeled maximum ([#619](https://github.com/centuryglass/IntraPaint/issues/619)) ([f0f1fc0](https://github.com/centuryglass/IntraPaint/commit/f0f1fc05060648b8d3b7c781a7a43802acde3b85))
* **ui:** let the layer panel shrink after the labeled action bar shows ([#655](https://github.com/centuryglass/IntraPaint/issues/655)) ([ec71d3b](https://github.com/centuryglass/IntraPaint/commit/ec71d3bcf2845be9ed6c46662331c9ef317c7c12))
* **ui:** let the Resize canvas dialog shrink after being enlarged ([#693](https://github.com/centuryglass/IntraPaint/issues/693)) ([4b10309](https://github.com/centuryglass/IntraPaint/commit/4b103094e32134e5ab3f8625a18d1e0b1ec38a4c)), closes [#659](https://github.com/centuryglass/IntraPaint/issues/659)
* **ui:** make the Fill panel report its minimum width to the Tools panel ([#810](https://github.com/centuryglass/IntraPaint/issues/810)) ([4fc314a](https://github.com/centuryglass/IntraPaint/commit/4fc314a30dae8cf80f7e1b15e2a99c35179a80e2)), closes [#426](https://github.com/centuryglass/IntraPaint/issues/426)
* **ui:** match the pen pressure link to the panel redesign ([#389](https://github.com/centuryglass/IntraPaint/issues/389)) ([ef8a01c](https://github.com/centuryglass/IntraPaint/commit/ef8a01c9f027d0b39ae486d314e2ee79320eb5af))
* **ui:** move a panel's rail button when the dock menu moves it to the right or bottom edge ([#382](https://github.com/centuryglass/IntraPaint/issues/382)) ([875ad1a](https://github.com/centuryglass/IntraPaint/commit/875ad1a47aa7523b2a0884b26f9950d8a9d45ee3))
* **ui:** move Select image generator shortcut from Alt+G to Ctrl+F4 ([#985](https://github.com/centuryglass/IntraPaint/issues/985)) ([e4701ec](https://github.com/centuryglass/IntraPaint/commit/e4701ecdc7269f7ebf49bd59e0a5490c0976a161))
* **ui:** pass dock drags over image canvases ([#497](https://github.com/centuryglass/IntraPaint/issues/497)) ([696d6b9](https://github.com/centuryglass/IntraPaint/commit/696d6b9a16f25f24dff0361276eafbabfae4406a))
* **ui:** pick the panel orientation that scrolls less when both overflow ([#616](https://github.com/centuryglass/IntraPaint/issues/616)) ([db1a7a9](https://github.com/centuryglass/IntraPaint/commit/db1a7a9df4ade07258c2b2bddf82a790107d40ef)), closes [#609](https://github.com/centuryglass/IntraPaint/issues/609)
* **ui:** plan the color picker's layout from measured minimum sizes ([#578](https://github.com/centuryglass/IntraPaint/issues/578)) ([f07a57b](https://github.com/centuryglass/IntraPaint/commit/f07a57b828abe185fba8b0d45b790bd32eeecf6c)), closes [#412](https://github.com/centuryglass/IntraPaint/issues/412) [#413](https://github.com/centuryglass/IntraPaint/issues/413)
* **ui:** plan the filter and clone stamp sections with the stroke block ([#587](https://github.com/centuryglass/IntraPaint/issues/587)) ([98003c0](https://github.com/centuryglass/IntraPaint/commit/98003c08eee42a6bbfc0c82a6b550070c99452fe)), closes [#402](https://github.com/centuryglass/IntraPaint/issues/402)
* **ui:** put the stroke preview after the Filter and Source columns in strips ([#653](https://github.com/centuryglass/IntraPaint/issues/653)) ([111539f](https://github.com/centuryglass/IntraPaint/commit/111539f91464a7424a3c89b52cb468fd02ce2400)), closes [#630](https://github.com/centuryglass/IntraPaint/issues/630)
* **ui:** put the stroke preview below the fields in side panels when there's room ([#642](https://github.com/centuryglass/IntraPaint/issues/642)) ([a0b8241](https://github.com/centuryglass/IntraPaint/commit/a0b82419c273fd4f0f8c743d2c3c550443fd2f47))
* **ui:** raise the loading indicator above the central widget ([#362](https://github.com/centuryglass/IntraPaint/issues/362)) ([5741b8e](https://github.com/centuryglass/IntraPaint/commit/5741b8e21dd115f1bec45cbcd4a2ce642a64ac60))
* **ui:** re-measure flow widgets whose planned wrap width missed ([#651](https://github.com/centuryglass/IntraPaint/issues/651)) ([7ac13bd](https://github.com/centuryglass/IntraPaint/commit/7ac13bd982be78b01ac177717ce5208cd4d020c9))
* **ui:** remove inpaint full-res and padding controls from selection panels ([#348](https://github.com/centuryglass/IntraPaint/issues/348)) ([314a9a1](https://github.com/centuryglass/IntraPaint/commit/314a9a1be62a25aa48c1ef5182ae9deb5e386b75)), closes [#302](https://github.com/centuryglass/IntraPaint/issues/302)
* **ui:** rename "Inpaint full resolution" padding to "Context" ([#638](https://github.com/centuryglass/IntraPaint/issues/638)) ([f8f7fc2](https://github.com/centuryglass/IntraPaint/commit/f8f7fc2508c6b82a9c578d2ce753f7273c245f1f)), closes [#532](https://github.com/centuryglass/IntraPaint/issues/532) [#516](https://github.com/centuryglass/IntraPaint/issues/516)
* **ui:** rename "Interrogate" to "Describe" ([#575](https://github.com/centuryglass/IntraPaint/issues/575)) ([2da248e](https://github.com/centuryglass/IntraPaint/commit/2da248e2892bfb642caf1ff72a837a54bcd4161a))
* **ui:** rename the selection fill tool to "Magic wand" ([#586](https://github.com/centuryglass/IntraPaint/issues/586)) ([1315783](https://github.com/centuryglass/IntraPaint/commit/1315783cfd909c2e85c626c376a5ef37582ebcdc))
* **ui:** return focus to the image on Escape in a floating panel's field ([#699](https://github.com/centuryglass/IntraPaint/issues/699)) ([53b11f7](https://github.com/centuryglass/IntraPaint/commit/53b11f744f5b4ab4dfce7f531da54322bb25d6c8)), closes [#465](https://github.com/centuryglass/IntraPaint/issues/465)
* **ui:** scale loading indicator text with its bounds ([#364](https://github.com/centuryglass/IntraPaint/issues/364)) ([782a1b9](https://github.com/centuryglass/IntraPaint/commit/782a1b97b887ef62c70f6f5269e6b7ff471e0d5b))
* **ui:** show the Delete key as a symbol instead of "⌫ete" ([#844](https://github.com/centuryglass/IntraPaint/issues/844)) ([f9c9bf4](https://github.com/centuryglass/IntraPaint/commit/f9c9bf40993de7067ad6c7945fbe418d7ec151c2))
* **ui:** show the unavailable message for generators with no status ([#698](https://github.com/centuryglass/IntraPaint/issues/698)) ([0b1a7ed](https://github.com/centuryglass/IntraPaint/commit/0b1a7ed73045baac4832bafdd27802c560b46dda)), closes [#661](https://github.com/centuryglass/IntraPaint/issues/661)
* **ui:** show the warning icon on warning dialogs ([#694](https://github.com/centuryglass/IntraPaint/issues/694)) ([af2c45e](https://github.com/centuryglass/IntraPaint/commit/af2c45e444cb0baeef714b470f0169c6a4d0c2ad)), closes [#662](https://github.com/centuryglass/IntraPaint/issues/662)
* **ui:** stop dock rails, docks and the image view forming reference cycles ([#511](https://github.com/centuryglass/IntraPaint/issues/511)) ([00df721](https://github.com/centuryglass/IntraPaint/commit/00df7218983ec55db2b440207a888d8aacfe5617))
* **ui:** stop docks shrinking panels where their content would escape ([#585](https://github.com/centuryglass/IntraPaint/issues/585)) ([aa161fe](https://github.com/centuryglass/IntraPaint/commit/aa161fedcc16f6c44a510fb7ba2208493ccf6206))
* **ui:** stop ImagePanel's scale handler from leaving a reference cycle ([#503](https://github.com/centuryglass/IntraPaint/issues/503)) ([c697223](https://github.com/centuryglass/IntraPaint/commit/c6972235eef7118ee3c1b17b2c1267c2a6dc48f3))
* **ui:** stop InkStyle.styleHint dereferencing stale layout-item wrappers ([#461](https://github.com/centuryglass/IntraPaint/issues/461)) ([8225870](https://github.com/centuryglass/IntraPaint/commit/822587051ae9f5d2f49ca2a63cba0194f0473847))
* **ui:** stop pen pressure reveal from replanning the tool panel on every tablet event ([#441](https://github.com/centuryglass/IntraPaint/issues/441)) ([414188a](https://github.com/centuryglass/IntraPaint/commit/414188a4056349a6cda1d7ef8ee9e8eb6ee94676))
* **ui:** stop PySide leaving stale layout item wrappers that corrupt the heap ([#906](https://github.com/centuryglass/IntraPaint/issues/906)) ([0c3bda7](https://github.com/centuryglass/IntraPaint/commit/0c3bda7eeb3d4aed539185c2e3fed824eabdb415))
* **ui:** stop ReflowingButtonGroup leaving a reference cycle ([#572](https://github.com/centuryglass/IntraPaint/issues/572)) ([a98a70e](https://github.com/centuryglass/IntraPaint/commit/a98a70e533245a5428f3251f23fc4b2dda8bcc07))
* **ui:** stop restored dock layouts leaving old tab bars drawn over the window ([#375](https://github.com/centuryglass/IntraPaint/issues/375)) ([3e1d945](https://github.com/centuryglass/IntraPaint/commit/3e1d94547bf90f0a1543d43fccba3f8240f231cf))
* **ui:** stop SegmentedControl eliding labels at its own size hint ([#474](https://github.com/centuryglass/IntraPaint/issues/474)) ([bf4d666](https://github.com/centuryglass/IntraPaint/commit/bf4d6667669fad07b64bc26b972cf4a0532a08c8))
* **ui:** stop selection outlines forming a reference cycle ([#501](https://github.com/centuryglass/IntraPaint/issues/501)) ([705413b](https://github.com/centuryglass/IntraPaint/commit/705413bb224dbbb34214c82f3f63796c439573b9))
* **ui:** stop the bug dialog reopening when a tooltip or toolbar triggers a style error ([#366](https://github.com/centuryglass/IntraPaint/issues/366)) ([8299e37](https://github.com/centuryglass/IntraPaint/commit/8299e37a5ee72cd222e50e872ef7f2337d27b45e))
* **ui:** stop the color panel growing without bound when a floating dock shrinks ([#371](https://github.com/centuryglass/IntraPaint/issues/371)) ([97a53a0](https://github.com/centuryglass/IntraPaint/commit/97a53a0b3888041a8911a1a7a7186249f394bcb5))
* **ui:** stop the generation panel's Size and batch section claiming spare height ([#897](https://github.com/centuryglass/IntraPaint/issues/897)) ([198c3fc](https://github.com/centuryglass/IntraPaint/commit/198c3fc1f41adeb23935b75e5385fa5c283ab72f))
* **ui:** stop the stroke preview flipping between beside and below while a panel is resized ([#633](https://github.com/centuryglass/IntraPaint/issues/633)) ([7c37868](https://github.com/centuryglass/IntraPaint/commit/7c378686d017938285f1440acb1b54a85a45fed3))
* **ui:** stop transform handles forming reference cycles with their outline ([#521](https://github.com/centuryglass/IntraPaint/issues/521)) ([400343f](https://github.com/centuryglass/IntraPaint/commit/400343f10defcfd7f69482a196f20e998f42356c))
* **ui:** stop wrapping layout items with itemAt, and fail tests that do ([#467](https://github.com/centuryglass/IntraPaint/issues/467)) ([fbad157](https://github.com/centuryglass/IntraPaint/commit/fbad1573c025b97d6a9f7a2a46bfd0742bda1e6e)), closes [#459](https://github.com/centuryglass/IntraPaint/issues/459)
* **ui:** tidy the layer panel's strip, mode row and floating header ([#606](https://github.com/centuryglass/IntraPaint/issues/606)) ([ce9b162](https://github.com/centuryglass/IntraPaint/commit/ce9b162e192cf93af67cb62d5f67949582e0aeb6))
* **ui:** translate shared display text by moving it out of the startup-time constants module ([#744](https://github.com/centuryglass/IntraPaint/issues/744)) ([3c0a02d](https://github.com/centuryglass/IntraPaint/commit/3c0a02d659e51035fd307cd1585ce7f1331ebdaa))
* **ui:** use sentence case for tool names and control labels ([#613](https://github.com/centuryglass/IntraPaint/issues/613)) ([4308fa2](https://github.com/centuryglass/IntraPaint/commit/4308fa280db6cdb7b828d965d09fc48a356d5fca)), closes [#533](https://github.com/centuryglass/IntraPaint/issues/533)
* **ui:** zoom in toward the cursor when it is outside the image bounds ([#968](https://github.com/centuryglass/IntraPaint/issues/968)) ([fa07b14](https://github.com/centuryglass/IntraPaint/commit/fa07b1477dcfcabb5cd2a6b1d740c1cbf08f4a61))


### Performance Improvements

* **clone-stamp:** blend stamped pixels with exact integer math ([#1018](https://github.com/centuryglass/IntraPaint/issues/1018)) ([a5712be](https://github.com/centuryglass/IntraPaint/commit/a5712be0c293592670a40904b7bf30592b27a5c4))
* **color:** build each color picker layout once and move the parts between them ([#561](https://github.com/centuryglass/IntraPaint/issues/561)) ([d5cecc1](https://github.com/centuryglass/IntraPaint/commit/d5cecc138ebf1c83aaa2cb4162345832600d4999))
* drive the outline dash animations with a low-rate timer ([#602](https://github.com/centuryglass/IntraPaint/issues/602)) ([508ebe7](https://github.com/centuryglass/IntraPaint/commit/508ebe71a82dfa974c94df495cc5e3519250d30b))
* **file-formats:** encode and write saved images on a worker thread ([#739](https://github.com/centuryglass/IntraPaint/issues/739)) ([ec1d1c9](https://github.com/centuryglass/IntraPaint/commit/ec1d1c906a3700c10229613897fd65199627a323))
* **filters:** keep filter dialogs responsive by rendering previews off the UI thread ([#762](https://github.com/centuryglass/IntraPaint/issues/762)) ([5239257](https://github.com/centuryglass/IntraPaint/commit/5239257d473ea9a8701411d79c7dc1d402c675a4))
* **layers:** cache layer group composites in tiles, re-rendering only changed ones ([#899](https://github.com/centuryglass/IntraPaint/issues/899)) ([db6cd86](https://github.com/centuryglass/IntraPaint/commit/db6cd86b64efb767b33ae49c193fd936984b7163)), closes [#826](https://github.com/centuryglass/IntraPaint/issues/826)
* **layers:** serve ImageStack.qimage() from the layer stack's tile cache ([#992](https://github.com/centuryglass/IntraPaint/issues/992)) ([c673de3](https://github.com/centuryglass/IntraPaint/commit/c673de3c58f6a1bcdd9a67acd1ea8b4b38d9df20)), closes [#828](https://github.com/centuryglass/IntraPaint/issues/828)
* only poll hotkeys when the window is active ([#603](https://github.com/centuryglass/IntraPaint/issues/603)) ([ad28120](https://github.com/centuryglass/IntraPaint/commit/ad2812061a99310e4b673768532f1f0332f03ce6))
* **selection:** store the selection mask as Alpha8 and skip whole-image work per edit ([#272](https://github.com/centuryglass/IntraPaint/issues/272)) ([d657c00](https://github.com/centuryglass/IntraPaint/commit/d657c00b71a22797f26c7cdebf4a69c39f3b66ba))
* **selection:** trace selection outlines in time proportional to the selection ([#686](https://github.com/centuryglass/IntraPaint/issues/686)) ([b08583e](https://github.com/centuryglass/IntraPaint/commit/b08583e39da91f1e47a51615191ace7b5ae596ae)), closes [#647](https://github.com/centuryglass/IntraPaint/issues/647)
* **selection:** trace selection outlines with fewer points ([#457](https://github.com/centuryglass/IntraPaint/issues/457)) ([4737ea2](https://github.com/centuryglass/IntraPaint/commit/4737ea293f4893a3e0ad1674997b69f2133ccb59))
* stop the dock tab bar relayout loop that burned a CPU core while idle ([#601](https://github.com/centuryglass/IntraPaint/issues/601)) ([8c9c410](https://github.com/centuryglass/IntraPaint/commit/8c9c41061ef1c1bb0db842a25cb4d55fe465fa08))
* **tools:** filter each tile once per stroke, and skip the PNG encode in qimage_to_pil_image ([#811](https://github.com/centuryglass/IntraPaint/issues/811)) ([218f211](https://github.com/centuryglass/IntraPaint/commit/218f211827c38b1fdd151034727c1cb293f911e8)), closes [#113](https://github.com/centuryglass/IntraPaint/issues/113)
* **tools:** preview transform tool drags and apply the transform once on release ([#846](https://github.com/centuryglass/IntraPaint/issues/846)) ([20ac2bd](https://github.com/centuryglass/IntraPaint/commit/20ac2bdbe5f99f53b4d0f66635ec87ffa7fbdfde))
* **ui:** measure each fit placement and dock panel header once per plan ([#568](https://github.com/centuryglass/IntraPaint/issues/568)) ([96a126e](https://github.com/centuryglass/IntraPaint/commit/96a126e0d0d3ba52343f2833d79845c760be8611))
* **ui:** repaint only the changed area of the canvas view's pixmap ([#904](https://github.com/centuryglass/IntraPaint/issues/904)) ([d2f4e13](https://github.com/centuryglass/IntraPaint/commit/d2f4e13e858b73a10c3109dd006a72b4d1a4ab9a)), closes [#827](https://github.com/centuryglass/IntraPaint/issues/827)

</details>

## [1.4.0](https://github.com/centuryglass/IntraPaint/compare/v1.3.0...v1.4.0) (2026-10-10)


### Features

* **upscaling:** add tile ControlNet strength, start and end controls ([#267](https://github.com/centuryglass/IntraPaint/issues/267)) ([b7c1026](https://github.com/centuryglass/IntraPaint/commit/b7c10260f28db88efdd9709fb909a650adc52a76))


### Bug Fixes

* **generation:** run ComfyUI generation through sd-backend-client ([#250](https://github.com/centuryglass/IntraPaint/issues/250)) ([0f0aa09](https://github.com/centuryglass/IntraPaint/commit/0f0aa0944d90b71bc5795df72e28918e4079d571)), closes [#103](https://github.com/centuryglass/IntraPaint/issues/103)
* **generation:** stop Stable Diffusion upscaling from crashing when it applies the result ([#264](https://github.com/centuryglass/IntraPaint/issues/264)) ([d590be4](https://github.com/centuryglass/IntraPaint/commit/d590be436d3b95eb8995e355588b809ff11e3c82))
* **layers:** render scaled and rotated layers from an image-space raster ([#249](https://github.com/centuryglass/IntraPaint/issues/249)) ([22d2782](https://github.com/centuryglass/IntraPaint/commit/22d2782f3862dbc121c066367102e195ad354412))

## [1.3.0](https://github.com/centuryglass/IntraPaint/compare/v1.2.0...v1.3.0) (2026-10-09)


### Highlights

* **IntraPaint Ink**, a new dark theme with a bundled font, is the default for new installs. Existing installs keep their saved theme: switch under Edit > Settings > Interface > Theme.
* A rewritten color picker: a foreground/background color pair, an OKHSV wheel, RGB, HSV and OKLCH sliders, and saved and recent colors.
* Generation area overhaul: frames with a resolution rule, context pins, drag and resize handles, Shift + scroll wheel padding, and an area that follows selection edits.
* Copy and paste images through the system clipboard, and rulers beside the image viewer.
* Linux release bundles, built and launch-tested in CI alongside the Windows bundle.
* Dozens of fixes to layers, undo, selection and the editing tools, many found by a much larger test suite.


### Removed

* EPS and PostScript files can no longer be opened or saved. Pillow opens them by running them in Ghostscript, which is a security risk, and they convert poorly. A file with an unsupported extension now gets the normal load error dialog. ([9d87a80](https://github.com/centuryglass/IntraPaint/commit/9d87a80f1cdadff6cc96d41dde700964d7de533d))


### Features

* **build:** build Linux release bundles, and launch-test both the Linux and Windows bundles in CI. PyInstaller is updated, because bundles built with the old version crashed on startup ([8d3eda1](https://github.com/centuryglass/IntraPaint/commit/8d3eda133e1494d0a67853743b3bea958516878c)) ([85da0d6](https://github.com/centuryglass/IntraPaint/commit/85da0d6da68cd95a4f4cda5b0454396aceeea86c))
* **color:** add a background color, swap/reset shortcuts and a color pair widget ([#123](https://github.com/centuryglass/IntraPaint/issues/123)) ([27f0456](https://github.com/centuryglass/IntraPaint/commit/27f0456cb4e4ced73123d34852fe8f8882b0daa3))
* **color:** add an OKHSV ring + square Wheel tab to the color picker ([#157](https://github.com/centuryglass/IntraPaint/issues/157)) ([137ab54](https://github.com/centuryglass/IntraPaint/commit/137ab540d72f74213781a80f5e2870ea9f0360ba))
* **color:** add RGB, HSV and OKLCH gradient sliders to the color picker ([#167](https://github.com/centuryglass/IntraPaint/issues/167)) ([36461c2](https://github.com/centuryglass/IntraPaint/commit/36461c209abcc17fb1681bfb02f15813d8e7c485))
* **color:** add saved colors and a recent colors row to the color picker ([#195](https://github.com/centuryglass/IntraPaint/issues/195)) ([457433c](https://github.com/centuryglass/IntraPaint/commit/457433c3c8e37408bf7de54874a71d1ac014efdc))
* **color:** finish the color picker with a header and size-based layouts ([#197](https://github.com/centuryglass/IntraPaint/issues/197)) ([a123c8e](https://github.com/centuryglass/IntraPaint/commit/a123c8e2ea408eb1cc6df87d76d298e9f213e8e4))
* copy and paste images through the system clipboard ([#241](https://github.com/centuryglass/IntraPaint/issues/241)) ([b0f4de5](https://github.com/centuryglass/IntraPaint/commit/b0f4de5a3b113f56a0e05ada686d946464a3c41d))
* **generation:** add context pins to stretch the inpaint crop ([#106](https://github.com/centuryglass/IntraPaint/issues/106)) ([c4b0f31](https://github.com/centuryglass/IntraPaint/commit/c4b0f31caa66928feea59cf0cc729bc6c905c822))
* **generation:** add generation area frames and a resolution rule ([#88](https://github.com/centuryglass/IntraPaint/issues/88)) ([a777d4f](https://github.com/centuryglass/IntraPaint/commit/a777d4ffd1ffda664e751f58a1bc47fe213690f4))
* **generation:** change inpaint padding with Shift + scroll wheel ([#108](https://github.com/centuryglass/IntraPaint/issues/108)) ([fbb3a68](https://github.com/centuryglass/IntraPaint/commit/fbb3a68e54c3a7a92fdc7a7070f48ac021bb55d5))
* **generation:** drag the generation area by grab point and resize it with handles ([#156](https://github.com/centuryglass/IntraPaint/issues/156)) ([7578c96](https://github.com/centuryglass/IntraPaint/commit/7578c96df072218820f0c119f9965692d1ba9827))
* **generation:** move the generation area to follow selection edits ([#118](https://github.com/centuryglass/IntraPaint/issues/118)) ([6c0a481](https://github.com/centuryglass/IntraPaint/commit/6c0a481c9b84a82adad10dd2c363e514fe8be0bc))
* **layers:** add Layers &gt; Merge group and Layers &gt; Merge all visible, with keybindings ([#70](https://github.com/centuryglass/IntraPaint/issues/70)) ([cc46360](https://github.com/centuryglass/IntraPaint/commit/cc463605ba8a89d84d8988d969daaad8410f1ff3))
* **layers:** keep text layers editable when saving to .ora ([#130](https://github.com/centuryglass/IntraPaint/issues/130)) ([a972206](https://github.com/centuryglass/IntraPaint/commit/a972206345f9a72b0d481571d0634e31869edbdb))
* **ui:** add rulers beside the image viewer ([#131](https://github.com/centuryglass/IntraPaint/issues/131)) ([90c84c5](https://github.com/centuryglass/IntraPaint/commit/90c84c5d7de8086290726c33efb67bf1ac190a65))
* **ui:** add the IntraPaint Ink theme with a bundled font as the default ([#207](https://github.com/centuryglass/IntraPaint/issues/207)) ([9de015a](https://github.com/centuryglass/IntraPaint/commit/9de015aedf7e1d41c59b3e4f26fb9c6ada30c0e5))
* **ui:** draw controls with an IntraPaint Ink QProxyStyle ([#230](https://github.com/centuryglass/IntraPaint/issues/230)) ([f520935](https://github.com/centuryglass/IntraPaint/commit/f520935872fcaa389b07f2e93e34ccaa14a7f818))
* **ui:** draw tool tiles, key hints, side tabs and frames in the Ink look ([#235](https://github.com/centuryglass/IntraPaint/issues/235)) ([4f5de9f](https://github.com/centuryglass/IntraPaint/commit/4f5de9f385bc576a72341344a4f5aba6dd9937a3))
* **ui:** recolor black line icons from the dark palette ([#232](https://github.com/centuryglass/IntraPaint/issues/232)) ([3ae073c](https://github.com/centuryglass/IntraPaint/commit/3ae073ccfb15eafcc450ae4cdc059e3ccc8d995e))
* **ui:** use the Ink signal color for discarding actions and lock alerts ([#246](https://github.com/centuryglass/IntraPaint/issues/246)) ([3776ba3](https://github.com/centuryglass/IntraPaint/commit/3776ba332e4afa7f7fcb4bb6a9eabf802339a70c))


### Bug Fixes

* **brushes:** load the bundled libmypaint first and bundle only the platform's build ([#129](https://github.com/centuryglass/IntraPaint/issues/129)) ([4c2d1c4](https://github.com/centuryglass/IntraPaint/commit/4c2d1c4768bfc85fdd9e37a851c8b587868d9736))
* **build:** build the fill tool's image_fill module under Cython 3.3, which stopped fresh installs from starting ([3ad8949](https://github.com/centuryglass/IntraPaint/commit/3ad89493ffe26294512e8b4083b9ded34adc98d4))
* **build:** include the fill tools in packaged bundles ([#100](https://github.com/centuryglass/IntraPaint/issues/100)) ([7e20d82](https://github.com/centuryglass/IntraPaint/commit/7e20d82e82ef14e52f150b70b58bb3192309dbae))
* **color:** stop File &gt; New overwriting brush color, fix off-canvas color sampling, guard shape tool color sync ([#91](https://github.com/centuryglass/IntraPaint/issues/91)) ([1a07555](https://github.com/centuryglass/IntraPaint/commit/1a0755572119dfd72abd25e0952cbc3bf40f7e08))
* **comfyui:** apply the denoising strength and step count in Stable Diffusion upscaling ([#104](https://github.com/centuryglass/IntraPaint/issues/104)) ([a72609a](https://github.com/centuryglass/IntraPaint/commit/a72609a903fa4d4f8089bb27f0cfbd724106c867))
* **comfyui:** avoid crashing on unexpected fields in ComfyUI image references ([#257](https://github.com/centuryglass/IntraPaint/issues/257)) ([77b4990](https://github.com/centuryglass/IntraPaint/commit/77b49903f30666d1f8d4c9ce2c8e03041d565c9f))
* **config:** fix a race when creating the data and log directories ([#194](https://github.com/centuryglass/IntraPaint/issues/194)) ([24bb407](https://github.com/centuryglass/IntraPaint/commit/24bb40720d6bc54c281349539e14f1b53012e87c))
* **config:** stop Config.set deadlocking when a worker thread saves ([#95](https://github.com/centuryglass/IntraPaint/issues/95)) ([706add1](https://github.com/centuryglass/IntraPaint/commit/706add1f4f9bac37f81137be02a8bc8c3af2abcd))
* **config:** write config JSON atomically so crashes can't wipe settings ([#75](https://github.com/centuryglass/IntraPaint/issues/75)) ([e054e65](https://github.com/centuryglass/IntraPaint/commit/e054e6506c69ebeba7c109155c326511dcddf6f4)), closes [#30](https://github.com/centuryglass/IntraPaint/issues/30)
* **filters:** keep RGBA color balance output validly premultiplied ([#202](https://github.com/centuryglass/IntraPaint/issues/202)) ([2f16df4](https://github.com/centuryglass/IntraPaint/commit/2f16df4bcbd722089993a28c8a41ff5bb461516e)), closes [#160](https://github.com/centuryglass/IntraPaint/issues/160)
* fix crashes and memory corruption caused by image pixel views outliving their image ([a4e89cd](https://github.com/centuryglass/IntraPaint/commit/a4e89cd084733e5d612ea16ff91b3f63b3c106ad))
* **formats:** stop offering formats that can never load or save, and fix JPEG 2000 saves ([#198](https://github.com/centuryglass/IntraPaint/issues/198)) ([aaf8068](https://github.com/centuryglass/IntraPaint/commit/aaf806865e451765359398017f408c8873efb355))
* **generation:** keep the selection inside the generation area when applying a frame ([#243](https://github.com/centuryglass/IntraPaint/issues/243)) ([2edf40a](https://github.com/centuryglass/IntraPaint/commit/2edf40ace71062eb03d81afed1aaba0c7e44c079))
* **layers:** fix layer panel layout glitches with nested groups ([#201](https://github.com/centuryglass/IntraPaint/issues/201)) ([0fcb99f](https://github.com/centuryglass/IntraPaint/commit/0fcb99f12ec337f2e53139ab8e35e15f42f78369))
* **layers:** keep a copied layer's opacity and composite mode when pasting ([#214](https://github.com/centuryglass/IntraPaint/issues/214)) ([01e99c1](https://github.com/centuryglass/IntraPaint/commit/01e99c1832d233056e1cd6b270dc9d9b48975fb2))
* **layers:** keep the composite when flattening over translucent content ([#244](https://github.com/centuryglass/IntraPaint/issues/244)) ([fa6e8b5](https://github.com/centuryglass/IntraPaint/commit/fa6e8b5fa2a4103251d1370a7121a62955b04895))
* **layers:** make Layer to image size work on groups and text layers without a locked-layer error, keep a rotated layer's pixels when cropping or resizing it, keep a hidden layer's content when flattening it, and make cutting from a text layer one undo step ([#238](https://github.com/centuryglass/IntraPaint/issues/238)) ([413812f](https://github.com/centuryglass/IntraPaint/commit/413812f850b0b362d1db922e06ac9e56bbee0c51))
* **layers:** place a duplicated layer directly above the original, keep a duplicated group's isolation and visibility, and make duplicating a group, creating a transformed layer and pasting one undo step each ([#214](https://github.com/centuryglass/IntraPaint/issues/214)) ([01e99c1](https://github.com/centuryglass/IntraPaint/commit/01e99c1832d233056e1cd6b270dc9d9b48975fb2))
* **layers:** refresh a group's cached image when its own opacity or mode changes ([#179](https://github.com/centuryglass/IntraPaint/issues/179)) ([a013307](https://github.com/centuryglass/IntraPaint/commit/a013307bcc826e9aaee5c4ac865f3431f6a62a56)), closes [#166](https://github.com/centuryglass/IntraPaint/issues/166)
* **layers:** report the old area when a layer moves, shrinks or is smoothly sampled ([#220](https://github.com/centuryglass/IntraPaint/issues/220)) ([c708024](https://github.com/centuryglass/IntraPaint/commit/c7080240ca1b52c0d0760da492d34ad36b3e4f8d))
* **layers:** restore layer order when undoing a canvas crop that deleted layers ([#214](https://github.com/centuryglass/IntraPaint/issues/214)) ([01e99c1](https://github.com/centuryglass/IntraPaint/commit/01e99c1832d233056e1cd6b270dc9d9b48975fb2))
* **layers:** show a hidden layer group's content in its layer panel preview ([#222](https://github.com/centuryglass/IntraPaint/issues/222)) ([8599c01](https://github.com/centuryglass/IntraPaint/commit/8599c0116fbd277e66ecf3a09cf8e9f4ae8d91a9)), closes [#208](https://github.com/centuryglass/IntraPaint/issues/208)
* **layers:** stop menu flips moving the layer two pixels, and rotate flipped layers the right way ([#180](https://github.com/centuryglass/IntraPaint/issues/180)) ([6a00c8e](https://github.com/centuryglass/IntraPaint/commit/6a00c8e011106cc87f68d28edf6d76fa79957df4))
* **layers:** stop non-isolated groups compositing the content beneath them over itself ([#228](https://github.com/centuryglass/IntraPaint/issues/228)) ([6424f97](https://github.com/centuryglass/IntraPaint/commit/6424f97e8f2462a8ca1d7676a4e2fc5193fd7fab))
* **layout:** fix tab drop order, tab box stretch drift and divider height limits, and test the layout code ([#219](https://github.com/centuryglass/IntraPaint/issues/219)) ([1d6ea03](https://github.com/centuryglass/IntraPaint/commit/1d6ea03d23119e1cd42bd4896b22ff066558b39e))
* **ora:** keep the active layer when loading an .ora file where a nested group follows it ([#217](https://github.com/centuryglass/IntraPaint/issues/217)) ([911c29c](https://github.com/centuryglass/IntraPaint/commit/911c29ce7ea94d596ebcb3417e8193e4a0a1c1f8))
* **ora:** saving no longer fails on layer names with path separators, and src paths use '/' on Windows ([#94](https://github.com/centuryglass/IntraPaint/issues/94)) ([d08816e](https://github.com/centuryglass/IntraPaint/commit/d08816e1dd7656aa002db7dcad67f97b005b4272))
* pause garbage collection while applying Qt styles and themes ([#196](https://github.com/centuryglass/IntraPaint/issues/196)) ([ef23f6d](https://github.com/centuryglass/IntraPaint/commit/ef23f6d4dfc1f08361879cb9027ae038b3639e47)), closes [#153](https://github.com/centuryglass/IntraPaint/issues/153)
* replace deprecated QColor.isValidColor calls ([#68](https://github.com/centuryglass/IntraPaint/issues/68)) ([017b805](https://github.com/centuryglass/IntraPaint/commit/017b805944da893a4182cf98041f545eb13e03db))
* **selection:** filters apply to every region of a multi-region selection ([#122](https://github.com/centuryglass/IntraPaint/issues/122)) ([d716c82](https://github.com/centuryglass/IntraPaint/commit/d716c825c25d947cbcb544882b0b83491af6cb8e)), closes [#117](https://github.com/centuryglass/IntraPaint/issues/117)
* **selection:** join outline sections after nearby edits and grow/shrink by the exact radius ([#224](https://github.com/centuryglass/IntraPaint/issues/224)) ([f5bb4d8](https://github.com/centuryglass/IntraPaint/commit/f5bb4d88c1bb37203027dc85e61ad5f737d5def2)), closes [#23](https://github.com/centuryglass/IntraPaint/issues/23) [#209](https://github.com/centuryglass/IntraPaint/issues/209)
* **selection:** keep selection brush strokes one-bit, and pin them with golden tests ([#159](https://github.com/centuryglass/IntraPaint/issues/159)) ([51fe090](https://github.com/centuryglass/IntraPaint/commit/51fe0904db4f60d3ba8671c1a8b63130106d0e35))
* **selection:** make closing a free selection polygon one undo step, and sample the right pixel in selection fill's color mode on a moved layer ([#218](https://github.com/centuryglass/IntraPaint/issues/218)) ([79024b5](https://github.com/centuryglass/IntraPaint/commit/79024b53727556221b04823ea779b65a2dd67738))
* **smudge:** composite strokes in 16 bits per channel to keep color ([#204](https://github.com/centuryglass/IntraPaint/issues/204)) ([216f7bc](https://github.com/centuryglass/IntraPaint/commit/216f7bc11fc1805eccc95751fd51bc2392573fee)), closes [#110](https://github.com/centuryglass/IntraPaint/issues/110)
* start without the fill tools when the image_fill build is missing ([#96](https://github.com/centuryglass/IntraPaint/issues/96)) ([7b794e7](https://github.com/centuryglass/IntraPaint/commit/7b794e73ca1d43732f79df256bba86d3623cb39b))
* **testing:** keep test runs out of the real user data and log dirs ([#200](https://github.com/centuryglass/IntraPaint/issues/200)) ([29588b9](https://github.com/centuryglass/IntraPaint/commit/29588b960b429920b44ed603d8f31e4ad1959d15))
* **text:** update the text tool panel and outline when undoing or redoing a text edit, and accept a height equal to the layer's width ([#221](https://github.com/centuryglass/IntraPaint/issues/221)) ([aa6b76b](https://github.com/centuryglass/IntraPaint/commit/aa6b76b57af2a1e41c9cc6c95acadf157f8e253f))
* **tools:** deliver each canvas mouse event to the tool once, and add transform tool tests ([#87](https://github.com/centuryglass/IntraPaint/issues/87)) ([9a05cb2](https://github.com/centuryglass/IntraPaint/commit/9a05cb2b08630c833b6b2e69ae41c27d8e45c1e8)), closes [#76](https://github.com/centuryglass/IntraPaint/issues/76)
* **tools:** keep a modifier key's delegated tool active when other modifiers change ([#213](https://github.com/centuryglass/IntraPaint/issues/213)) ([6bcdc45](https://github.com/centuryglass/IntraPaint/commit/6bcdc454049bd1e27870789814a55735998a7ddd))
* **tools:** make rotate drags follow the cursor and keep the origin on resize ([#120](https://github.com/centuryglass/IntraPaint/issues/120)) ([05103f5](https://github.com/centuryglass/IntraPaint/commit/05103f52757d06be395c7defa51383af7d4d2c0f))
* **tools:** scale and rotate layers about the transformation origin ([#89](https://github.com/centuryglass/IntraPaint/issues/89)) ([5a8c93a](https://github.com/centuryglass/IntraPaint/commit/5a8c93abe332de4a427af7c1e05a6ce44b906a72))
* **tools:** show the same X/Y in the text and transform tools ([#223](https://github.com/centuryglass/IntraPaint/issues/223)) ([cc23163](https://github.com/centuryglass/IntraPaint/commit/cc231633ff7b81b6c042664161c79991057cac84))
* **ui:** ask before closing the main window ([#92](https://github.com/centuryglass/IntraPaint/issues/92)) ([7254763](https://github.com/centuryglass/IntraPaint/commit/72547632fcac6434da11bd04cee1e0828731d8b7))
* **ui:** draw key hint symbols with bundled fallback fonts, so they look the same on every machine ([#227](https://github.com/centuryglass/IntraPaint/issues/227)) ([5d942fe](https://github.com/centuryglass/IntraPaint/commit/5d942fe8a77859632d182e10f86fef8d135487e8))
* **ui:** make the Select Color dialog title translatable ([09ba4c6](https://github.com/centuryglass/IntraPaint/commit/09ba4c627669ada9713ae5f63064637c7d35b1e9))
* **ui:** show MyPaint brushes in scrolling icon lists sized to the panel ([#240](https://github.com/centuryglass/IntraPaint/issues/240)) ([f64f1bc](https://github.com/centuryglass/IntraPaint/commit/f64f1bc33ea9e71765b1db4c8edb6426e5b1e889))
* **ui:** size the layer, layer transform, color and toggle controls to fit their contents ([#239](https://github.com/centuryglass/IntraPaint/issues/239)) ([cea6701](https://github.com/centuryglass/IntraPaint/commit/cea67016943f2436382dd9ecfb1ac529594ee0ac))
* **ui:** stop clipping dock tab bars, key hints, selection buttons and the text preview ([#242](https://github.com/centuryglass/IntraPaint/issues/242)) ([49830fc](https://github.com/centuryglass/IntraPaint/commit/49830fc952a8db8db45b63b9c91d58e805de8011))
* **undo:** keep recording undo history after an error inside a grouped action, keep alpha lock working after Undo with nothing to undo, make Image &gt; Scale image one undo step on large images, and apply the "Maximum undo count" setting ([b6a87cf](https://github.com/centuryglass/IntraPaint/commit/b6a87cfed365efee38b5772a98bb1c1646bbdfa8))
* use os.makedirs(exist_ok=True) to fix TOCTOU race in _adjust_defaults ([#97](https://github.com/centuryglass/IntraPaint/issues/97)) ([e573298](https://github.com/centuryglass/IntraPaint/commit/e573298abc208f9d0d03c3241e2b3f4cd0de9bd1))
* **util:** fix text sizing, alignment and parameter bugs found by new helper tests ([#181](https://github.com/centuryglass/IntraPaint/issues/181)) ([3042002](https://github.com/centuryglass/IntraPaint/commit/3042002f171fab68f5c08a1f32f7e54a4b9c7ddf))
* **view:** show the root layer group's opacity and mode once ([#205](https://github.com/centuryglass/IntraPaint/issues/205)) ([ac2174c](https://github.com/centuryglass/IntraPaint/commit/ac2174c38a25e3cd50176f50ab2fc1f8f40f7f8d)), closes [#150](https://github.com/centuryglass/IntraPaint/issues/150)
* **view:** stop using the deprecated QMouseEvent.pos() when panning ([#225](https://github.com/centuryglass/IntraPaint/issues/225)) ([c6c3e1b](https://github.com/centuryglass/IntraPaint/commit/c6c3e1b505468696364ee7f87202c20e81acf482))
* **webui:** send the opaque single-channel mask the ControlNet extension needs when inpainting ([f6340b7](https://github.com/centuryglass/IntraPaint/commit/f6340b74a763d4d2be80f69a49abaa15c2345e06))
* **webui:** send the tile ControlNet unit's end step as its end step, not its start step, in Stable Diffusion upscaling ([#104](https://github.com/centuryglass/IntraPaint/issues/104)) ([a72609a](https://github.com/centuryglass/IntraPaint/commit/a72609a903fa4d4f8089bb27f0cfbd724106c867))


### Performance Improvements

* **brush:** pin draw tool output with golden tests and make strokes about twice as fast ([#121](https://github.com/centuryglass/IntraPaint/issues/121)) ([656ad8e](https://github.com/centuryglass/IntraPaint/commit/656ad8e221fe5556961f8afaab97f5ab1e05018b))
* **brush:** pin MyPaint brush output with golden tests, fix alpha lock and mid-stroke rounding, cut tile callback overhead ([#143](https://github.com/centuryglass/IntraPaint/issues/143)) ([379def6](https://github.com/centuryglass/IntraPaint/commit/379def610d0acaa513f0193056f04d6f54336562))
* **smudge:** make long smudge strokes up to 30x faster and keep the window responsive ([#109](https://github.com/centuryglass/IntraPaint/issues/109)) ([32324a2](https://github.com/centuryglass/IntraPaint/commit/32324a2b97e9df85b54b404861c36b8c707b512f))


### Notes for people running from source

* Dependencies are pinned to exact versions. Packages the app never imported are removed from `requirements.txt`: scipy, regex, more-itertools, packaging, ipywidgets, protobuf and ipython. ([8137bc0](https://github.com/centuryglass/IntraPaint/commit/8137bc0e9647ba3c0353321cdf51010e9f4ba011))
* `pydantic` and `sd-backend-client` are new runtime requirements. ([#247](https://github.com/centuryglass/IntraPaint/issues/247)) ([a6ed3f9](https://github.com/centuryglass/IntraPaint/commit/a6ed3f9227b8f992915e3e98af52d5de329d0432))

## 1.2.0

June 18 2026

### New features:
- The Fill tool has been significantly improved, using LAB color space thresholding to better match perceived colors and cython compilation to increase speed.
- Added "source mode" options to the clone stamp tool to better control how it samples image content and follows the cursor.
- Added color invert and saturation filters
- Improve pixel-level precision when editing at high zoom levels, highlighting targeted pixels and fixing sub-pixel offset issues.
- Increased max zoom level, automatically snappint zoom steps to integer scales
- Improved rendering of rotated image layers, scaled layers: use antialiasing for rotation and non-integer scaling only.

### Interface and appearance improvements
- Shape tool preview overlays no longer block image content as much, display in alternate colors and fill styles when appropriate
- Exclude ControlNet previews from A1111 inpainting image results
- Correct tiny offset errors in cursors, make minor improvements to cursor designs
- Fix flickering issues with extra-large cursors
- Improve appearance of selected content overlays using subtle optional animations
- Disable panning/zooming the navigation panel
- Draw line previews from pixel center, not corner
- Improved appearance of checkerboard transparent image background
- Image zoom is now multiplicative instead of additive, improving the experience of working at high zoom levels
- Zooming with the mouse wheel does a better job of keeping the point under the cursor fixed

### Performance improvements
- Optimized the draw tool to decrease lag on very large layers.
- Layer stack engine and rendering improvements to decrease lag in complex layer stacks
- Layer preview renders scaled and batched to prevent slowdowns

### Misc. Bugfixes:
- Fixed modifier bindings breaking text tool shortcuts like copy/paste
- Missing MyPaint brushes no longer cause crashes
- Fixed smudge brush not working correctly when cursor moves down or left
- Undo now works reliably to undo loading a new image when previous image had multiple layers
- Block zero-scale layer transformations more comprehensively
- Fix issues with invisible control image widget blocking ControlNet panel interface
- "Erase in selection only" no longer affects the selection brush itself
- Corrected numerous color picker bugs: issues with custom colors, syncing changes between popup and panel, HSV selection alpha values
- Fixed a bug where image cropping could cause crashes
- Fixed a rare bug where certain actions caused crashes after locking layer alpha
- Fixed issues with loading .ora files with layer alpha locks
- Custom MyPaint brushes now load fully, show selected brush correctly

### Dev:
- Improved debug tools for cursor rendering and performance analysis
- Add TIMELAPSE_MODE flag that applies settings convenient for recording timelapse footage, such as disabling animation

## 1.1.0

Nov. 17 2024

### New features:

#### ComfyUI image generator support
- [ComfyUI](https://github.com/comfyanonymous/ComfyUI) can now be used in place of the Stable Diffusion WebUI for image generation, present as a new entry in the list of image generators.  All major features are supported, with the "Interrogate" button being the only major exception.
- Dynamic ComfyUI workflow generator created to handle ComfyUI's unique API, and provide some flexibility for things like ControlNet use.
- "Extras" tab added to the image generation panel, holding controls for generator-specific features. Config selection, tiled VAE options, inpainting model loading, and clear memory button added to the ComfyUI extras tab.

#### Improved image scaling controls
- New dropdown added to explicitly select between basic scaling, image generator powered scaling, and advanced latent upscaling.
- Add extended support for selecting a ControlNet tile model and preprocessor, and setting tile preprocessor parameters.
- Use of the "Ultimate SD Upscale" script can now be directly enabled and disabled.
- When using latent upscaling, denoising strength and step count can now be set in the image scaling window.

#### Improved ControlNet support
- Improved management of ControlNet data and added useful defaults, so the "Control Type" dropdown will always be available.
- Add hard-coded preprocessor parameters for WebUI APIs that don't provide those, so parameters from standard preprocessors should always be available.
- Add a "preprocessor preview" button, showing ControlNet preprocessor output directly in the ControlNet panel.
- WebUI ControlNet resolution, image scaling mode, and control mode options can now be set in the ControlNet panel.

#### Other
- Added a Help menu, linking to GitHub documentation
- Stable Diffusion model selection and CLIP skip are now available directly in the Image Generation panel
- Added "randomize", "reuse last value" buttons to the seed input field.
- When using the WebUI generator, rovide access to batch variation seed settings, seed resizing, and tile/face restore toggles within the new "extras" tab within the Image Generation panel.

### Bugfixes
- Changing the URL of an image generator within the image generator selection window should be possible again.
- Fixed some errors where ControlNet widgets weren't properly disabled when the ControlNet unit is disabled.
- Image generator activation failures should be a lot clearer now.
- Fixed some issues caused by changing lists of various options when switching between image generators.
- Fixed an error blocking access to settings if the Stable Diffusion WebUI stops responding.

### Development changes, documentation and cleanup
- Increased minimum Python version from 3.9 to 3.11 to take advantage of typing system improvements.
- In the settings, the "Stable Diffusion" and "Connected generator" options have been merged, and some items have been moved to the Image Generation panel and Scale Image window.
- Added expanded [Stable Diffusion installation guide](./stable_diffusion_setup.md), 
- Improved documentation layout, setup instructions in the image generator selection window.
- When upscaling adds a new image layer, that layer now becomes the active layer.
- Placeholder preview image in the LoRA panel is no longer excessively tall.

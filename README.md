# ![IntraPaint_banner.jpg](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/intrapaint/resources/IntraPaint_banner.jpg)  

**IntraPaint** is a free and open-source image editor for desktop PCs. It combines standard digital painting
and image editing tools with advanced AI-based features, including image generation and inpainting. IntraPaint bridges
the gap between traditional digital editing and AI-driven workflows, combining the precision of manual techniques with
the efficiency of AI tools for a more seamless creative process. IntraPaint is available for Windows and Linux. macOS
support is possible with manual setup and compilation.

---

# Table of Contents:

1. [Getting Started](#getting-started-with-intrapaint)
2. [Key Features](#key-features)
3. [Use Cases](#why-combine-ai-and-traditional-tools)
4. [Examples](#more-examples)
5. [Installation](#installation-and-setup)
6. [AI Setup (Stable Diffusion)](#ai-image-generation-setup-stable-diffusion)
7. [Guides and Tutorials](#guides-and-tutorials)
   - [Main controls and interface](https://github.com/centuryglass/IntraPaint/blob/main/doc/controls.md)
   - [IntraPaint tool overview](https://github.com/centuryglass/IntraPaint/blob/main/doc/tool_guide.md)
   - [Menu options](https://github.com/centuryglass/IntraPaint/blob/main/doc/menu_options.md)
   - [Stable Diffusion Controls](https://github.com/centuryglass/IntraPaint/blob/main/doc/stable-diffusion.md)
   - [Guide to AI Inpainting](https://github.com/centuryglass/IntraPaint/blob/main/doc/inpainting_guide.md)
8. [FAQ](#faq)
9. [Alternatives](#alternatives)
10. [Contributing](#contributing)

---

## Getting Started with IntraPaint:

| ![example-1.png](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/main-example-1.png) |    ![example-2.png](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/main-example-2.png)    |
|:-----------------------------------------------:|:-----------------------------------------------------:|
|   *1. Draw and paint with conventional tools*   | *2. Select areas for AI editing and provide a prompt* |

| ![example-3.png](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/main-example-3.png) | ![example-4.png](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/main-example-4.png) |
|:-----------------------------------------------:|:-----------------------------------------------:|
|       *3. Choose from generated options*        |        *4. Refine and repeat as needed.*        |

## Key Features:

### AI image generation features:

- Integrates with Stable Diffusion, running locally or remotely (via API) using [ComfyUI](https://github.com/Comfy-Org/ComfyUI),
  [WebUI Forge Neo](https://github.com/Haoming02/sd-webui-forge-classic), [WebUI Forge](https://github.com/lllyasviel/stable-diffusion-webui-forge)
  or the [Automatic1111 WebUI](https://github.com/AUTOMATIC1111/stable-diffusion-webui).
- Supports **text-to-image**, **image-to-image**, and **inpainting**, allowing users to generate new images, refine existing ones, or apply specific edits using natural language prompts.
- Advanced AI guidance through **ControlNet modules**, enabling features like depth mapping, recoloring, pose replication, and more.
- **AI upscaling** via Stable Diffusion + ControlNet or other specialized models.

### Traditional Image Editing Tools:

- Full-featured layer stack with advanced blending modes, layer groups, and transformations.
- Digital painting capabilities powered by the [libmypaint](https://github.com/mypaint/libmypaint) brush engine, with full support for pressure-sensitive drawing tablets.
- Standard tools such as selection, text editing, paint bucket, filters, and more are available even when AI features are disabled.

## Why Combine AI and Traditional Tools?

- Automate repetitive tasks: Focus on drawing what matters to you, and let the AI handle the rest.
- Explore creative alternatives: Quickly iterate on multiple ideas without manually creating each variation.
- Complete control in one package: Use familiar editing tools without needing to export files to another application.

|                                                                          Quickly refine sketches                                                                           |                                                                                  Clean up and color line art                                                                                  |                                       Experiment with different styles.                                        |
|:--------------------------------------------------------------------------------------------------------------------------------------------------------------------------:|:---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------:|:--------------------------------------------------------------------------------------------------------------:|
|  ![An extremely rough sketch of a person walking down a road under a sunset on the left, a more detailed AI-refined version on the right.](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/sketch_example.jpg)  |                       ![A black and white stylized drawing of a dense city, animated to transition to a colored version of the same image](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/color_example.webp)                       | ![Animation showing a simple drawing alternating between many different styles](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/style_example.webp) |
|                       Prompt: "A small figure walking down a road under a massive cloudy sky, billowing clouds, sunset, fiery fields, god rays, sun"                       | Prompt: "organic sprawling colorful city, ultra dense, gigantic twisted textured detailed realistic climbing vines, pareidolia, stained glass, blue sky, billowing clouds, runes and symbols" |                            Prompt: "Stanford bunny, \[text in image frame above\]"                             |

Control image generation visually by providing rough sketches and brief descriptions, letting Stable Diffusion handle the rest.

Prompt: "on the left, a red lizard with a yellow hat standing on a green pillar in an orange desert under a blue sky, looking at a silver robot in a cowboy hat on the right "

| ![Fully AI generated image of a robot and a lizard in a desert. The image is oddly arranged.](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/comp_example_1.jpg)                                               | ![A simple human-made digital drawing of the lizard and robot. Details are rough, but the image is much more accurate to the prompt.](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/comp_example_2.jpg) | ![An image combining the detail of the first example with the composition of the second.](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/comp_example_3.jpg) |
|:---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|:---------------------------------------------------------------------------------------------------------------------------------------------------------------------|:-------------------------------------------------------------------------------------------------------------------------|
| AI-generated image showcasing polished details but with spatial confusion between the lizard and the robot, blending traits and causing visual confusion between subjects. | A manually drawn scene, offering clear and precise subject placement with no confusion, but lacking the fine detail and polish of the AI-generated version.          | A hybrid approach, combining manual precision with AI enhancements for detailed, coherent subjects and a balanced result |

Generate images with greater detail and precision by using guided inpainting to enhance specific areas.

|                                                 Avoid size restrictions by generating images in segments                                                 |                                                            Refine small details with guided inpainting                                                             |                                                  Final results are dramatically higher quality.                                                  |
|:--------------------------------------------------------------------------------------------------------------------------------------------------------:|:------------------------------------------------------------------------------------------------------------------------------------------------------------------:|:------------------------------------------------------------------------------------------------------------------------------------------------:|
| ![Faded image of a city landscape with incongruous library elements, incomplete, visible within the IntraPaint UI.](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/example-modularity-1.png) | ![Close-up detail from the previous image, animated, poor quality distorted buildings become polished and smoothly rendered](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/example-modularity-2.webp) | ![Image of the same city with incongruous library elements, now completed, displayed in the IntraPaint UI.](https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/example-modularity-3.png) |

---

### More examples:

All images below were created using IntraPaint:
<table>
    <tr>
        <td colspan="1" rowspan="1">
          <a href="https://centuryglass.us/img/IntraPaint/ASCII-lair.jpg">
            <img src="https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/thumbnails/ASCII-lair.jpg" width="200" height="200" alt="IntraPaint example: ASCII Lair">
          </a>
        </td>
        <td colspan="2" rowspan="2">
          <a href="https://centuryglass.us/img/IntraPaint/isolibrary.jpg">
            <img src="https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/thumbnails/isolibrary.jpg" width="400" height="400" alt="IntraPaint example: IsoLibrary">
          </a>
        </td>
        <td colspan="1" rowspan="1">
          <a href="https://centuryglass.us/img/IntraPaint/interstate.jpg">
            <img src="https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/thumbnails/interstate.jpg" width="200" height="200" alt="IntraPaint example: interstate">
          </a>
        </td>
    </tr>
        <td colspan="1" rowspan="1">
          <a href="https://centuryglass.us/img/IntraPaint/jungle-grid.jpg">
            <img src="https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/thumbnails/jungle-grid.jpg" width="200" height="200" alt="IntraPaint example: Jungle Grid">
          </a>
        </td>
        <td colspan="1" rowspan="1">
          <a href="https://centuryglass.us/img/IntraPaint/lifebulb.jpg">
            <img src="https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/thumbnails/lifebulb.jpg" width="200" height="200" alt="IntraPaint example: lifebulb">
          </a>
        </td>
    <tr>
        <td colspan="1" rowspan="2">
          <a href="https://centuryglass.us/img/IntraPaint/catseye.jpg">
            <img src="https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/thumbnails/catseye.jpg" width="200" height="300" alt="IntraPaint example: catseye">
          </a>
        </td>
        <td colspan="2" rowspan="2">
          <a href="https://centuryglass.us/img/IntraPaint/moonlighter.jpg">
            <img src="https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/thumbnails/moonlighter.jpg" width="400" height="266" alt="IntraPaint example: Moonlighter">
          </a>
        </td>
        <td colspan="1" rowspan="2">
          <a href="https://centuryglass.us/img/IntraPaint/glitch alley.jpg">
            <img src="https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/thumbnails/glitch%20alley.jpg" width="200" height="300" alt="IntraPaint example: Glitch Alley">
          </a>
        </td>
    </tr>
    <tr></tr>
    <tr>
        <td colspan="3" rowspan="2">
          <a href="https://centuryglass.us/img/IntraPaint/fungiwood.jpg">
            <img src="https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/thumbnails/fungiwood.jpg" width="600" height="337" alt="IntraPaint example: Fungiwood">
          </a>
        </td>
        <td colspan="1" rowspan="2">
          <a href="https://centuryglass.us/img/IntraPaint/radian.jpg">
            <img src="https://raw.githubusercontent.com/centuryglass/IntraPaint/main/examples/thumbnails/radian.jpg" width="200" height="300" alt="IntraPaint example: radian">
          </a>
        </td>
    </tr>
</table>

---

## Installation and Setup:

### Pre-packaged builds:

Pre-compiled versions for x86_64 Linux and Windows are available on the [releases page](https://github.com/centuryglass/IntraPaint/releases).

- Windows: [IntraPaint.exe](https://github.com/centuryglass/IntraPaint/releases/latest/download/IntraPaint.exe)
- Linux: [IntraPaint-linux](https://github.com/centuryglass/IntraPaint/releases/latest/download/IntraPaint-linux)

No installation is required to use non-AI features. Just run the executable directly.

### Install from GitHub:

On other systems, you will need to use git and python to install IntraPaint.  Make sure you have git, python 3.11 or
greater, and pip installed and added to your system's PATH variable.  On some systems, you might need to change
"python" to "python3" and "pip" to "pip3" in the commands below. Using a Python virtual environment is also
recommended, but not required.  Run the following commands to install and start the latest release of IntraPaint:

```bash
git clone https://github.com/centuryglass/IntraPaint
cd IntraPaint
git checkout "$(git describe --tags --abbrev=0)"
pip install -r requirements.txt
python IntraPaint.py
```

### Install with pip:

To install IntraPaint as a command, install the `intrapaint` package from PyPI. `pipx` keeps IntraPaint in its own
environment:

```bash
pipx install intrapaint
```

```bash
pip install intrapaint
```

To include the optional extra themes, install `intrapaint[themes]` instead (quoted as `"intrapaint[themes]"` in some
shells). Windows and x86-64 Linux get a prebuilt package. Elsewhere pip builds IntraPaint from source, and building the
fill and magic wand tools needs a C compiler; without one, IntraPaint installs without those two tools. To install
unreleased changes, run the same commands with `.` in place of `intrapaint` from a clone of this repository.

This installs two launchers that work from any folder:

- `intrapaint` starts the editor. On Windows it opens no console window.
- `intrapaint-cli` takes the same options, and prints to the terminal on every system. Use it on Windows for
  `--help`, `--metadata IMAGE --print` and `--verbose`.

## AI image generation setup (Stable Diffusion):

*Automated backend setup, where IntraPaint finds or installs ComfyUI for you, is an upcoming feature. Until it is
released, set up a backend with the steps below.*

To use AI features, you'll need a running Stable Diffusion backend with API access enabled. **ComfyUI is the
recommended backend**: it is the most reliable and needs the least setup. IntraPaint can also use one of the Stable
Diffusion WebUI versions, of which Forge Neo is the preferred one:

- [ComfyUI](https://github.com/Comfy-Org/ComfyUI#comfyui) (recommended)
- [WebUI Forge Neo](https://github.com/Haoming02/sd-webui-forge-classic)
- [WebUI Forge](https://github.com/lllyasviel/stable-diffusion-webui-forge#stable-diffusion-webui-forge)
- [Automatic1111 WebUI](https://github.com/AUTOMATIC1111/stable-diffusion-webui#stable-diffusion-web-ui)

The simplest way to install ComfyUI is through [Stability Matrix](https://github.com/LykosAI/StabilityMatrix).

1. Download and install Stability Matrix for your system:
   - [Windows 10, 11](https://github.com/LykosAI/StabilityMatrix/releases/latest/download/StabilityMatrix-win-x64.zip)
   - [Linux AppImage](https://github.com/LykosAI/StabilityMatrix/releases/latest/download/StabilityMatrix-linux-x64.zip)
   - [Arch Linux AUR](https://aur.archlinux.org/packages/stabilitymatrix)
   - [macOS, Apple Silicon](https://github.com/LykosAI/StabilityMatrix/releases/latest/download/StabilityMatrix-macos-arm64.dmg)
2. Open Stability Matrix, click "Add Package", select "ComfyUI", and wait for it to install. If you want a WebUI instead, select "Stable Diffusion WebUI Forge" or "Stable Diffusion WebUI".
3. If you chose any of the WebUI options, click the gear icon next to package you just installed to the open launch options. Scroll to the bottom of the launch options, add `--api` to "Extra Launch Arguments", and click "Save"
4. Click "Launch", and wait for the Stable Diffusion client to finish starting.
5. Open IntraPaint, and it should automatically connect to the Stable Diffusion client. If IntraPaint is already running, open "Select image generator" under the Generation menu, select the client in the list of backends, and click "Use this backend". If it isn't listed, click "+ Add backend...", enter its address under "Connect to a server", and click "Connect".

More detailed instructions and a comparison of the available options can be found on the [Stable Diffusion setup guide](https://github.com/centuryglass/IntraPaint/blob/main/doc/stable_diffusion_setup.md).

### Guides and tutorials

### IntraPaint Documentation:

- [IntraPaint Controls](https://github.com/centuryglass/IntraPaint/blob/main/doc/controls.md): An overview of the main application interface.
- [IntraPaint Tools](https://github.com/centuryglass/IntraPaint/blob/main/doc/tool_guide.md): Guides to each of IntraPaint's image editing tools.
- [Main Menu Options](https://github.com/centuryglass/IntraPaint/blob/main/doc/menu_options.md): Detailed guide to all main menu options.
- [Stable Diffusion Setup](https://github.com/centuryglass/IntraPaint/blob/main/doc/stable_diffusion_setup.md): All options explained for Stable Diffusion image generation with IntraPaint.
- [Stable Diffusion Controls](https://github.com/centuryglass/IntraPaint/blob/main/doc/stable-diffusion.md): In-depth descriptions of all Stable Diffusion image generation options.
- [Guide to AI Inpainting](https://github.com/centuryglass/IntraPaint/blob/main/doc/inpainting_guide.md): Tips and tricks for effective AI inpainting.

### Related Resources

These are third-party resources that I've found useful, I did not create or contribute to them.

- [The Ultimate Guide to ControlNet](https://education.civitai.com/civitai-guide-to-controlnet/#what-do-the-models-do): An in-depth overview of ControlNet's capabilities.
- [Stable Diffusion Samplers: A Comprehensive Guide](https://stable-diffusion-art.com/samplers/): Explains what the difference between Euler A/DPM++/UniPC/etc. is, and why you might want to choose any particular option.
- [Automatic1111 WebUI Features](https://github.com/AUTOMATIC1111/stable-diffusion-webui/wiki/Features): All prompt-related features listed here will work within IntraPaint when it uses a WebUI backend.

### FAQ:

#### Q: Why isn't the brush tool visible?

On systems other than 64-bit Linux and Windows, the brush tool may not work, because you will need a system-specific
build of the libmypaint brush engine library.  If pre-packaged libmypaint versions can't be used, IntraPaint will try
to load libmypaint libraries from another directory, configurable in IntraPaint's settings under the "Files" category.
If you need help locating libmypaint files for a particular system, open a GitHub issue, and I'll try to help.

#### Q: Where are the ControlNet options?

The ControlNet panel only appears if the backend supports ControlNet and ControlNet models have been downloaded.

*If using WebUI Forge or Forge Neo*: ControlNet is built in. You only need to download ControlNet model files.

*If using the Automatic1111 WebUI*: The ControlNet panel only appears after you've installed the sd-webui-controlnet
extension.  Installation instructions and links to required ControlNet model files can be found on the [ControlNet extension page](https://github.com/Mikubill/sd-webui-controlnet).

*If using ComfyUI*: You shouldn't need to do anything besides downloading ControlNet model files.

*Getting ControlNet models*:  The Stable Diffusion WebUI ControlNet extension [GitHub wiki](https://github.com/Mikubill/sd-webui-controlnet/wiki/Model-download#official-controlnet-11-models) provides a helpful set of download links.  If using Stability Matrix, ControlNet models should go in the `Models/ControlNet` folder within the Stability Matrix data folder.  If you directly installed Stable Diffusion WebUI or Stable Diffusion WebUI Forge, ControlNet models should go in the `models/ControlNet` folder within the WebUI folder. If you directly installed ComfyUI, put ControlNet models in ComfyUI's `models/controlnet` folder.

#### Q: Wasn't there something else here before?

Version 0.1.0 of IntraPaint, released July 2022, was a much simpler program that used the old [GLID-3-XL](https://github.com/Jack000/glid-3-xl) AI image generation model for inpainting. You can still access that version at <https://github.com/centuryglass/IntraPaint/tree/0.1-release>

### Alternatives:

- The [Krita AI Plugin](https://github.com/Acly/krita-ai-diffusion) shares many of the same goals as IntraPaint and executes them very well. If you already use [Krita](https://krita.org/) or [ComfyUI](https://github.com/Comfy-Org/ComfyUI), this could be a great option for you.  This is the only item on this list that I've personally tested.
- Several plugins exist for [GIMP](https://www.gimp.org/) 2.10 with similar functionality. GIMP 3 changed the plugin
  API, so check each plugin's page for GIMP 3 support:
  - [Stable-Gimpfusion](https://github.com/ArtBIT/stable-gimpfusion)
  - [Stable Boy](https://github.com/thndrbrrr/gimp-stable-boy)

## Contributing:

Code contributions are welcome. Development happens on `main`, which all changes reach through pull requests; direct
pushes are blocked. Each release is a `v*` tag on `main`, so check out the newest tag for code known to be stable. The
`master` branch is frozen at v1.5.0, so links in earlier releases keep working.

To contribute a change:

1. Create a branch from `main` (in a fork, if you don't have write access).
2. Run `git config core.hooksPath .githooks` once, so each commit updates the generated
   [doc/file_map.md](https://github.com/centuryglass/IntraPaint/blob/main/doc/file_map.md).
3. Make your changes. See [AGENTS.md](https://github.com/centuryglass/IntraPaint/blob/main/AGENTS.md) for an overview of the architecture and the project's conventions.
4. Install the development dependencies with `pip install -r requirements-dev.txt`, then run the tests with `pytest` and
   the lint check with `python scripts/pylint_check.py`.
5. Open a pull request targeting `main`, with a [Conventional Commits](https://www.conventionalcommits.org/)
   title (`fix: ...`, `feat: ...`, `docs: ...`). CI runs the tests and lint check on every pull request, and they and
   a title check must pass before it can be merged. IntraPaint is a fork of `Jack000/glid-3-xl`, so GitHub suggests
   that repository as the base: open
   `https://github.com/centuryglass/IntraPaint/compare/main...<branch>` instead, with your branch name (as
   `<user>:<branch>` from a fork).

Releases are managed by [release-please](https://github.com/googleapis/release-please). It keeps a release pull request
open against `main` that collects merged pull request titles into [doc/CHANGELOG.md](https://github.com/centuryglass/IntraPaint/blob/main/doc/CHANGELOG.md). Merging it
tags the release and publishes it with its Windows and Linux builds.

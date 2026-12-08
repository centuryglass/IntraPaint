# IntraPaint Tools

This guide covers the editing tools found within the "Tools" panel, and the extra options found under the "Tools"
menu. All hotkeys can be changed in settings (Ctrl+K) under the keybindings tab.

---

## Table of Contents

1. [Shared controls](#shared-controls)
2. [Image editing tools](#image-editing-tools)
   - [Brush tool](#-brush-tool-b)
   - [Draw tool](#-draw-tool-shiftb)
   - [Eraser tool](#-eraser-tool-e)
   - [Fill tool](#-fill-tool-f)
   - [Filter brush tool](#-filter-brush-tool-shiftu)
   - [Smudge tool](#-smudge-tool-shifts)
   - [Clone stamp tool](#-clone-stamp-tool-s)
   - [Color picker tool](#-color-picker-tool-i)
   - [Text tool](#-text-tool-t)
   - [Shape tool](#-shape-tool-u)
   - [Transform layer tool](#-transform-layer-tool-v)
3. [Selection Tools](#selection-tools)
   - [Free selection tool](#-free-selection-tool-l)
   - [Selection brush tool](#-selection-brush-tool-q)
   - [Rectangle/Ellipse selection tool](#-rectangleellipse-selection-m)
   - [Magic wand tool](#-magic-wand-tool-w)
4. [Generation area tool](#-generation-area-tool-c)

---

## Shared controls

All tools share the same set of basic controls for adjusting the image viewport.

- **Middle-click and drag, or Space + left-click and drag**: Pan image content. Space is ignored while a text field
  has keyboard focus.
- **Mouse scroll wheel, +, =, or -**: Zoom in or zoom out. Ctrl+= and Ctrl+- from the View menu also zoom.
- **Ctrl+1**: Show the image at 100%. **Ctrl+0** fits the whole image in the view.
- **Shift+Z**: Zoom in on the generation area, or reset the zoom level.
- **Escape, while any input has keyboard focus**: Return keyboard focus to the image.

The following controls are shared by most tools, but certain tools will override them:

- **Arrow keys**: Move the generation area. This is ignored if Stable Diffusion AI image generation is inactive.
  **Shift + arrow keys** move it ten pixels at a time.
- **Ctrl + arrow keys**: Pan image content.

Each tool also has a key assigned to it that will activate that tool, active whenever you're not entering text. These
keys are configurable in settings under "Keybindings", and are shown in the bottom right corner of each tool icon.

---

## Image editing tools

### ![Brush tool icon](./tool_icons/brush_icon.png) Brush tool (B)

Draw, paint, blur, smudge, or erase within the image using the [MyPaint](https://mypaint.app/) brush engine. This tool provides a wide variety of brushes, emulating various traditional art tools.  IntraPaint's brush options are from the public-domain [MyPaint brush project](https://github.com/mypaint/mypaint-brushes).

#### Basic controls

- **Left-click**: Draw within the image.
- **Hold shift and left-click**: Draw a line from the last place you clicked.
- **Hold Alt while drawing**: Force the brush to follow a fixed angle.
- **"\[", "]", or mouse scroll wheel left/right**:  Change the brush size. The step grows with the brush size.
- **Hold Alt and right-click and drag**: Change the brush size. The outline stays where you pressed, and its edge follows the pointer. Release to keep the new size, or press Escape to restore the old one.
- **Number keys 1 to 0**: Set the brush opacity to 10% through 100%.
- **Hold Ctrl**: temporarily switch to the color picker tool.

#### User interface

<img src="./labeled_screenshots/tools/brush.jpg" alt="Screenshot of the brush tool controls, with specific elements numbered."/>

1. **Brush size slider**: Actual brush stroke width may exceed this size, depending on brush type and tablet pen pressure.
2. **Brush color button**:  Opens a color dialog to change brush color.
3. **"Only inside selection" checkbox**:  When checked, the brush will only make changes within [selected](#selection-tools) content.
4. **Brush category dropdown**: Switch between different MyPaint brush categories.
   - The first category, **Favorites** is customizable.
   - Any .myb brush files added to the custom brush directory (defined in settings under **Files/Added MyPaint brush directory**) will appear in a new category at the end of the list.
5. **Brush icons**: Click to select a new brush, right-click to add or remove the brush from the Favorites category.
6. **Brush dynamics**: Override the brush engine settings that control how the current brush functions. Changes reset when you switch brushes.
7. A preview of a few of the available brushes.  Links to full previews of all brush sets are here:
   - [classic](../examples/brushes_classic.png)
   - [deevad](../examples/brushes_deevad.png)
   - [ramon](../examples/brushes_ramon.png)
   - [experimental](../examples/brushes_experimental.png)
   - [tanda](../examples/brushes_tanda.png)

---

### ![Draw tool icon](./tool_icons/pen_icon.png) Draw tool (Shift+B)

A basic brush tool with easily adjustable properties.

#### Basic controls

- **Left-click**: Draw within the image.
- **Hold shift and left-click**: Draw a line from the last place you clicked.
- **Hold Alt while drawing**: Force the brush to follow a fixed angle.
- **"\[", "]", or mouse scroll wheel left/right**:  Change the brush size.
- **Hold Alt and right-click and drag**: Change the brush size. The outline stays where you pressed, and its edge follows the pointer. Release to keep the new size, or press Escape to restore the old one.
- **"<" and ">" keys**: Change the brush opacity. **Number keys 1 to 0** set it to 10% through 100%.
- **"{" and "}"keys**: Change the brush hardness.
- **Hold Ctrl**: Temporarily switch to the color picker tool.

#### User interface

<img src="./labeled_screenshots/tools/draw.jpg" alt="Screenshot of the draw tool controls, with specific elements numbered."/>

1. **Brush size slider**: Sets the exact brush width.
2. **Brush opacity slider**: Sets the exact brush opacity, between 0% (fully transparent) and 100% (fully opaque).
3. **Brush hardness slider**: Sets the brush edge hardness. At 100% brush edges are completely solid, at 0% brush edges fade evenly from the center.
4. **Tablet pen pressure controls**: Using the buttons on the right side of the sliders, pressure can be connected to any combination of size, opacity, and hardness, to scale those values down as pressure decreases. These controls are only visible after IntraPaint first detects a connected drawing tablet.
5. **Brush preview**: A live preview of the current brush settings, shown only when the tool panel is large enough to fit everything.
6. **Brush color button**:  Opens a color dialog to change brush color.
7. **Brush pattern dropdown**: Choose between a few basic brush fill patterns.
8. **Antialiasing checkbox**:  When checked, extra smoothing will be applied to jagged pixel edges when drawing. This is most useful when hardness is near 100%.
9. **"Only inside selection" checkbox**:  When checked, the brush will only make changes within [selected](#selection-tools) content.
10. Examples of available brush settings.

---

### ![Eraser tool icon](./tool_icons/eraser_icon.png) Eraser tool (E)

Erase image content.

#### Basic controls

- **Left-click**: Erase within the image.
- **Hold shift and left-click**: Erase a line from the last place you clicked.
- **Hold Alt while drawing**: Force the eraser to follow a fixed angle.
- **"\[", "]", or mouse scroll wheel left/right**:  Change the eraser size.
- **Hold Alt and right-click and drag**: Change the eraser size. The outline stays where you pressed, and its edge follows the pointer. Release to keep the new size, or press Escape to restore the old one.
- **"<" and ">" keys**: Change the eraser opacity. **Number keys 1 to 0** set it to 10% through 100%.
- **"{" and "}"keys**: Change the eraser hardness.

#### User interface

<img src="./labeled_screenshots/tools/eraser.jpg" alt="Screenshot of the eraser tool controls, with specific elements numbered."/>

1. **Eraser size slider**: Sets the exact eraser width.
2. **Eraser opacity slider**: Sets the exact eraser opacity. At 100% the eraser completely clears image content.
3. **Eraser hardness slider**: Sets the brush edge hardness. At 100% eraser edges are completely solid, at 0% eraser edges fade evenly from the center.
4. **Tablet pen pressure controls**: Using the buttons on the right side of the sliders, pressure can be connected to any combination of size, opacity, and hardness, to scale those values down as pressure decreases. These controls are only visible after IntraPaint first detects a connected drawing tablet.
5. **Eraser preview**: A live preview of the current eraser settings, shown only when the tool panel is large enough to fit everything.
6. **Antialiasing checkbox**:  When checked, extra smoothing will be applied to jagged pixel edges when erasing. This is most useful when hardness is near 100%.
7. **"Only inside selection" checkbox**:  When checked, the eraser will only make changes within [selected](#selection-tools) content.
8. Examples of available brush settings.

---

### ![Fill tool icon](./tool_icons/fill_icon.png) Fill tool (F)

Fill connected image areas with solid colors, gradients or basic patterns.

#### Basic controls

- **Left-click**: Fill connected areas with colors matching the clicked spot with the selected color.
- **Hold Ctrl**: Temporarily switch to the color picker tool.

#### User interface

<img src="./labeled_screenshots/tools/fill.jpg"  alt="Screenshot of the fill tool controls, with specific elements numbered."/>

1. **Brush color button**:  Opens a color dialog to change brush color.
2. **Fill pattern dropdown**: Choose between a few basic fill patterns.
3. **"Only inside selection" checkbox**:  When checked, the fill tool will only make changes within [selected](#selection-tools) content.
4. **Color threshold slider**: Controls how closely colors must match when filling connected areas.  At 0, only connected areas with the exact same color will be filled.  The accepted color range expands as the threshold value increases.
5. **"Sample merged" checkbox**:  When checked, the fill tool will use all image layers to determine where to fill.  When unchecked, content outside the active layer will be ignored.
6. Examples of different fill patterns and behaviors.

#### Gradient fills

Check **Gradient**, below "Only inside selection", to fill with a gradient instead of a solid color. Each click stretches the gradient over the filled area, from its left edge to its right edge at 0 degrees. Fill patterns and "Only inside selection" still apply, and the gradient stretches over just the part that gets filled. A **Gradient** section appears after the Paint section, holding the gradient editor. When the panel is too small to show the editor, the section shrinks to its header, which shows a small preview of the gradient with its type and angle. Click the header to open the editor in a popup. The editor holds:

- **Gradient bar**: Shows the gradient, with a marker below it for each color stop. Click the bar to add a stop with the color already there. Drag a marker to move its stop. To remove a stop, drag its marker well above or below the bar, right-click it and choose **Delete gradient stop**, or select it and press **Delete**. A gradient always keeps at least two stops.
- **Stop color button**: Opens a color dialog to change the selected stop's color.
- **Delete button**: The trash can icon beside the stop color button removes the selected stop.
- **Type dropdown**: Linear gradients run in a straight line. Radial gradients spread out from the center in an ellipse that fits the filled area. Conical gradients sweep around the center.
- **Spread dropdown**: What linear and radial gradients do past their ends: keep the end color (Pad), start over (Repeat), or run backwards (Reflect).
- **Angle**: The direction of a linear gradient, or where a conical gradient starts, in degrees counterclockwise. At 90 degrees, a linear gradient runs from bottom to top.
- **Foreground to background button**: By default, the gradient runs from the foreground color to the background color, and follows them when they change. Editing any stop fixes the current colors in place. This button goes back to following the foreground and background colors.
- **Saved gradients**: A row of saved gradients below the other controls. Click one to use it. **Save** adds the current gradient to the end of the row, and **Remove** takes it out again. Drag a saved gradient to move it within the row, or right-click it and choose **Remove**. A saved gradient that follows the foreground and background colors keeps following them when you use it. The row holds up to 32 gradients, and the fill tool and the shape tool share it, so a gradient saved in one tool can be used in the other, including as the shape outline's gradient. IntraPaint remembers saved gradients between sessions.

While **Gradient** is checked, the Pattern dropdown's icons show the current gradient, so you can check its angle and colors before filling.

IntraPaint remembers the gradient between sessions.

---

### ![Filter brush tool icon](./tool_icons/filter_icon.png) Filter brush tool (Shift+U)

Apply any image filter to the image using brush strokes.

This tool uses the same filters that are found in the Filters menu.  See [Filter menu documentation](./menu_options.md#filters-menu) for more information about individual filters and their tool panel options.

#### Basic controls

- **Left-click**: Draw within the image.
- **Hold shift and left-click**: Draw a line from the last place you clicked.
- **Hold Alt while drawing**: Force the brush to follow a fixed angle.
- **"\[", "]", or mouse scroll wheel left/right**:  Change the brush size.
- **Hold Alt and right-click and drag**: Change the brush size. The outline stays where you pressed, and its edge follows the pointer. Release to keep the new size, or press Escape to restore the old one.
- **"<" and ">" keys**: Change the brush opacity. **Number keys 1 to 0** set it to 10% through 100%.
- **"{" and "}"keys**: Change the brush hardness.

#### User interface

<img src="./labeled_screenshots/tools/filter.jpg" alt="Screenshot of the filter brush tool controls, with specific elements numbered."/>

1. **Brush size slider**: Sets the exact brush width.
2. **Brush strength slider**: Sets the exact brush filter strength, between 0% (no effect) and 100% (full strength).
3. **Brush hardness slider**: Sets the brush edge hardness. At 100% brush edges are completely solid, at 0% brush edges fade evenly from the center.
4. **Tablet pen pressure controls**: Using the buttons on the right side of the sliders, pressure can be connected to any combination of size, strength, and hardness, to scale those values down as pressure decreases. These controls are only visible after IntraPaint first detects a connected drawing tablet.
5. **Filter preview**: A live preview of the current filter settings, shown only when the tool panel is large enough to fit everything.
6. **Antialiasing checkbox**:  When checked, extra smoothing will be applied to jagged pixel edges when drawing. This is most useful when hardness is near 100%.
7. **"Only inside selection" checkbox**:  When checked, the brush will only make changes within [selected](#selection-tools) content.
8. **Filter selection dropdown**: Choose between any of the available filters.  These are the current options:
   - **RGBA color filter**: Increase or decrease the strength of the red, green, blue and/or alpha color channels across filtered content.
   - **Brightness/contrast filter**: Increase or decrease image brightness and/or contrast.
   - **Blur filter**: Blur image content.
   - **Sharpen filter**: Strengthen edges within image content.
   - **Posterize filter**: Reduce color depth within the image.
   - **Saturation filter**: Adjust saturation levels of image colors.
   - **Invert filter**: Invert image pixel colors.

   Some filters will add extra controls beneath this section. Hold the mouse over any control to see a description of what it does.
9. Examples of available filters.

---

### ![Smudge tool icon](./tool_icons/smudge_icon.png) Smudge tool (Shift+S)

Smudge image content to adjust the placement of image elements and smooth away unwanted details.

#### Basic controls

- **Left-click and drag**: Smudge image content.
- **Hold shift and left-click**: Smudge a line from the last place you clicked.
- **Hold Alt while drawing**: Force the cursor to follow a fixed angle.
- **"\[", "]", or mouse scroll wheel left/right**:  Change the cursor size.
- **Hold Alt and right-click and drag**: Change the cursor size. The outline stays where you pressed, and its edge follows the pointer. Release to keep the new size, or press Escape to restore the old one.
- **"<" and ">" keys**: Adjust smudge tool opacity. **Number keys 1 to 0** set it to 10% through 100%.
- **"{" and "}"keys**: Adjust smudge tool hardness.

#### User interface

<img src="./labeled_screenshots/tools/smudge.jpg" alt="Screenshot of the smudge tool controls, with specific elements numbered."/>

1. **Size slider**: Sets the cursor size, adjusting how large of an area gets smudged.
2. **Strength slider**: Sets the smudging strength, between 0% (image content doesn't move at all) and 100% (image content continues moving no matter how far you drag).
3. **Hardness slider**: Sets the brush edge hardness. At 100% brush edges are completely solid, at 0% brush edges fade evenly from the center.
4. **Tablet pen pressure controls**: Using the buttons on the right side of the sliders, pressure can be connected to any combination of size, strength, and hardness, to scale those values down as pressure decreases. These controls are only visible after IntraPaint first detects a connected drawing tablet.
5. **Smudge preview**: A live preview of the current smudge settings, shown only when the tool panel is large enough to fit everything.
6. **Antialiasing checkbox**:  When checked, extra smoothing will be applied to jagged pixel edges when smudging. This is most useful when hardness is near 100%.
7. **"Only inside selection" checkbox**:  When checked, the smudge tool will only make changes within [selected](#selection-tools) content.
8. Examples showing how strength and hardness impact smudging.

---

### ![Clone stamp tool icon](./tool_icons/stamp_icon.png) Clone stamp tool (S)

Copy image content from one area to another using a brush.

#### Basic controls

- **Right-click**: Select a sample point within the image. The sample point will remain stationary until you start drawing or pick a new point.
- **Left-click**: Draw into the image, copying content from the sample point.  Once you start drawing, the sample point will begin moving with the cursor.
- **Hold shift and left-click**: Draw a line from the last place you clicked.
- **Hold Alt while drawing**: Force the brush to follow a fixed angle.
- **"\[", "]", or mouse scroll wheel left/right**:  Change the brush size.
- **Hold Alt and right-click and drag**: Change the brush size. The outline stays where you pressed, and its edge follows the pointer. Release to keep the new size, or press Escape to restore the old one.
- **"<" and ">" keys**: Change the brush opacity. **Number keys 1 to 0** set it to 10% through 100%.
- **"{" and "}"keys**: Change the brush hardness.

#### User interface

<img src="./labeled_screenshots/tools/clone_stamp.jpg"  alt="Screenshot of the clone stamp tool controls, with specific elements numbered."/>

1. **Brush size slider**: Sets the exact brush width.
2. **Brush opacity slider**: Sets the exact brush opacity, between 0% (fully transparent) and 100% (fully opaque).
3. **Brush hardness slider**: Sets the brush edge hardness. At 100% brush edges are completely solid, at 0% brush edges fade evenly from the center.
4. **Tablet pen pressure controls**: Using the buttons on the right side of the sliders, pressure can be connected to any combination of size, opacity, and hardness, to scale those values down as pressure decreases. These controls are only visible after IntraPaint first detects a connected drawing tablet.
5. **Clone stamp preview**: A live preview of the current clone stamp settings, shown only when the tool panel is large enough to fit everything.
6. **Antialiasing checkbox**:  When checked, extra smoothing will be applied to jagged pixel edges when drawing. This is most useful when hardness is near 100%.
7. **"Only inside selection" checkbox**:  When checked, the clone stamp tool will only make changes within [selected](#selection-tools) content.
8. **Source mode**: Sets if and how the sampling point should move.
   - **Fixed offset**: The image sampling point stays a fixed difference away from the cursor.
   - **Dynamic offset**: The image sampling point follows the cursor only while drawing.
   - **Fixed position**: The image sampling point always stays where it was placed.
9. **Offset inputs**: Controls the exact offset from the cursor to the copy sampling point.
10. **Sampling source point marker**:  Shows the area where image content will be copied from.
11. **Brush cursor**: Image content from the sampling point (10) is copied here as you draw.

---

### ![Color picker tool icon](./tool_icons/eyedropper_icon.png) Color picker tool (I)

Selects the color used by the brush, draw, and fill tools.  **Left-click** any spot within the image to copy the color at that spot. **Right-click** to instead set the background color.

#### User interface: Color picker panel

<img src="./labeled_screenshots/tools/color_picker.jpg"  alt="Screenshot of the color picker controls, with specific elements numbered."/>

The same color picker panel also appears in the "Color" dock. It arranges itself to fit the space it has: sections
that don't fit collapse to their headers, and clicking a collapsed header opens that section in a popup. In a small
Color dock, Wheel, Sliders and Saved become tabs instead.

1. **Header**: the foreground and background colors, and the current color's hex code. Click either color to open a
   color dialog, or use the corner controls to swap or reset them. Drag either color onto the saved colors to save it,
   or drop any swatch onto either color to use it there.
2. **Pick screen color** button: Pick a color anywhere on the screen, even within other applications. While picking a
   screen color, left-click to select the color under the cursor, or press Escape to cancel.
3. **Wheel**: drag around the outer ring to change hue, and inside the square to change saturation (left to right) and
   brightness (bottom to top). The ring and square use the OKHSV color model, so equal steps look about equally
   different.
4. **Sliders**: three sliders with number fields, and a fourth for alpha. The buttons above them switch the first three
   between RGB, HSV and OKLCH. Each track shows the colors that slider would produce. On OKLCH tracks, hatched sections
   are colors the screen can't show.
5. **Recent**: the colors you chose most recently, newest first. Click one to use it again.
6. **Saved**: your saved colors, up to 64. **Save** adds the current color, and **Remove** takes it out again. Click a
   saved color to use it, drag colors in to save or reorder them, and right-click one to remove it. The grid scrolls
   once it has more rows than fit.

Dragging the wheel or a slider changes the color right away. A color is added to recent colors when you release the
mouse, enter a hex code, click a swatch or pick a screen color.

---

### ![Text tool icon](./tool_icons/text_icon.png) Text tool (T)

Create and edit text within the image.  Each piece of text remains within its own layer, and can be edited with the text tool until explicitly converted to an image layer. Saving and re-opening the image in any format other than .ora converts all text layers to image layers.

#### Basic controls

- **Left-click and drag within the active text layer**:  Move the layer within the image.
- **Left-click and drag active text layer corners**:  Resize the text layer. If "Fit box" is selected, this switches it to "Free".
- **Left-click and drag outside of an active text layer**:  Create a new text layer.
- **Left-click an inactive text layer**: Switch to the clicked text layer.
- **Arrow keys**: move the active text layer. **Shift + arrow keys** move it ten pixels at a time.
- **"O", "P"**: Decrease or increase the text size, unless "Fit font" is selected.

#### User interface

<img src="./labeled_screenshots/tools/text.jpg" alt="Screenshot of the text tool controls, with specific elements numbered."/>

1. **Text input field**:  Type into this section to set the created text.
2. **Font list**: Choose between any font installed on your computer. IntraPaint will also load additional fonts from a configurable folder. View or update the location of the custom font folder in the settings under **"Files/Added font directory"**.
3. **Text size slider**: Set the size of the drawn text, unless "Fit font" is selected. The "px"/"pt" selection at the right switches between pixel and point measurements.
4. **Text style checkboxes**: Choose between bold, italic, underline, and strikethrough text rendering styles. Not all fonts will support all of these options.
5. **Text alignment options**: Choose how text will be horizontally aligned within the text layer.
6. **Text color**: Sets the color used when drawing text. This is the same color the brush uses. The switch beside it chooses between drawing the text in that color or with a gradient (see "Text and background gradients" below).
7. **Background color**: Sets the color drawn behind the text. The first button beside it sets it to the current background color. The switch after it chooses whether the text layer's background is left transparent, filled with the background color, or filled with a gradient.
8. **Box fit options**: Controls automatic size adjustments.
   - **Free**: Font and text layer size are not adjusted automatically.
   - **Fit font**: Automatically scale the font size so that the text fully fills the layer bounds.
   - **Fit box**: Automatically scale the layer width and height so that the text fully fits the layer at its current size.
9. **Text layer placement**: Controls the coordinates of the active text layer within the image.
10. **Text layer size**: Controls the size of the active text layer, unless "Fit box" is selected. Click the link button to preserve aspect ratio during changes.
11. **Text preview image**: A preview of the text and settings currently entered into the text tool controls.
12. The active text layer.
13. Various inactive text layers.

#### Text and background gradients

Choosing Gradient for the text or the background shows a **Gradient** section, with the same gradient editor the fill and shape tools use. Each gradient is stretched over the whole text layer, at the editor's angle.

- The text uses the main shared gradient, the one the fill tool and shape fills use. The background uses the secondary shared gradient, the one shape outlines use.
- While both the text and the background use a gradient, a **Text | Background** switch at the top of the section chooses which one the editor changes. Clicking the gradient preview in the Text or Background row chooses it too.
- Each text layer keeps its own copy of its gradients, with their colors fixed, so editing a gradient later doesn't change other text layers. Selecting a text layer loads its gradients into the editor, which also makes them the shared gradients the fill and shape tools use.
- When the tool panel is short, the Gradient section collapses to its header. Click the header to open the editor in a popup.

#### User interface, continued

<img src="./labeled_screenshots/tools/text_advanced.jpg" alt="Screenshot of the rest of the text tool controls, with specific elements numbered."/>

When the tool panel is large enough the "Advanced" section is shown after the rest of the controls, otherwise you'll find it under the "…" menu in the upper-right.

1. **Stretch field**: Controls how widely the text is rendered, as a percentage of the default width.
2. **Extra style options**: Toggles controlling whether overline, fixed-pitch, or font-specific kerning are applied when rendering text.

---

### ![Shape tool icon](./tool_icons/shape_icon.png) Shape tool (U)

Draws geometric shapes within the image.

#### Basic controls

- **Left-click and drag**: Draw a shape into the image.
- **Hold Shift**: Restricts new shapes to a 1:1 aspect ratio.

#### User interface

<img src="./labeled_screenshots/tools/shape.jpg"  alt="Screenshot of the shape tool controls, with specific elements numbered.">

1. **Shape type**: Selects what kind of shape is drawn.
2. **Vertex count slider**: Sets the number of outer points that new shapes will have. This is only visible when the shape type is polygon or star.
3. **Inner radius fraction**: Sets how far inner points extend outwards from the shape's center, as a fraction of the outer point radius.  This is only visible when the shape type is star.
4. **Line width slider**: Controls the outline width when drawing new shapes. Set to zero to disable outline drawing.
5. **Line color**: Set a custom color for the outline when drawing new shapes, use the current foreground color, or use a gradient (see [Gradient outlines and fills](#gradient-outlines-and-fills)).
6. **Line style dropdown**: Select between drawing solid outlines, and drawing various types of dashed/dotted lines.
7. **Custom dash pattern**: Only visible when the line style dropdown is set to "Custom pattern".  Patterns use the format "dash_length space_length ", repeated as many times as desired, where dash_length and space_length are both round numbers.
8. **Line join style dropdown**: Controls how shape outline connections are drawn.
9. **Fill color**: Set a custom fill color when drawing new shapes, use the current background or foreground color, or use a gradient (see [Gradient outlines and fills](#gradient-outlines-and-fills)).
10. **Fill pattern dropdown**: Select between basic patterns that can be used when filling new shapes.
11. **Antialiasing checkbox**:  When checked, extra smoothing will be applied to smooth jagged pixels along shape edges.
12. **Shape preview**: A preview showing how shapes will look when drawn with the current settings.
13. Examples of different shape options, fill patterns, and line styles.

#### Gradient outlines and fills

Both color dropdowns, under Outline and Fill, have a **From gradient** option. Each one stretches its gradient over the shape's bounds as you drag. The fill uses the same gradient as the fill tool. The outline has its own second gradient, so the two can differ. Fill patterns still apply to a gradient fill. While the drag is in progress, a patterned gradient previews as the plain gradient.

While either dropdown is set to **From gradient**, a **Gradient** section appears after the Fill section. It holds the same gradient editor as the fill tool (see [Gradient fills](#gradient-fills)), and when the panel is too small for it, it shrinks to its header, which opens the editor in a popup. The editor changes one gradient at a time:

- With only one of the two set to **From gradient**, the editor changes that one.
- With both set to **From gradient**, an **Outline | Fill** switch at the top of the section picks which one the editor changes. The section's header names it.
- Each dropdown set to **From gradient** shows a small preview of its gradient beside it. Click it to edit that gradient. Choosing **From gradient** in a dropdown also switches the editor to it.

While the fill uses a gradient, the Pattern dropdown's icons show the fill gradient. IntraPaint remembers both gradients, and which one the editor last changed, between sessions.

---

### ![Transform layer tool icon](./tool_icons/layer_transform_icon.png) Transform layer tool (V)

Move, scale, rotate or skew image layers or layer groups. Transformations are lossless when editing, or when saving in the .ora file format.

#### Basic controls

- **Left-click outside the active layer**: Activate the topmost visible layer at the clicked point.
- **Left-click and drag within the active layer**: Move the layer within the image.
- **Double-click the active layer**: Switch between scaling and rotation modes.
- **Left-click and drag layer corners**: Either scale or rotate the layer, depending on whether you're in scaling mode or rotation mode.
- **Left-click and drag edge midpoints**: In scaling mode, stretch the layer's width or height while the opposite edge stays in place. In rotation mode, skew the layer: the dragged edge slides along its own direction while the opposite edge stays in place.
- **Left-click and drag the center origin point**: Adjusts the point within the layer that the layer will rotate around and scale from. It snaps to the layer's corners, edge midpoints and center when dragged near them.
- **Right-click**: Select a layer under the cursor to activate.
- **Arrow keys**: Move the layer within the image. **Shift + arrow keys** move it ten pixels at a time.
- **Ctrl + arrow keys**: Resize the layer.
- **"O", "P" keys**: Rotate the layer counter-clockwise or clockwise.
- **Hold Shift**: When resizing the layer using the corner points, keep the layer's aspect ratio the same.

#### User interface

<img src="./labeled_screenshots/tools/transform.jpg" alt="Screenshot of the layer transformation tool controls, with specific elements numbered."/>

1. **X and Y position inputs**: Show where the transformation origin is within the image, and move the layer so the origin lands on the value you type. Rotating or scaling about the origin leaves them unchanged. To place a rotated layer exactly, snap the origin to a corner, then type where that corner should go.
2. **Width and height inputs**: Sets the layer's width and height in pixels, as measured before layer rotation is applied. Click the link icon between width and height to preserve aspect ratio during changes.
3. **Scale X and Scale Y inputs**: Also sets the width and height, but as multiples of the initial width and height instead of as absolute measurements.
4. **Angle input**: Sets the layer's angle of rotation. The **Skew** input beside it slants the layer, up to 80 degrees either way. Positive values lean the top edge to the right, like italic text. On a skewed layer, the height is the distance between the top and bottom edges.
5. **Revert button**:  Reset the layer transformation to whatever it was whenever the transformation tool was selected or the active layer changed, whichever was most recent.
6. **Clear transform button**:  Remove all transformations from the layer. This moves the layer to the top-left corner of the image, sets the rotation angle and skew to zero, and resets the layer's size to the actual resolution of its image content.
7. **Transform preview**: Shows the position of the active layer within the image.
8. The active layer, currently being transformed.
9. An inactive transformed layer.  To change which layer is transformed, use the layer panel or layer menu to set it as the active layer.

---

## Selection tools:

Selected content is marked with an animated outline and a striped overlay.  Outline animation and the overlay color can be changed in the Settings (Ctrl+K) under the Interface category, and the **Selection overlay** button in the main window's [view options](./controls.md#main-view) hides or shows the overlay.

### Selection properties:

- In the **Edit menu**, the **cut, copy, copy merged, paste, and clear** options act on selected content.
- The **Select menu** provides tools for editing the selection bounds.
- The [brush](#-brush-tool-b), [draw](#-draw-tool-shiftb), [eraser](#-eraser-tool-e), [fill](#-fill-tool-f), [filter brush](#-filter-brush-tool-shiftu), [smudge](#-smudge-tool-shifts), and [clone stamp](#-clone-stamp-tool-s) can all be set to only make changes within selected areas.
- All image filters can be restricted to only act on selected content.
- When the image generation mode is set to "Inpaint" (the default), image generation will only affect selected areas.

### Selection modes:

Every selection tool has a **selection mode toggle**, four buttons that set how a new selection combines with the existing one. The setting is shared by all selection tools.

- **Add** (the default): Add the new area to the selection.
- **Subtract**: Remove the new area from the selection.
- **Replace**: Discard the existing selection, and select only the new area.
- **Intersect**: Keep only the part of the existing selection that overlaps the new area.

Holding a modifier key when a selection starts overrides the toggle for that one selection. Each button shows the keys that select its mode, and while they are held, the toggle highlights the mode they select:

- **Hold Shift**: Add.
- **Hold Alt**: Subtract.
- **Hold Shift+Alt**: Intersect.
- **Hold Ctrl+Shift**: Replace.

The rectangle/ellipse and free selection tools and the magic wand tool use all four. The selection brush uses only Alt to subtract, because Shift already draws lines there; use the toggle or the "Shift+Q" key for the other modes. The modifiers can be changed in the Settings (Ctrl+K) under the "Keybindings" tab.

**On Linux, Alt+drag may move the window instead.** Many window managers (including XFCE, Cinnamon, MATE and KDE Plasma 5) use Alt+drag to move windows, and IntraPaint never sees the press. Either change the window manager's window-move key to Super, or bind IntraPaint's **Selection Subtract Modifier** to a different key such as Meta. The same applies to the other Alt shortcuts, such as the fixed-angle drawing modifier.

---

### ![Free Selection tool icon](./tool_icons/free_selection_icon.png) Free selection tool (L)

Select areas by outlining them.

#### Basic controls:

- **Left-click**: Add a new point to the new selection outline.
- **Return key, or click the first point**: Close the outline and apply it to the selection using the current [selection mode](#selection-modes), as long as there are at least two other points in the outline. The selection modifiers only count when held while clicking the first point.
- **Click and drag any other point**: Points within the outline can be adjusted until the selection is closed.
- **Escape key**: Cancel the selection, removing any pending selection points.
- **"Shift+Q" key**: Cycle through the selection modes: Add, Subtract, Replace, then Intersect.

#### User interface

<img src="./labeled_screenshots/tools/free_select.jpg" alt="Screenshot of the free selection tool controls, with specific elements numbered."/>

1. **Selection mode toggle**: Choose the [selection mode](#selection-modes).
2. **Select All button**: Select all image content.
3. **Clear Pins button**: Removes every [context pin](#-selection-brush-tool-q). Only shown in inpainting mode.
4. **Clear button**: Remove all selections.
5. **Selection bounds**: Lists the top-left image coordinates and size of the bounding box that exactly contains all selected content.
6. An in-progress selection.
7. Previously selected content.

---

### ![Selection brush tool icon](./tool_icons/selection_icon.png) Selection brush tool (Q)

Select content by drawing over it in the image, similar to the brush tool.  If using a pressure sensitive drawing tablet, the brush size will scale down with pen pressure.

#### Basic controls

- **Left-click**: Select content within the image, using the current [selection mode](#selection-modes). In Replace and Intersect modes, each stroke starts from a cleared selection, and Intersect keeps the part of the old selection that the stroke covers.
- **Right-click**: Add a context pin, or remove the pin under the cursor. A pin stretches the inpaint context crop to include its spot, without selecting it for inpainting. Pins stay until you remove them or use [Clear context pins](./menu_options.md#clear-context-pins-ctrlaltp). Pins need an image generator: without one, right-clicking does nothing, and disconnecting the generator removes every pin.
- **Right-click and drag**: Drag a new pin into place, or drag an existing pin to move it. Releasing a dragged pin outside the image removes it.
- **Hold Alt before pressing**: Subtract the stroke from the selection, whatever the mode is.
- **Hold shift and left-click**: Select a line from the last place you clicked, using the current mode. Hold Alt too to keep the line at a fixed angle.
- **Press Alt while drawing**: Force the brush to follow a fixed angle. If Alt was already held when the stroke started, release it and press it again.
- **"\[", "]", or mouse scroll wheel left/right**:  Change the brush size. The step grows with the brush size.
- **Hold Alt and right-click and drag**: Change the brush size. The outline stays where you pressed, and its edge follows the pointer. Release to keep the new size, or press Escape to restore the old one.
- **"Shift+Q" key**: Cycle through the selection modes: Add, Subtract, Replace, then Intersect.

#### User interface

<img src="./labeled_screenshots/tools/brush_select.jpg" alt="Screenshot of the selection brush tool controls, with specific elements numbered."/>

1. **Selection mode toggle**: Choose the [selection mode](#selection-modes).
2. **Brush size slider**: Change the size of the selection brush.
3. **Select All button**: Select all image content.
4. **Clear Pins button**: Removes every [context pin](#-selection-brush-tool-q). Only shown in inpainting mode.
5. **Clear button**: Remove all selections.
6. **Selection bounds**: Lists the top-left image coordinates and size of the bounding box that exactly contains all selected content.
7. Selected content, under the selection brush cursor. The rectangle around this area shows the cropped bounds used for inpainting selected content when "Limit context to the selection" is checked.
8. A context pin. The cropped bounds stretch to include it, but the pinned spot isn't selected for inpainting.

---

### ![Rectangle/Ellipse Selection tool icon](./tool_icons/shape_selection_icon.png) Rectangle/ellipse selection (M)

Select or deselect rectangular or elliptical regions in the image.

#### Basic controls

- **Left-click and drag**: Apply a region to the selection using the current [selection mode](#selection-modes).
- **Hold Shift, Alt or Ctrl+Shift before pressing**: Add to the selection, subtract from it, or replace it, whatever the mode is. Shift and Alt together intersect.
- **"M" key again, or "Shift+M"**: Toggle between rectangle and ellipse selection.
- **Press Shift while dragging**: Restricts new selections to a 1:1 aspect ratio. Shift held before pressing only adds; release it and press it again during the drag to also fix the aspect ratio.

#### User interface

<img src="./labeled_screenshots/tools/shape_select.jpg"  alt="Screenshot of the shape selection tool controls, with specific elements numbered."/>

1. **Selection mode toggle**: Choose the [selection mode](#selection-modes).
2. **Rectangle/ellipse toggle**: Switch between rectangular and elliptical regions.
3. **"Fixed 1:1 ratio" checkbox**: When checked, every new selection is a square or circle.
4. **Select All button**: Select all image content.
5. **Clear Pins button**: Removes every [context pin](#-selection-brush-tool-q). Only shown in inpainting mode.
6. **Clear button**: Remove all selections. The position and size below it are the bounding box that exactly contains all selected content.
7. Selected content.

---

### ![Magic wand tool icon](./tool_icons/magic_wand_icon.png) Magic wand tool (W)

Select content based on connected regions and color similarity.

#### Basic controls

- **Left-click**: Apply connected areas with colors that match the clicked spot to the selection, using the current [selection mode](#selection-modes).
- **Hold Shift, Alt or Ctrl+Shift while clicking**: Add to the selection, subtract from it, or replace it, whatever the mode is. Shift and Alt together intersect.

#### User interface

<img src="./labeled_screenshots/tools/magic_wand.jpg" alt="Screenshot of the magic wand tool controls, with specific elements numbered."/>

1. **Selection mode toggle**: Choose the [selection mode](#selection-modes).
2. **Fill area mode**: Choose between different methods of content selection.
   - **Connected**: Clicking selects connected regions with similar colors.
   - **By color**: Clicking selects all regions with similar colors, even disconnected ones.
   - **Holes**: Clicking selects a connected region within the current selection, ignoring image content.
3. **Color threshold slider**: Controls how closely colors must match when filling connected areas. At 0, only connected areas with the exact same color will be selected. The accepted color range expands as the threshold value increases.
4. **"Sample merged" checkbox**:  When checked, the magic wand tool will use all image layers to determine where to select. When unchecked, content outside the active layer will be ignored.
5. **Select All button**: Select all image content.
6. **Clear Pins button**: Removes every [context pin](#-selection-brush-tool-q). Only shown in inpainting mode.
7. **Clear button**: Remove all selections.
8. **Selection bounds**: Lists the top-left image coordinates and size of the bounding box that exactly contains all selected content.
9. Selected content.

---

## ![Generation area tool icon](./tool_icons/gen_area_icon.png) Generation area tool (C)

Controls the area of the image in use for AI image generation. AI generators are restricted to certain resolutions, but this tool lets you use them with images of any size.  When you click "Generate", the AI generator will only act on the area selected by this tool, and only content within this area will influence generated imagery.  See the [inpainting guide](./inpainting_guide.md) for more details.

### Basic controls

- **Left-click and drag inside the area**: Move the generation area, keeping the spot you grabbed under the pointer.
- **Left-click and drag outside the area**: Center the generation area on the clicked spot, then keep moving it while you drag.
- **Left-click and drag a handle**: Resize the generation area. While this tool is active, the area's outline has eight square handles. Corner handles keep the area's aspect ratio, and edge handles move one side.
- **Hold Shift while dragging a corner handle**: Resize freely, without keeping the aspect ratio. This is the reverse of Shift's usual meaning, because keeping the aspect ratio is the safer default here.
- **Right-click**: Resize the generation area, without changing its position.  Hold Shift to keep the generation resolution's aspect ratio.
- **Arrow keys**: Move the generation area. **Shift + arrow keys** move it ten pixels at a time.
- **Shift + scroll wheel**: Change the inpaint context. This works with any tool, over the image or the Navigation panel.

Each drag is one undo step. Resizing applies the resolution rule as the size changes, and adds the finished size to the recent area sizes.

### Following the selection

In inpainting mode, the generation area moves after you change the selection or its context pins, so that it contains them along with the inpaint context. It moves only as far as needed, never changes size, and centers on a selection too large to fit. Undo and redo never move it, and moving it by hand isn't overridden until the selection changes again. Change this with **"Generation area follows selection"** in [settings](./menu_options.md#preferences-ctrlk) under the **"Editing"** category: **"Minimal move"** (default), **"Center on selection"**, or **"Off"**.

### User interface

<img src="./labeled_screenshots/tools/gen_area.jpg" alt="Screenshot of the generation area tool controls, with specific elements numbered."/>

1. **Position fields**: Sets the position of the generation area's top-left corner within the image.
2. **Size fields**: Sets the generation area's size, measured in pixels. Click the link icon between width and height to preserve aspect ratio during changes.
3. **Area size buttons**: Resize the generation area in one click, keeping its center where it is.
   - **"Full image"**: Covers the entire image.
   - **"Square"**: The largest square that fits in the image.
   - **"Previous"**: Switches back to the size used before the current one. Press it again to switch back.
   - **Recent sizes**: Up to four generation area sizes you've used recently, labeled with their size.
4. **Custom size field**: Type a size such as `768` (a square) or `640x480`, then press Enter to resize the area.
5. **Generator info**: Displays how the image generator scales generated content within the area. Click "Edit" to switch focus to the [Image Generation panel](./stable-diffusion.md#image-generation-panel) to change these settings.
6. **Generation area**: The dotted outline shows the generation area. While this tool is active, drag the square handles on the outline to resize it. Corner handles keep the aspect ratio unless you hold Shift, and edge handles move one side.

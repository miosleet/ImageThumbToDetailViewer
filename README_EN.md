# ImageThumbToDetailViewer (选片助手工作台)

A desktop tool for the photo-review workflow: thumbnail browsing, full-size viewing, and batch selection, plus batch copy / move of the selected images to a folder or the recycle bin, exporting the selected images as a single image, and Image Adjust Export. Supports RAW.

Built with **PySide6**.

---

## Features

### Browsing
- **Open Folder (打开文件夹)**: lists every supported image in the folder (current folder only, no recursion into subfolders), sorted by file name.
- **Thumbnail grid**: shows thumbnails as a grid. Virtualized rendering that only draws the visible tiles; images are loaded on demand in a background thread, so large folders won't freeze the UI.
- **Zoom (Ctrl + wheel)**: steps through zoom levels, from a dense grid of about 10 columns up to single-image magnification (up to about 4x), and keeps the image under the cursor in the same spot after zooming.
- **Multi-threaded loading**: grid previews are downscaled to a 1280 px long edge and decoded in parallel by 4 threads by default; full-quality decoding in single-image mode uses 2 threads (higher memory use).
- **Thumbnail cache**: 80 thumbnails are kept in memory by default; beyond that the ones farthest from the visible area are dropped. The count is configurable in Settings.
- **Load all thumbnails**: when enabled in Settings, opening a folder loads every thumbnail and keeps them in memory (no visible-range eviction), useful for small folders or to avoid re-decoding while scrolling.
- **Full-quality single image**: in 1-image-per-row mode (including magnification) images are re-decoded at full resolution in the background and swapped in, keeping the large view sharp.

### Selecting
- **Click** anywhere on a tile: check / uncheck.
- **Shift + click**: range selection (file-manager style).
- **Match by file name (Enter)**: type file names or fragments, separated by English / Chinese commas. An exact file-name match takes priority, then substring matching; each entry matches at most one file. The matches become the current selection, and manual selections are also written back to the input box.
- **Select All (Ctrl + A)**: check every image in the current folder in one click.
- **Deselect All (Esc)**: clear the selection.

### Copy/Move/Delete
- **Copy to New Filter Folder / Move to New Filter Folder**: create `筛选_XX` next to the current folder, using the smallest unused number. After a move, the thumbnail grid is refreshed.
- **Copy to Folder (Ctrl + C) / Move to Folder (Ctrl + X)**: copy or move the selected images to any destination folder. On Windows it runs robocopy in multi-threaded mode; other platforms fall back to Python's shutil. A move within the same drive is done by renaming (no data is transferred, so it is instant); a cross-drive move copies with robocopy and then deletes the source. Files whose names already exist in the destination are always skipped — existing files are never overwritten or modified — and the skipped names are listed in the result dialog.
- Copy / move runs on a background thread, with a live "processed / total" counter at the bottom right.
- The completion dialog can open the destination "in the file manager", or "in the viewer" to switch the workbench to that folder.
- **Move to Recycle Bin (Del/Backspace)**: shows a confirmation dialog first, then sends the files to the recycle bin. After that, the thumbnail grid is refreshed.

### Export Stitched Thumbnails
- **Export Stitched Thumbnails (Ctrl + S)**: stitches the selected images into one big image (total width 3840) using the current zoom level's column count; each cell is a thumbnail with its file name, and the height grows with the number of rows (a single column when magnified). Can be exported as PNG / JPEG.

### Image Adjust Export
- **Image Adjust Export (Ctrl + Shift + S)**: opens a dialog that branches by selection count; both allow the target format (jpg / png), a file-size cap (MB, blank = highest quality) and the output folder.
  - **Multiple images selected**: set "Max long edge (px)" — blank keeps the resolution, otherwise each image is scaled proportionally so its long edge equals the value. File names keep the originals and auto-avoid duplicates.
  - **Exactly 1 image selected**: the dialog is the same size as the main window, with a preview pane on the left and an editor pane on the right.
    - Preview pane: an "export region" defines the final image (normal inside, dimmed outside). Drag a corner handle to scale (keeping aspect), an edge handle to rotate, left-drag to move the image, the wheel to zoom around the cursor, right-drag to pan the view; slice lines (bright blue) and gap masks (black) are drawn in the export region, and any area not covered by the image is shown in red.
    - Editor pane: resolution (uncheck the aspect lock to set width / height independently, which changes the export region's aspect ratio), slicing (X / Y count and gap in px, default 1×1 = no slicing), target format, file size, output file, and a "Reset to initial" button.
    - Export: if the image does not fully cover the export region, the uncovered area is filled black and an extra confirmation is shown; when slicing, files go into a new subfolder named after the source image (with `(x)` on name collisions) and are named `_slice_n` (left→right, top→bottom).

---

## Shortcuts

| Shortcut | Action |
| --- | --- |
| Wheel | Scroll vertically |
| Horizontal wheel (if available) | Pan left / right |
| Ctrl + wheel | Zoom in / out |
| Click a tile | Check / uncheck |
| Shift + click | Range select |
| Ctrl + A | Select all |
| Esc | Deselect all |
| Ctrl + S | Export stitched thumbnails |
| Ctrl + Shift + S | Image Adjust Export |
| Ctrl + C | Copy to folder |
| Ctrl + X | Move to folder |
| Del / Backspace | Move to recycle bin (when the image view has focus) |
| Enter (in the name box) | Match names |

---

## Supported formats

- **Common images**: JPG, JPEG, PNG, BMP, GIF, TIF, TIFF, WEBP
- **RAW**: ARW, CR2, CR3, NEF, NRW, DNG, RAF, RW2, ORF, PEF, SR2, SRF, 3FR, ERF, KDC, MRW, RAW, RWL, X3F, IIQ, MOS, MEF, ARI

---

## Requirements

- **Windows** (copy / move uses the built-in robocopy in multi-threaded mode; the recycle bin relies on the Windows shell. Other platforms fall back to shutil for copy / move, and the recycle bin is unavailable)
- Python 3.10+ to run from source
- Packages: `PySide6`, `Pillow`, `rawpy`

## User Configuration

Config file: `%LOCALAPPDATA%\MioSleet\ImageThumbToDetailViewer\config.json` (macOS / Linux use the platform's standard config directory).

Stores: preview long-edge limit and thread counts, thumbnail cache size, the "Load all thumbnails" checkbox state, robocopy threads and batch size, the last opened folder, Image Adjust Export defaults (format / size limit / long edge), and the main window size and position. Delete the file to restore defaults.

The **Settings** button at the right of the toolbar edits these tunables (preview resolution and thread counts, thumbnail cache size, robocopy threads and batch size, export defaults). Saving writes the config file immediately and takes effect right away; **Restore Defaults** only resets the input fields and still requires Save.

---

## Running

### From source
```bash
pip install PySide6 Pillow rawpy
python MainCode/ImageThumbToDetailViewer_v3.3.py
```

### Prebuilt single-file exe
Double-click `dist/ImageThumbToDetailViewer_v3.3.exe`. It is built in windowed mode and **shows no console window**.

---

## License

This project is licensed under **CC BY-NC-SA 4.0**
(Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International).

- **Attribution**: when you use, redistribute, or adapt it, give appropriate credit, provide the source, and indicate whether changes were made.
- **NonCommercial**: you may not use it for commercial purposes.
- **ShareAlike**: any modification or derivative work must be released under the same license.

See [LICENSE](LICENSE) for the full text, or visit
https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode .

---

## Author

**MioSleet**

- GitHub: https://github.com/miosleet
- Bilibili: https://space.bilibili.com/12788388 (密苏里秘书舰_澪霰)
- Douyin: MioSleet (澪霰就是零线)

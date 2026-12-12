# Riviera: Original Art Restoration

Restore Riviera: The Promised Land's original bathing illustrations and matching dialogue portraits in the English Steam release.

I made this mod to fight back against endless video game censorship and preserve art as its creators originally presented it, regardless of its subject matter or whether I—or anyone else—agree with it. That freedom is a foundation of free speech in a free society. This project follows my preference for the original GBA artwork.

## Download and install

1. Download **[Riviera-Restoration-v1.0.0.zip](https://github.com/CmdrFemShep/riviera-original-art-restoration/releases/download/v1.0.0/Riviera-Restoration-v1.0.0.zip)** from [Releases](https://github.com/CmdrFemShep/riviera-original-art-restoration/releases/latest).
2. Extract the whole ZIP into a folder. Close Riviera.
3. Double-click **Install.cmd**. The installer finds your Steam library, checks the game files, builds the changes, and keeps original backups.
4. Launch Riviera **through Steam**.

Requires Windows, the English Steam version of Riviera, and **[Python 3.10 or newer](https://www.python.org/downloads/windows/)**. Install Python first if the launcher reports it is missing. No pip packages, image editor, GBA ROM, or PSP game are needed to install this release. Keep enough free space to stage both asset archives and retain their backups.

If the game folder cannot be found, the installer asks for it. You can also run:

```text
python installer.py install --game "D:\SteamLibrary\steamapps\common\Riviera"
```

**To uninstall:** close the game and double-click **Restore.cmd**. Keep the original backups in `assets/.riviera-original-art-backup`. Saves and gallery unlock progress are not modified by this installer.

Steam updates or Verify Integrity may replace the modified archives. This release checks the exact supported original files and stops on an unsupported build or conflicting changes; see [DETAILS.md](DETAILS.md).

## What it restores

- Both bath events use the original GBA compositions at **1920 × 1280**.
- Each event's two newer variant slots deliberately use the **same original illustration**, retaining the separate captions.
- All **four gallery thumbnails** match their restored full-size images.
- **31 large and 31 small portrait resources** use 13 restored PSP source portraits, including dialogue and face-gallery copies.
- Portrait transparency and smooth outlines were repaired and checked in-game.

The HD versions of the original GBA compositions were already present in the Steam archives. This mod copies those existing images into the slots used by the newer event variants and updates the thumbnails. It does not need to ship those CGs or complete game archives. The original images' presence in the files does not establish why the developers chose different versions for those event slots.

The missing matching portraits came from the PSP release. They were externally AI-upscaled, then fitted to the game's canvases, given transparency using the original masks, and refined to smooth their outlines. These are enhanced source portraits, not newly discovered official HD portraits. The ready-to-use HD portrait pack is included in the main download and is also a [separate release asset](https://github.com/CmdrFemShep/riviera-original-art-restoration/releases/download/v1.0.0/Riviera-HD-Portraits-v1.0.0.zip).

## Before and after

The same gallery page before installation:

![Original Steam gallery thumbnails](gallery-before.png)

After installation, the four previews match the restored artwork:

![Restored gallery thumbnails](gallery-after.png)

The two restored full-size illustrations:

![First restored illustration in the Steam gallery](restored-first-scene.png)

![Second restored illustration in the Steam gallery](restored-second-scene.png)

## Scope and verification

Tested on the **English Steam build 15612042**, game version **1.0.3**. The restored scenes, dialogue portraits, smooth outlines, full-size gallery images, and matching thumbnails were checked in-game. The gallery screenshot shows 92/92 CGs on the tester's save; installing the mod does **not** unlock them.

Some Steam-only NPC reaction slots reuse that NPC's single original PSP bath expression. Alternate palette slots use the PSP source colors. This is an artwork restoration; dialogue and audio have not been audited. See [technical details and checks](DETAILS.md) for the exact changes and installer behavior.

## Credits

Original game and artwork: **STING** and the respective rights holders. PSP source portraits were externally enhanced with Venice AI; transparency repair, fitting, contour refinement, archive work, and verification were completed with Codex assistance. Container format research benefited from [caribbeansc/riviera-i18n's format documentation](https://github.com/caribbeansc/riviera-i18n/blob/main/docs/specs/SPEC-001-containers.md).

This is an unofficial fan restoration. The game and its original artwork remain the property of their respective rights holders.

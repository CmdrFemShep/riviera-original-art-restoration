# Technical details

## Supported release

English Steam app **2891280**, build **15612042**, game version **1.0.3**. Other depots, languages, and later archive revisions have not been verified. Original archive checksums:

| Archive | SHA-256 |
| --- | --- |
| `assets/data.bin` | `08107f885c2d7e9a232af63e422eda355aeb66820040b9abb9e40a7abf5bce43` |
| `assets/data_en.bin` | `b161cb33f3861795fa1be1d5f2ab4bcf4943bd0df7845b17dc4f35e15dc7bd37` |

## Changes

The installer reads the original CGs and thumbnails from your own verified Steam files:

| Target in `data_en.bin` | Original source in the same archive |
| --- | --- |
| `data/event/e_psp_13.pck` → `e_psp_13.webp` | `data/event/e_11.pck` → `e_11.webp` |
| `data/event/e_psp_14.pck` → `e_psp_14.webp` | `data/event/e_11.pck` → `e_11.webp` |
| `data/event/e_psp_15.pck` → `e_psp_15.webp` | `data/event/e_15.pck` → `e_15.webp` |
| `data/event/e_psp_16.pck` → `e_psp_16.webp` | `data/event/e_15.pck` → `e_15.webp` |

Within `data/event/extra.pck`, `ext01/e_psp_13.webp` and `14` use `ext01/ext1_14.webp`; `15` and `16` use `ext01/ext1_18.webp`. Those are the existing official 256 × 128 previews. The other 177 entries in that package and all eight CG caption textures remain byte-for-byte unchanged.

The separate portrait ZIP supplies 62 WebP resources in `data/bustup/` and `data/bustup_s/`. Thirteen distinct PSP portraits provide the source poses. Each affected character's additional reaction or palette slots reuse the matching source where the PSP did not contain a distinct version. Normal clothed portraits are unchanged.

Enhanced portraits were fitted to the existing resource dimensions. Original alpha masks supplied transparency; soft-edge colors were corrected to remove the flattened background. A later conventional contour refinement preserved fully opaque RGB and changed less than 0.33% of each silhouette. Lossless WebP conversion was verified against the fitted images. AI enhancement can alter fine details, so these should be described as enhanced PSP artwork rather than untouched official HD art.

## Installer behavior

The installer uses only Python's standard library. It detects Steam libraries, verifies the portrait ZIP and every included resource against SHA-256 hashes, and checks original archive hashes. A complete copy of the original asset archives is kept in `assets/.riviera-original-art-backup`.

It builds both replacement archives in staging, reads them back, verifies the intended CG/thumbnail/portrait substitutions, and checks that unrelated payloads and captions are preserved before installation. Installation uses the transactional backup manager. A failure during replacement rolls back the previous archive state. Restore checks the backup and current-state metadata before overwriting files.

Do not delete or replace the original backups to force an update. If Steam or another mod has changed an archive, the installer stops instead of guessing. Restore this mod before combining it with other archive modifications. If the game has updated to an unsupported revision, wait for a compatible mod release.

No executable patch, save edit, gallery unlock, account operation, or game download is performed. The public download contains installer code, metadata, screenshots, and the restored portrait resources. It contains no complete game archive, ROM, ISO, personal save, or configuration.

## Command-line use

```text
python installer.py install --game "YOUR RIVIERA FOLDER"
python installer.py restore --game "YOUR RIVIERA FOLDER"
python installer.py build --game "YOUR RIVIERA FOLDER" --out "YOUR OUTPUT FOLDER"
```

`build` creates verified candidate archives without installing them. Add `--portraits-zip "PATH TO PORTRAIT ZIP"` to use a particular local copy. The standard bundle already includes that ZIP adjacent to the installer. If running the source download without it, the installer retrieves the fixed v1.0.0 asset from this repository's GitHub Release and verifies its hash.

## Verification

Archive comparisons confirm 62 portrait resource replacements, four CG-package substitutions, and four matching thumbnails. All 1,615 unrelated outer-archive payloads are preserved. CG source bytes and thumbnail source bytes are copied exactly. English and Japanese caption textures inside the affected CG packages are preserved.

In-game checks covered the first bath event, its affected dialogue portraits and refined outlines, both events' full illustrations in the gallery, and the final four gallery previews. The public installer has separate fixture tests for install/restore, validation failures, Steam-path detection, and transactional behavior, plus a dry build against the verified real archives.

Expected modified archive hashes are recorded in `release_manifest.json` for reproducibility. Compression-library versions can produce different compressed streams; the installer also checks content and preservation rather than relying solely on modified-file hashes.

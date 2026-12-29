# Copy listed BOMs into a compare folder

Run from source (no .exe). One command; the list is pasted into the window each time.

1. Run (add one `--source` per reprint folder; quote paths with spaces):
   `python -m bom_compare.copy_listed --source "C:\path\originals" --source "C:\path\reprint V2" --source "C:\path\reprint V3" --dest "C:\path\to_compare"`
   Add `--dry-run` first to see what would be copied.
2. Paste the list (one ZMAV or model per line), then press Enter on an empty line. (Or use `--list file.txt`.)
3. Point the compare tool's folder mode at the `--dest` folder.

- Version: files in a plain folder are V1. A folder whose name ends in V2, V3... (any case) or a file name ending in _V2 / _V3 carries that version. For each ZMAV the highest version is copied; same version twice: newest file wins. The others are listed as not used.
- Copies are saved as plain `<ZMAV>_<model>.xlsx` (the _V2 suffix is dropped), so the compare tool reads them.
- Matching is by file name, exact after case, spaces and dashes. K suffixes are kept (-0K is not -00).
- OneDrive online-only files are downloaded when copied. Each copy is checked (same size, opens as Excel); failures print COPY FAILED and exit code 1, as do list entries with no file (NOT FOUND).
- A log `<dest folder name>_copy_log.csv` is written next to the dest folder: source folder, file, version choice. Sources are only read.

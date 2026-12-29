# Copy listed BOMs into a compare folder

Run from source (no .exe). Put one ZMAV or Macola model per line in a text file, then:

1. `python -m bom_compare.copy_listed --list list.txt --source "C:\path\to\exports" --dest "C:\path\to\to_compare" --dry-run`
2. Check the output, then run the same command without `--dry-run`.
3. Point the compare tool's folder mode at the `--dest` folder.

- Add `--recursive` to also search sub-folders of the source.
- Matching uses the file name `<ZMAV>_<model>.xlsx` (a trailing "(2)" is fine), exact after case, spaces and dashes. K suffixes are kept.
- If several copies of one ZMAV exist, the newest (last modified) is copied; the others are listed as not used.
- Entries with no file are printed as NOT FOUND (exit code 1). A log `<dest folder name>_copy_log.csv` is written next to the dest folder.
- Source files are only read, never moved or changed.

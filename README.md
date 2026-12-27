# BMX — Burmax Compression

**Version 1.0.1** · GPL-3.0-only · Experimental lossless archival tool

[Русская документация](README.ru.md) | [Archive format (Russian)](FORMAT.ru.md) | [License](LICENSE)

BMX combines independently implemented, established lossless techniques: block dictionary coding, canonical Huffman coding, BWT/MTF/RLE, adaptive arithmetic coding, and reversible prediction. It selects a representation per block. The archive stores a SHA-256 digest of the original bytes; unpacking verifies it.

BMX is an experimental hybrid codec, not a claim of a mathematically new compression algorithm or a guarantee of better compression than ZIP or XZ. Already-compressed and random inputs may grow slightly.

## Quick start

Requirements: Python 3.9+; Tkinter for the desktop GUI. No third-party Python packages are needed.

Open a terminal in the project directory:

```sh
python gui.py
```

On Windows, `start_gui.bat` is an alternative; on Linux/macOS, use `sh start_gui.sh` or `python3 gui.py`. The current GUI is Russian-language. On some Linux distributions Tkinter is a separate package (e.g. python3-tk).

Optional C acceleration (GCC or Clang installed):

```sh
python native.py
```

The program automatically falls back to pure Python when the platform-specific library is not available.

## Command line

```sh
python bmx.py c input.bin input.bin.bmx --profile balanced
python bmx.py d input.bin.bmx restored.bin
python bmx.py i input.bin.bmx
python bmx.py v input.bin.bmx
python bmx.py d input.bin.bmx restored.bin --max-output 1000000000
```

- `fast`: prioritizes speed, may produce larger archives.
- `balanced`: default, skips expensive methods when unlikely to help.
- `max`: tests the full selection of supported encodings.
- `i`: inspects the header; the displayed hash is not yet verified.
- `v`: restores and verifies in memory in small blocks, without writing the restored file.
- `--max-output`: optional restored-size limit in bytes.

The GUI supports a queue of individual files, three profiles, unpacking, verification, progress, and cancellation between blocks. Each input is stored as its own archive.

Existing destination files are not overwritten. Completed output is published without overwriting existing files: by rename on Windows and by hard link on other platforms. Keep your original files and backups while testing experimental software.

## Tests

```sh
python -m unittest -v test_bmx test_gui_jobs test_release
python -m unittest -v test_gui_jobs test_release
python profile_benchmark.py sample.txt --profile all
python benchmark_files.py sample.txt
```

The original 1.0 release candidate passed 21 test cases on Linux with the optional native module and 11 portable tests without it. Tests include archive-version compatibility, corruption, short reads, boundary sizes, randomized data, output limits, cancellation and overwrite protection. The public repository contains only source code, documentation and synthetic test generators, not private sample files.

The included GitHub Actions workflow is intended to test Linux, Windows and macOS. GUI rendering and Windows/macOS execution were not manually verified during local development.

## Limitations

This is a source release, not a standalone EXE or Android app. One archive stores one file's contents; directory archives, original metadata, encryption, repair, and random-access extraction are not supported. SHA-256 detects changes in the recovered data but does not repair damage or authenticate a sender.

## License

GNU General Public License, version 3 only (GPL-3.0-only). See [LICENSE](LICENSE).

Version 1.0.1 fixes false source-change errors on Windows and makes action buttons visible in compact windows. The archive format is unchanged.

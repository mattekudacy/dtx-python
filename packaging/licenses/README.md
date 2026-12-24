# License texts for the installers

`third_party.py` puts these into `THIRD_PARTY_LICENSES.txt` together with the license
files that the bundled Python packages carry. Each is a copy of the text published by
the project it names (FreeType's is its FTL, which it offers as one of two licenses).

- `native/`: libraries and fonts that arrive inside wheels or Python itself.
- `packages/<name>/`: for a package whose wheel has no license file.

When an upgrade brings a new library, the installer build stops and names it: add its
text here and a rule to `NATIVE` in `third_party.py`.

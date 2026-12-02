# Third-party notice — Kronos

The files in this directory are vendored from the Kronos project.

- Source: https://github.com/shiyu-coder/Kronos
- Commit: `67b630e67f6a18c9e9be918d9b4337c960db1e9a`
- Files: `kronos.py`, `module.py`
- Licence: MIT — see `LICENSE` in this directory (Copyright (c) 2025 ShiYu)

Modifications made when vendoring:

1. `kronos.py`: `from model.module import *` → `from .module import *` so the
   files work as a package. No other changes.

Pretrained weights are downloaded at runtime from Hugging Face
(`NeoQuasar/Kronos-Tokenizer-base`, `NeoQuasar/Kronos-small`, `NeoQuasar/Kronos-base`)
under their own MIT licence. They are not stored in this repository.

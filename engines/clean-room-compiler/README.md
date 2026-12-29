# Clean-Room Knowledge Pack Compiler

Zero-dependency Python 3.12+ offline compiler that joins five Great Library shelves (`parts-graph.json`, `vertical-atlas/`, `god-questions/`, `frontier-patterns/`, and `people-graph/`) into a deterministic, licence-audited, source-cited `siso.knowledge-pack/1` JSON bundle.

## Fail-Closed Guarantees

1. **Strict permissive SPDX licence fence**: rejects any GPL, AGPL, LGPL, MPL-2.0, SSPL, BUSL, Commons-Clause, CC-BY-4.0, or unknown licence.
2. **Privacy & client-name fence**: rejects private/client deny words, home paths, private network IPs, real emails, phone numbers, and secrets.
3. **Source citation integrity**: every compiled item carries a verified `https://` URL, 64-hex SHA-256 hash, repository path, and permissive SPDX identifier; unverified or non-permissive background references are stripped and counted.

## Usage

```bash
# Compile a pack for retail, agency, or platform CI
python3 engines/clean-room-compiler/compile_pack.py --target vn-retail-shop
python3 engines/clean-room-compiler/compile_pack.py --target agency --out /tmp/agency-pack.json
python3 engines/clean-room-compiler/compile_pack.py --target platform-ci --json

# Verify all built-in targets compile cleanly with zero violations
python3 engines/clean-room-compiler/compile_pack.py --check

# Run unit and planted-fault tests
python3 -m unittest discover -s engines/clean-room-compiler -p 'test_*.py'
```

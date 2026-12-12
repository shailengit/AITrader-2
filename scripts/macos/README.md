# macOS launchers

Install the two app icons:

```bash
./scripts/macos/install_launchers.sh
```

They are installed to `/Applications` when writable, otherwise to
`~/Applications`. Override with:

```bash
TRADECRAFT_APP_DIR="$HOME/Applications" ./scripts/macos/install_launchers.sh
```

- **TradeCraft.app** starts `./dev.sh`, waits for the frontend, and opens
  `http://localhost:5173`.
- **TradeCraft Stop.app** stops the servers cleanly and restores the launchd
  backend agent.

Runtime logs remain in `.dev-logs/`:

```bash
tail -f .dev-logs/launcher.log
tail -f .dev-logs/backend.log
tail -f .dev-logs/frontend.log
```

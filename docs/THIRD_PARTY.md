# Third-party source attribution

## Desktop shell (0.9.6)

CSSwitch uses the sidebar directory, page header and segmented mode control from
[CC Switch v4.0.46](https://github.com/farion1231/cc-switch/releases/tag/v4.0.46),
commit `5d7c941641df46edb66bde2e63a9305fe830a890`. The component adaptations in
`desktop/shell/` originate from `src/components/shell/Sidebar.tsx`,
`src/components/shell/AppPageHeader.tsx` and `src/components/ui/segmented-control.tsx`.
They render to local markup at build time. CSSwitch binds its own Science views,
commands and status to those controls. The theme tokens in
`desktop/src/cc-switch-theme.css` come from the same tag's `src/index.css` and
`tailwind.config.cjs`.

Copyright (c) 2025 Jason Young. The full MIT license is in
`desktop/src/assets/cc-switch-LICENSE.txt` and is bundled with the application.

## Net.Coffee environment dashboard (0.9.0)

The environment page visually follows the card arrangement requested by the user
from https://ip.net.coffee/claude/. Its HTML, CSS, JavaScript and native detection
implementation are written for this repository. No upstream JavaScript bundle,
analytics, session reporting, fingerprint upload or private scoring algorithm is embedded.
Public IP risk/geo responses are attributed to their source; scores are explicitly
third-party reputation data, not Anthropic account status. See ENVIRONMENT.md for
endpoints, caching, privacy and availability limits.

Country flags use the locally bundled `flag-icons` 7.6.0 assets (MIT, Lipis),
https://github.com/lipis/flag-icons. The license is included in
desktop/src/assets/flag-icons-LICENSE.txt. No runtime image CDN requests are made.

CSSwitch Next 0.8.27 adapts the countdownStr, barPercent and formatRelativeTime functions from
[CC Switch quotaRules.ts](https://github.com/farion1231/cc-switch/blob/cdca0984231021c4eb7e8978af8670cd29c6e415/src/components/quota/quotaRules.ts).
The compact account quota columns follow AccountQuota.tsx in the same revision.
They are translated from React/TypeScript into this application's existing vanilla JavaScript and CSS.

Upstream: https://github.com/farion1231/cc-switch
Revision: cdca0984231021c4eb7e8978af8670cd29c6e415
Copyright (c) 2025 Jason Young. MIT License.
Full license: desktop/src/assets/cc-switch-LICENSE.txt (included in packaged frontend assets).

The Science routing adapter is specific to Science's native organization/workspace model.
Claude Code's CLAUDE_CONFIG_DIR account isolation does not provide Science native identity hot switching.

## Bundled macOS Python runtime (0.8.28)

CPython 3.13.18 from Astral python-build-standalone release 20261026, with separate
aarch64 and x86_64 archives, pinned by SHA-256 in scripts/prepare-macos-runtime.py.
Upstream: https://github.com/astral-sh/python-build-standalone
Runtime licenses remain in its distribution. Dependencies and their licenses are
shipped in site-packages (cryptography 48.0.1 universal2, cffi, pycparser, certifi).
Exact wheel hashes are in scripts/macos-runtime-requirements.txt.

#!/usr/bin/env python3
import re
import sys
import urllib.request
from pathlib import Path

URL          = "https://bridges.torproject.org/bridges/en?transport=webtunnel"
TORRC_DIR    = Path("torrc")
MAX_HISTORY  = 10
HTTP_TIMEOUT = 30

# Everything above the bridge block.
HEADER = r"""SOCKSPort 9050

# 2. FORCE Tor to get directory info via bridges (CRITICAL)
UseBridges 1
# FetchDirInfoEarly 1
# FetchUselessDescriptors 1

# 4. Optional: Reduce IPv6 preference if issues persist
# ClientPreferIPv6ORPort 0
# ClientPreferIPv6DirPort 0
# GeoIPFile E:\Tor Browser\Browser\TorBrowser\Data\Tor\geoip
# GeoIPv6File E:\Tor Browser\Browser\TorBrowser\Data\Tor\geoip6

Log notice stdout

# Registers the lyrebird executable to handle both WebTunnel and obfs4 protocols
ClientTransportPlugin webtunnel exec .\pluggable_transports\lyrebird.exe
ClientTransportPlugin obfs4 exec .\pluggable_transports\lyrebird.exe

# 3. Add your own bridge lines here (Fixed with 'Bridge' prefix)
"""

FOOTER = r"""

# Conjure pluggable transport
# ClientTransportPlugin conjure exec F:/Programs/tor/tor/pluggable_transports/conjure-client.exe -registerURL https://registration.refraction.network/api
"""

BRIDGE_RE = re.compile(
    r"^(?:Bridge\s+)?(webtunnel|obfs4|snowflake|meek|conjure)\s+\S+",
    re.IGNORECASE,
)


def fetch_html() -> str:
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
        return r.read().decode("utf-8", errors="replace")


def extract_bridges(html: str) -> list[str]:
    """Return list of bridge lines (already prefixed with 'Bridge ') or []."""
    m = re.search(
        r'<div[^>]*\bid=["\']bridgelines["\'][^>]*>(.*?)</div>',
        html,
        re.DOTALL | re.IGNORECASE,
    )
    if not m:
        print("! #bridgelines div not found", file=sys.stderr)
        return []

    block = m.group(1)
    if "No bridges available" in block:
        return []

    # Page usually serves lines separated by <br> or newlines; normalise.
    block = re.sub(r"<br\s*/?>", "\n", block, flags=re.IGNORECASE)
    block = re.sub(r"<[^>]+>", "", block)  # strip leftover tags
    block = (
        block.replace("&amp;", "&")
             .replace("&lt;", "<")
             .replace("&gt;", ">")
             .replace("&quot;", '"')
    )

    bridges: list[str] = []
    for raw in block.splitlines():
        line = raw.strip()
        if not line or not BRIDGE_RE.match(line):
            continue
        if not line.lower().startswith("bridge "):
            line = "Bridge " + line
        bridges.append(line)

    return bridges


def rotate_and_write(content: str) -> None:
    TORRC_DIR.mkdir(exist_ok=True)

    # 1) Drop anything at index >= MAX_HISTORY (10 becomes "forgotten")
    for f in TORRC_DIR.iterdir():
        if f.is_file() and f.name.isdigit() and int(f.name) >= MAX_HISTORY:
            f.unlink()

    # 2) Shift existing files down: 9→10, 8→9, ..., 1→2
    for i in range(MAX_HISTORY - 1, 0, -1):
        src = TORRC_DIR / str(i)
        dst = TORRC_DIR / str(i + 1)
        if src.exists():
            if dst.exists():
                dst.unlink()
            src.rename(dst)

    # 3) Write new snapshot to slot 1
    (TORRC_DIR / "1").write_text(content, encoding="utf-8")


def main() -> int:
    # Ensure torrc/ exists even on no-op days, so `git add torrc/` in the
    # workflow never fails on a fresh repo.
    TORRC_DIR.mkdir(parents=True, exist_ok=True)

    html = fetch_html()
    bridges = extract_bridges(html)

    if not bridges:
        print("No bridges available — skipping update (no rotation).")
        return 0

    print(f"Found {len(bridges)} bridge(s):")
    for b in bridges:
        print("  ", b)

    content = HEADER + "\n".join(bridges) + "\n" + FOOTER
    rotate_and_write(content)
    print(f"Wrote {TORRC_DIR}/1 (history up to {MAX_HISTORY})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

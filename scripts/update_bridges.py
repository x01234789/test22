#!/usr/bin/env python3
import re
import sys
import urllib.request
from pathlib import Path

URL          = "https://bridges.torproject.org/bridges/en?transport=webtunnel"
TORRC_DIR    = Path("torrc")
MAX_HISTORY  = 10
HTTP_TIMEOUT = 30

MAX_BRIDGES  = 4   # total bridges per config (target)
PER_DAY      = 2   # how many bridges to pull from each day's fetch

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

    block = re.sub(r"<br\s*/?>", "\n", block, flags=re.IGNORECASE)
    block = re.sub(r"<[^>]+>", "", block)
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


def extract_bridge_lines(content: str) -> list[str]:
    """Pull the 'Bridge ...' lines out of an existing torrc snapshot."""
    out = []
    for line in content.splitlines():
        s = line.strip()
        if s.lower().startswith("bridge "):
            out.append(s)
    return out


def dedupe(items: list[str]) -> list[str]:
    seen = set()
    out = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def rotate_and_write(content: str) -> None:
    TORRC_DIR.mkdir(exist_ok=True)

    # Drop anything at index >= MAX_HISTORY
    for f in TORRC_DIR.iterdir():
        if f.is_file() and f.name.isdigit() and int(f.name) >= MAX_HISTORY:
            f.unlink()

    # Shift 9→10, 8→9, ..., 1→2
    for i in range(MAX_HISTORY - 1, 0, -1):
        src = TORRC_DIR / str(i)
        dst = TORRC_DIR / str(i + 1)
        if src.exists():
            if dst.exists():
                dst.unlink()
            src.rename(dst)

    # Write new snapshot to slot 1
    (TORRC_DIR / "1").write_text(content, encoding="utf-8")


def main() -> int:
    TORRC_DIR.mkdir(parents=True, exist_ok=True)

    html = fetch_html()
    today_bridges = extract_bridges(html)

    if not today_bridges:
        print("No bridges available — skipping update (no rotation).")
        return 0

    print(f"Found {len(today_bridges)} bridge(s) from today's fetch:")
    for b in today_bridges:
        print("  ", b)

    # ── Pull yesterday's bridges from the current slot 1 (pre-rotation) ──
    # File 1 was written with today's bridges first, so the first PER_DAY
    # lines are that day's fresh fetch → those become "yesterday" now.
    prev_file = TORRC_DIR / "1"
    yesterday_bridges: list[str] = []
    if prev_file.exists():
        prev_lines = extract_bridge_lines(prev_file.read_text(encoding="utf-8"))
        yesterday_bridges = prev_lines[:PER_DAY]
        if yesterday_bridges:
            print(f"Found {len(yesterday_bridges)} bridge(s) from yesterday:")
            for b in yesterday_bridges:
                print("  ", b)

    # ── Combine: today first, fill up to MAX_BRIDGES from yesterday ──
    combined = today_bridges[:MAX_BRIDGES]
    if len(combined) < MAX_BRIDGES and yesterday_bridges:
        combined += yesterday_bridges[: MAX_BRIDGES - len(combined)]
    combined = dedupe(combined)[:MAX_BRIDGES]

    content = HEADER + "\n".join(combined) + "\n" + FOOTER
    rotate_and_write(content)
    print(
        f"Wrote {TORRC_DIR}/1 with {len(combined)} bridges "
        f"(today + yesterday, history up to {MAX_HISTORY})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

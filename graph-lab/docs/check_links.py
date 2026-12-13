"""Check the guides and the heading links learners use without following external URLs."""
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

guides = [
    Path("README.md"),
    Path("Retail/README.md"),
    Path("Retail/FINDINGS.md"),
    Path("Retail/department/README.md"),
    Path("Watermark-Lab/README.md"),
    Path("Watermark-Lab/Tutorial.md"),
    Path("meridian/README.md"),
    *Path("docs").glob("*.md"),
]


def anchors(path: Path) -> set[str]:
    """Read explicit workbook IDs and the ordinary Markdown headings used in these guides."""
    source = path.read_text()
    headings = re.findall(r"^#{1,6} +(.+)$", source, re.MULTILINE)
    ids = set(re.findall(r'<a id="([^"]+)">', source))
    return ids | {re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-") for title in headings}


missing = []
for guide in guides:
    for target in re.findall(r"\]\(([^)]+)\)", guide.read_text()):
        url = urlsplit(target)
        if url.scheme or url.netloc:
            continue
        local = guide.parent / unquote(url.path) if url.path else guide
        if not local.exists() or (
            url.fragment and local.suffix == ".md" and unquote(url.fragment) not in anchors(local)
        ):
            missing.append(f"{guide} -> {target}")
if missing:
    raise SystemExit("Broken guide links\n" + "\n".join(missing))

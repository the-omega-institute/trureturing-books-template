"""Check the real Markdown scanners at literal HTML closing boundaries."""
import sys

from tbook import mdscan, pandoc, slides


def main() -> None:
    for row in sys.stdin:
        opener, line, closed = row.rstrip("\n").split("\t")
        # A completed HTML block exposes the following heading and code fence.
        lines = [opener + " example", line, "# After", "", "~~~", "code", "~~~"]
        scan = mdscan.scan_blocks(lines)
        raw = pandoc._raw_html_lines(lines, scan)
        heading_visible = not (scan.hidden[2] or raw[2])
        fence_visible = slides.code_lines("\n".join(lines))[4]
        expected = closed == "true"
        if heading_visible != expected or fence_visible != expected:
            raise AssertionError((opener, line, expected, heading_visible, fence_visible))


if __name__ == "__main__":
    main()

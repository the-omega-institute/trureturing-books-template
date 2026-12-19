use vstd::prelude::*;

verus! {

spec fn matches_at(line: Seq<u8>, marker: Seq<u8>, at: int) -> bool {
    0 <= at && at + marker.len() <= line.len() &&
        forall|j: int| 0 <= j < marker.len() ==> line[at + j] == marker[j]
}

fn contains_marker(line: &[u8], marker: &[u8]) -> (found: bool)
    requires marker.len() > 0,
    ensures found == (exists|i: int| matches_at(line@, marker@, i)),
{
    if line.len() < marker.len() { return false; }
    let mut i = 0;
    while i <= line.len() - marker.len()
        invariant i <= line.len(), 0 < marker.len() <= line.len(),
            forall|k: int| 0 <= k < i ==> !matches_at(line@, marker@, k),
        decreases line.len() - i,
    {
        let mut j = 0;
        while j < marker.len() && line[i + j] == marker[j]
            invariant i + marker.len() <= line.len(), j <= marker.len(),
                forall|k: int| 0 <= k < j ==> line@[i + k] == marker@[k],
            decreases marker.len() - j,
        { j += 1; }
        if j == marker.len() {
            assert(matches_at(line@, marker@, i as int));
            return true;
        }
        assert(line@[i + j] != marker@[j as int]);
        assert(!matches_at(line@, marker@, i as int));
        i += 1;
    }
    false
}

fn sample_length(trimmed_utf16_units: usize) -> (length: usize)
    ensures length == if trimmed_utf16_units <= 40 { trimmed_utf16_units } else { 40usize },
{
    if trimmed_utf16_units < 40 { trimmed_utf16_units } else { 40 }
}

}

// The publishing programs supply literal search, DOM textContent and JS trim.
// Compare their observable boundaries with the proved results on actual fixed inputs.
#[verifier::external]
pub fn verify() {
    use std::{io::Write, process::{Command, Stdio}};
    let inputs: &[(&str, &[u8])] = &[
        ("tools/tbook/pandoc.py", include_bytes!("../../tools/tbook/pandoc.py")),
        ("tools/tbook/mathrender.py", include_bytes!("../../tools/tbook/mathrender.py")),
        ("tools/tbook/slides.py", include_bytes!("../../tools/tbook/slides.py")),
        ("tools/tests/test_slides.py", include_bytes!("../../tools/tests/test_slides.py")),
        ("tools/node/slides-lib.mjs", include_bytes!("../../tools/node/slides-lib.mjs")),
        ("tools/node/slides-build.mjs", include_bytes!("../../tools/node/slides-build.mjs")),
        ("tools/tests/markup_boundaries.py", include_bytes!("../../tools/tests/markup_boundaries.py")),
        ("tools/tests/markup_boundaries.mjs", include_bytes!("../../tools/tests/markup_boundaries.mjs")),
    ];
    for &(path, bytes) in inputs {
        assert_eq!(std::fs::read(path).expect(path), bytes, "{path} changed since compilation");
    }
    let mut cases = String::new();
    for (open, marker) in [("<!--", "-->"), ("<?p", "?>"), ("<!NOTE", ">"), ("<![CDATA[", "]]>")] {
        for line in ["", " ", "x>x", "--", "- >", "x-->y", "x?>y", "??", "x]]>y", "] ] >"] {
            let closed = contains_marker(line.as_bytes(), marker.as_bytes());
            cases.push_str(&format!("{open}\t{line}\t{closed}\n"));
        }
    }
    let py = if std::path::Path::new(".venv/bin/python").is_file() { ".venv/bin/python" } else { "python3" };
    for (program, script) in [(py, "tools/tests/markup_boundaries.py"), ("node", "tools/tests/markup_boundaries.mjs")] {
        let mut cmd = Command::new(program);
        cmd.arg(script).env("PYTHONPATH", "tools").env("PYTHONDONTWRITEBYTECODE", "1");
        if program == "node" {
            for n in [0usize, 2, 39, 40, 41, 85] {
                cmd.arg(format!("{n}:{}", sample_length(n)));
            }
        }
        let mut child = cmd.stdin(Stdio::piped()).spawn().expect(script);
        child.stdin.take().unwrap().write_all(cases.as_bytes()).expect("write markup cases");
        assert!(child.wait().expect(script).success(), "{script} failed");
    }
}

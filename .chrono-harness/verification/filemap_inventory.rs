use vstd::prelude::*;

verus! {

#[derive(Debug, PartialEq, Eq)]
enum Inventory {
    Accept,
    UnregisteredPath,
    AbsentPath,
}

// These inputs are emptiness observations of the two differences computed by Python.
fn inventory(required: bool, unregistered: bool, absent: bool) -> (result: Inventory)
    ensures
        (result is Accept) == (!required || (!unregistered && !absent)),
        (result is UnregisteredPath) == (required && unregistered),
        (result is AbsentPath) == (required && !unregistered && absent),
{
    if required && unregistered { Inventory::UnregisteredPath }
    else if required && absent { Inventory::AbsentPath }
    else { Inventory::Accept }
}

// Equate the two difference observations with equality for arbitrary path sets.
proof fn inventory_agrees_with_sets<P>(files: Set<P>, rows: Set<P>)
    ensures (files =~= rows) == ((files - rows).is_empty() && (rows - files).is_empty()),
{
    if (files - rows).is_empty() && (rows - files).is_empty() {
        assert forall|p: P| files.contains(p) <==> rows.contains(p) by {
            if files.contains(p) && !rows.contains(p) { assert((files - rows).contains(p)); }
            if rows.contains(p) && !files.contains(p) { assert((rows - files).contains(p)); }
        }
    } else if files =~= rows {
        assert((files - rows) =~= Set::<P>::empty());
        assert((rows - files) =~= Set::<P>::empty());
    }
}

fn working_path(regular_file: bool, symlink: bool) -> (listed: bool)
    ensures listed == (regular_file || symlink),
{
    regular_file || symlink
}

fn expectations() {
    let accepted = inventory(true, false, false);
    assert(accepted is Accept);
    let row_removed = inventory(true, true, false);
    assert(row_removed is UnregisteredPath);
    let file_deleted = inventory(true, false, true);
    assert(file_deleted is AbsentPath);
    let renamed = inventory(true, true, true);
    assert(renamed is UnregisteredPath);
    let legacy = inventory(false, true, true);
    assert(legacy is Accept);
    let directory_link = working_path(false, true);
    assert(directory_link);
    let deleted = working_path(false, false);
    assert(!deleted);
}

}

// Check the proof's observable decisions at the real Python selection and
// filesystem boundaries. The fixed inputs let the driver run without Git.
#[verifier::external]
fn main() {
    for (path, compiled) in [
        ("tools/ci/harness_check.py", include_bytes!("../../tools/ci/harness_check.py").as_slice()),
        ("tools/ci/testing.py", include_bytes!("../../tools/ci/testing.py").as_slice()),
        ("tools/tests/test_harness.py", include_bytes!("../../tools/tests/test_harness.py").as_slice()),
    ] {
        assert_eq!(std::fs::read(path).expect(path).as_slice(), compiled, "{path} changed since compilation");
    }
    let mut expected = Vec::new();
    for required in [false, true] {
        for extra_file in [false, true] {
            for extra_row in [false, true] {
                let outcome = inventory(required, extra_file, extra_row);
                expected.push(format!("registry {required} {extra_file} {extra_row} {outcome:?}"));
            }
        }
    }
    for (name, file, link) in [("plain", true, false), ("dir", false, false),
        ("file-link", true, true), ("dir-link", false, true), ("dangling", false, true),
        ("absent", false, false)] {
        expected.push(format!("working {name} {}", working_path(file, link)));
    }
    let result = std::process::Command::new("python3")
        .args(["-B", "tools/tests/test_harness.py", "--inventory-observations"])
        .env("PYTHONPATH", "tools")
        .output().expect("run inventory observations");
    assert!(result.status.success(), "{}", String::from_utf8_lossy(&result.stderr));
    assert_eq!(String::from_utf8(result.stdout).unwrap().lines().collect::<Vec<_>>(), expected);
    println!("Inventory decisions match Python for all 8 registry cases and 6 filesystem cases.");
}

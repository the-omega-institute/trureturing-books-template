use vstd::prelude::*;

verus! {

#[derive(PartialEq, Eq, Copy, Clone)]
enum Source {
    Incoming,
    Local,
    Conflict,
}

fn choose_row(local_was_base: bool, sides_agree: bool, incoming_was_base: bool) -> (source: Source)
    ensures
        (source is Incoming) == (local_was_base || sides_agree),
        (source is Local) == (!local_was_base && !sides_agree && incoming_was_base),
        (source is Conflict) == (!local_was_base && !sides_agree && !incoming_was_base),
{
    if local_was_base || sides_agree {
        Source::Incoming
    } else if incoming_was_base {
        Source::Local
    } else {
        Source::Conflict
    }
}

// Option models both a deleted/absent path and a present row with arbitrary content.
// This is independent of hashes, serialization, and the number of files in the registry.
fn merge_model(base: Option<u64>, local: Option<u64>, incoming: Option<u64>) -> (result: Option<Option<u64>>)
    ensures
        local == incoming ==> result == Some(local),
        local == base ==> result == Some(incoming),
        incoming == base ==> result == Some(local),
        result.is_none() <==> (local != base && incoming != base && local != incoming),
{
    match choose_row(local == base, local == incoming, incoming == base) {
        Source::Incoming => Some(incoming),
        Source::Local => Some(local),
        Source::Conflict => None,
    }
}

} // verus!

// The checker uses the same executable decision as the proof to project the three Python
// outcomes. Compare the complete function at its module definition, including its extent.
#[verifier::external]
fn main() {
    fn outcome(source: Source) -> &'static str {
        match source {
            Source::Incoming => "return incoming",
            Source::Local => "return local",
            Source::Conflict => "raise ValueError(\"conflicting FILEMAP row\")",
        }
    }
    let first = choose_row(true, false, false);
    assert!(first == choose_row(false, true, false));
    let function = format!(
        "def _merged_row(base: str | None, local: str | None, incoming: str | None) -> str | None:\n    if local == base or local == incoming:\n        {}\n    if incoming == base:\n        {}\n    {}",
        outcome(first), outcome(choose_row(false, false, true)), outcome(choose_row(false, false, false)),
    );
    let python = include_str!("../../tools/tbook/template.py");
    assert_eq!(python.lines().filter(|l| l.starts_with("def _merged_row(")).count(), 1);
    assert!(python.contains(&format!("\n{function}\n\n\ndef ")), "template.py row decision differs");

    // Run the integration fixture that supplies these rows to the production plan and applies the result.
    // The test source is a tracked build input so the native receipt identifies the actual assertions.
    let test_path = "tools/tests/test_template.py";
    assert_eq!(std::fs::read(test_path).unwrap(), include_bytes!("../../tools/tests/test_template.py"));
    let status = std::process::Command::new("python3")
        .env("PYTHONPATH", "tools:tools/tests")
        .args(["-m", "unittest", "test_template.HostFilemapTests"])
        .status()
        .expect("run FILEMAP upgrade tests");
    assert!(status.success(), "FILEMAP upgrade tests failed: {status}");
}

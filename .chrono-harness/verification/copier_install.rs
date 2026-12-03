include!("copier/verification/install_target.rs");

#[verifier::external]
fn host_inputs() -> [&'static [u8]; 8] {
    [
        include_bytes!("../install-tools.sh"),
        include_bytes!("check-copier.py"),
        include_bytes!("../../.github/roadmap.cjs"),
        include_bytes!("../../.github/workflows/stable-dependencies.yml"),
        include_bytes!("../../tools/ci/harness_release.py"),
        include_bytes!("../../tools/tbook/template.py"),
        include_bytes!("../../tools/tests/test_stable_dependencies.py"),
        include_bytes!("../../.github/workflows/dependabot-auto-merge.yml"),
    ]
}
